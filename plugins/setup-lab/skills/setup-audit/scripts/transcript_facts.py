#!/usr/bin/env python3
"""Facts read from the person's transcripts in one pass (01-preflight-inventory.md §0.1 step 7,
§0.7, §1.3). Standard library only. Never prints or stores prompt text.

  python3 -I transcript_facts.py collect --cfg CFG --run RUN --cutoff 2026-11-23T00:00:00Z \
      --claude-version 2.1.357 [--exclude-cwd PREFIX ...] [--recent-days 14] [--model ID]
  python3 -I transcript_facts.py credit --run RUN

`collect` needs RUN/preflight/automated-sessions.json (sessions.py) and writes:

- RUN/preflight/model-mix.json: messages and share per model on the main thread outside
  automated sessions, over the window and over its last --recent-days; the same for effort on
  the leading model, or on --model once the person chose one. `propose` is a model only when it has at least 70% of both and most of the
  last LAST_SESSIONS sessions ended on it; otherwise it is null and the person is asked: they
  may be moving to another model. `effort.propose` needs the two 70% shares.
- RUN/inventory/usage-events.jsonl: one row per Skill call, Agent/Task call and slash command.
  A resumed or forked session copies earlier lines into a new file; a call is counted once, by
  its tool_use id (a command by its message uuid).
- RUN/preflight/loaded-instructions.json: which instruction files Claude Code loaded, from the
  `instructions` and `nested_memory` records it writes, and what that says about AGENTS.md:
    fallback    loaded where no CLAUDE.md is loaded from the working directory or a parent
    always      loaded next to a CLAUDE.md that does not import it
    not-loaded  present and eligible, and not loaded
    unknown     no record decides
  The newest Claude Code version with evidence decides; `on_installed_version` says whether
  that is the installed one.

`credit` reads usage-events.jsonl and flows.json and writes RUN/preflight/flow-credit.json. An
agent call is credited to a flow only when the flow's own file dispatches that agent, and
either the transcript names the flow (`attributionSkill`) or the flow was the latest skill or
command before the call, at most MAX_TURNS typed messages earlier. Everything else is
`uncredited`: work the person asked for directly.
"""
from __future__ import annotations

import argparse
import bisect
import datetime as dt
import glob
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import instruction_files  # noqa: E402
import sessions  # noqa: E402

LEAD_SHARE = 0.70
LAST_SESSIONS = 5
MAX_TURNS = 3
COMMAND = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")
# Cheap test before parsing: a line without any of these holds no fact this script reads.
MARKERS = ('"assistant"', '"user"', '"instructions"', '"nested_memory"')
BUILTIN_COMMANDS = {
    "clear", "compact", "model", "effort", "config", "cost", "context", "doctor", "help", "init", "login", "logout",
    "memory", "mcp", "permissions", "resume", "status", "agents", "hooks", "plugin", "exit", "export", "rewind",
    "usage", "ide", "add-dir", "statusline", "output-style"}


def version_key(v: str | None) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def shares(counts: Counter) -> dict[str, dict]:
    total = sum(counts.values())
    return {k: {"messages": n, "share": round(n / total, 4)} for k, n in counts.most_common()}


def leader(window: Counter, recent: Counter) -> str | None:
    """The value with at least LEAD_SHARE of both the window and its recent part, else None."""
    for counts in (window, recent):
        if not counts:
            return None
    top = window.most_common(1)[0][0]
    ok = all(c[top] / sum(c.values()) >= LEAD_SHARE for c in (window, recent))
    return top if ok else None


def blocks(e: dict) -> list[dict]:
    content = (e.get("message") or {}).get("content")
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


class Collector:
    def __init__(self, cutoff: str, recent: str, automated: dict, exclude: tuple[str, ...], cfg: str, home: str):
        self.cutoff, self.recent, self.automated, self.exclude = cutoff, recent, automated, exclude
        self.cfg, self.home = os.path.realpath(cfg), os.path.realpath(home)
        self.messages: dict[str, tuple] = {}          # message id -> (ts, model, effort, session)
        self.events: dict[str, dict] = {}             # call id -> event
        self.typed: dict[str, dict[str, str]] = {}    # session -> message uuid -> ts
        self.files: dict[str, dict] = {}
        self.verdicts: dict[str, Counter] = {}        # version -> Counter(fallback, always, not-loaded)

    def add(self, e: dict) -> None:
        ts, cwd = e.get("timestamp"), e.get("cwd") or ""
        if not isinstance(ts, str) or ts < self.cutoff or cwd.startswith(self.exclude):
            return
        if e.get("type") == "attachment":
            self.instructions(e, ts, cwd)
        elif e.get("type") == "assistant":
            self.assistant(e, ts, cwd)
        elif e.get("type") == "user":
            self.user(e, ts, cwd)

    def event(self, key: str, e: dict, ts: str, cwd: str, fields: dict) -> None:
        sid = e.get("sessionId") or ""
        self.events.setdefault(key, {**fields, "sidechain": bool(e.get("isSidechain")), "session": sid, "cwd": cwd,
                                     "ts": ts, "automated": sid in self.automated})

    def assistant(self, e: dict, ts: str, cwd: str) -> None:
        m = e.get("message") or {}
        if (not e.get("isSidechain") and e.get("sessionId") not in self.automated and m.get("id")
                and str(m.get("model") or "").startswith("claude-")):
            self.messages.setdefault(m["id"], (ts, m["model"], e.get("effort"), e.get("sessionId")))
        for i, b in enumerate(blocks(e)):
            if b.get("type") != "tool_use" or b.get("name") not in ("Skill", "Agent", "Task"):
                continue
            inp = b.get("input") or {}
            if b["name"] == "Skill":
                fields = {"kind": "skill", "name": inp.get("skill")}
            else:
                skill, plugin = e.get("attributionSkill"), (e.get("attributionPlugin") or "").split("@")[0]
                if skill and plugin and ":" not in skill:
                    skill = f"{plugin}:{skill}"
                fields = {"kind": "agent", "name": inp.get("subagent_type") or "general-purpose",
                          "model": inp.get("model"), "attribution": skill}
            self.event(b.get("id") or f"{e.get('uuid')}#{i}", e, ts, cwd, fields)

    def user(self, e: dict, ts: str, cwd: str) -> None:
        if sessions.is_tool_result((e.get("message") or {}).get("content")):
            return
        uuid = e.get("uuid") or f"{e.get('sessionId')}@{ts}"
        m = COMMAND.search(sessions.message_text((e.get("message") or {}).get("content")))
        if m:
            self.event(uuid, e, ts, cwd, {"kind": "command", "name": m.group(1)})
        elif sessions.is_user_message(e) and sessions.is_typed(e, set(sessions.KEPT_DEFAULT)):
            self.typed.setdefault(e.get("sessionId") or "", {})[uuid] = ts

    # ----------------------------------------------------------------- instruction files

    def instructions(self, e: dict, ts: str, cwd: str) -> None:
        a = e.get("attachment") or {}
        if a.get("type") == "nested_memory":
            inner = a.get("content") if isinstance(a.get("content"), dict) else {}
            self.seen(a.get("path") or inner.get("path"), e, ts)
            return
        if a.get("type") != "instructions" or not isinstance(a.get("files"), list):
            return
        files = [f for f in a["files"] if isinstance(f, dict) and isinstance(f.get("path"), str)]
        for f in files:
            self.seen(f["path"], e, ts)
        if e.get("isSidechain"):
            return      # a subagent can be started without instruction files
        verdict = self.judge(files, ts, cwd)
        if verdict:
            self.verdicts.setdefault(e.get("version") or "", Counter())[verdict] += 1

    def seen(self, path: str | None, e: dict, ts: str) -> None:
        if not isinstance(path, str) or os.path.basename(path) == "MEMORY.md":
            return
        r = self.files.setdefault(path, {"sessions": set(), "last_seen": "", "last_version": None})
        r["sessions"].add(e.get("sessionId"))
        if ts > r["last_seen"]:
            r["last_seen"], r["last_version"] = ts, e.get("version")

    def judge(self, files: list[dict], ts: str, cwd: str) -> str | None:
        """What one session-start record shows about AGENTS.md; None when it shows nothing."""
        project = [f for f in files if not os.path.realpath(f["path"]).startswith(self.cfg + os.sep)]
        agents = [f["path"] for f in project if os.path.basename(f["path"]) == "AGENTS.md"]
        claude = [f for f in project if os.path.basename(f["path"]) == "CLAUDE.md"]
        if agents and not claude:
            return "fallback"
        if agents:
            imported = any(tok.endswith("AGENTS.md") for f in claude
                           for _n, tok in instruction_files.find_imports(f.get("content") or ""))
            return None if imported else "always"
        if claude or not os.path.isdir(cwd):
            return None
        # Nothing loaded: evidence only if an eligible AGENTS.md was already there at the time.
        for path in instruction_files.fallback_agents_files(cwd, self.home, (os.path.join(self.cfg, "CLAUDE.md"),)):
            if os.stat(path).st_mtime <= dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp():
                return "not-loaded"
        return None

    # ----------------------------------------------------------------- results

    def model_mix(self, recent_days: int, chosen: str | None = None) -> dict:
        window: Counter = Counter(m for _t, m, _e, _s in self.messages.values())
        recent: Counter = Counter(m for t, m, _e, _s in self.messages.values() if t >= self.recent)
        lead = window.most_common(1)[0][0] if window else None
        ended_on = {s: m for _t, m, _e, s in sorted(self.messages.values(), key=lambda r: r[0])}
        ended_at = {s: t for t, _m, _e, s in sorted(self.messages.values(), key=lambda r: r[0])}
        last: Counter = Counter(ended_on[s] for s in sorted(ended_at, key=lambda s: ended_at[s])[-LAST_SESSIONS:])
        propose = leader(window, recent)
        if propose and last[propose] * 2 <= sum(last.values()):
            propose = None
        # Effort of the model that would be tested; the recent leader until the person has chosen.
        of = chosen or propose or (recent.most_common(1)[0][0] if recent else lead)
        rows = [(t, x, s) for t, m, x, s in self.messages.values() if m == of and x]
        eff_window: Counter = Counter(x for _t, x, _s in rows)
        eff_recent: Counter = Counter(x for t, x, _s in rows if t >= self.recent)
        per_session: dict[str, set] = {}
        for _t, x, s in rows:
            per_session.setdefault(s, set()).add(x)
        return {"rule": f"propose only with at least {LEAD_SHARE:.0%} of the window and of the last {recent_days} days, "
                        f"and most of the last {LAST_SESSIONS} sessions",
                "recent_days": recent_days, "models": shares(window), "recent": shares(recent),
                "last_sessions": dict(last), "propose": propose,
                "effort": {"model": of, "levels": shares(eff_window), "recent": shares(eff_recent),
                           "sessions_with_a_switch": sum(1 for v in per_session.values() if len(v) > 1),
                           "propose": leader(eff_window, eff_recent)}}

    def usage(self) -> list[dict]:
        turns = {s: sorted(t.values()) for s, t in self.typed.items()}
        rows = sorted(self.events.values(), key=lambda r: (r["session"], r["ts"]))
        for r in rows:
            r["turn"] = bisect.bisect_right(turns.get(r["session"], []), r["ts"])
        return rows

    def loaded(self, installed: str) -> dict:
        behaviour, version, counts = "unknown", None, {}
        if self.verdicts:
            version = max(self.verdicts, key=version_key)
            c = self.verdicts[version]
            counts = dict(c)
            # A record of loading outweighs records without: a session can start with instructions switched off.
            behaviour = next(b for b in ("always", "fallback", "not-loaded") if c[b])
        return {"installed_version": installed,
                "agents_md": {"behaviour": behaviour, "evidence_version": version, "records": counts,
                              "on_installed_version": version is not None and version_key(version) == version_key(installed)},
                "files": [{"path": p, "sessions": len(r["sessions"]), "last_seen": r["last_seen"],
                           "last_version": r["last_version"]} for p, r in sorted(self.files.items())]}


def collect(cfg: str, run: str, cutoff: str, installed: str, exclude: list[str], recent_days: int,
            home: str, model: str | None = None) -> tuple[dict, list[dict], dict]:
    with open(os.path.join(run, "preflight", "automated-sessions.json"), encoding="utf-8") as fh:
        automated = json.load(fh)
    recent = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=recent_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    c = Collector(cutoff, max(cutoff, recent), automated, tuple(x for x in exclude if x), cfg, home)
    for path in sorted(glob.glob(os.path.join(cfg, "projects", "**", "*.jsonl"), recursive=True)):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not any(m in line for m in MARKERS):
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict):
                    c.add(e)
    return c.model_mix(recent_days, model), c.usage(), c.loaded(installed)


# --------------------------------------------------------------------------- credit

def flow_name(flow_id: str) -> str:
    """How a flow appears in the transcript: `sk:acme:review` -> `acme:review`; `sk:user:x`, `sk:proj-r1:x` -> `x`."""
    _kind, owner, name = (flow_id.split(":", 2) + ["", ""])[:3]
    return name if owner == "user" or owner.startswith("proj-") else f"{owner}:{name}"


def credit(events: list[dict], flows: list[dict]) -> dict:
    dispatches = {f["flow"]: {d.get("agent") for d in f.get("dispatches") or [] if isinstance(d, dict)}
                  for f in flows if isinstance(f, dict) and f.get("flow")}
    out: dict = {"flows": {f: {} for f in dispatches}, "uncredited": {}}
    latest: dict[str, dict] = {}
    for e in sorted(events, key=lambda r: (r["session"], r["ts"])):
        if e["kind"] != "agent":
            if e["name"] and e["name"] not in BUILTIN_COMMANDS:
                latest[e["session"]] = e
            continue
        able = [f for f, agents in dispatches.items() if e["name"] in agents]
        last = latest.get(e["session"])
        flow = next((f for f in able if e.get("attribution") and flow_name(f) == e["attribution"]), None)
        if flow is None and last and e["turn"] - last["turn"] <= MAX_TURNS:
            flow = next((f for f in able if flow_name(f) == last["name"]), None)
        column = "automated" if e["automated"] else "sidechain" if e["sidechain"] else "main"
        bucket = out["flows"][flow] if flow else out["uncredited"]
        bucket.setdefault(e["name"], {"main": 0, "sidechain": 0, "automated": 0})[column] += 1
    return out


def _write(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=1)
        fh.write("\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--cfg", required=True)
    c.add_argument("--run", required=True)
    c.add_argument("--cutoff", required=True)
    c.add_argument("--claude-version", required=True)
    c.add_argument("--exclude-cwd", action="append", default=[])
    c.add_argument("--model")
    c.add_argument("--recent-days", type=int, default=14)
    c.add_argument("--home", default=os.path.expanduser("~"))
    k = sub.add_parser("credit")
    k.add_argument("--run", required=True)
    a = ap.parse_args(argv)
    pre, inv = os.path.join(a.run, "preflight"), os.path.join(a.run, "inventory")
    try:
        if a.cmd == "credit":
            with open(os.path.join(inv, "usage-events.jsonl"), encoding="utf-8") as fh:
                events = [json.loads(x) for x in fh if x.strip()]
            with open(os.path.join(pre, "flows.json"), encoding="utf-8") as fh:
                res = credit(events, json.load(fh))
            _write(os.path.join(pre, "flow-credit.json"), res)
            n = {f: sum(sum(v.values()) for v in agents.values()) for f, agents in res["flows"].items()}
            print(f"credited: {n}; uncredited: {sum(sum(v.values()) for v in res['uncredited'].values())}")
            return 0
        mix, usage, loaded = collect(a.cfg, a.run, a.cutoff, a.claude_version, a.exclude_cwd, a.recent_days, a.home,
                                     a.model)
    except (OSError, ValueError) as e:
        print(f"transcript_facts: {e}", file=sys.stderr)
        return 2
    _write(os.path.join(pre, "model-mix.json"), mix)
    _write(os.path.join(pre, "loaded-instructions.json"), loaded)
    os.makedirs(inv, exist_ok=True)
    with open(os.path.join(inv, "usage-events.jsonl"), "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in usage)
    md = loaded["agents_md"]
    print(f"model: {mix['propose'] or 'ask'}; effort: {mix['effort']['propose'] or 'ask'}; "
          f"usage events: {len(usage)}; AGENTS.md: {md['behaviour']} (seen on {md['evidence_version'] or 'no version'}, "
          f"installed {loaded['installed_version']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
