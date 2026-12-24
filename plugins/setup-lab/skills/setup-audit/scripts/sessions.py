#!/usr/bin/env python3
"""Session index and automated-session detection (01-preflight-inventory.md §0.1 step 6).
Standard library only. Never prints or stores prompt text: only hashes and lengths.

    python3 -I sessions.py --cfg CFG --run RUN --cutoff 2026-11-23T00:00:00Z \
        [--kept typed,queued,suggestion_accepted] [--not-typed sdk,system,peer,scheduled]

Writes RUN/preflight/sessions.jsonl, automated-sessions.json, prompt-sources-pending.json and
repo-candidates.json (all under RUN/preflight/), and prints the `entrypoints:` and
`prompt_sources:` lines for RUN/preflight/tools.txt.

Rules (the reference states them with examples; this file is their implementation):
- A session is in the window when any of its main-thread entries is at or after CUTOFF.
  Its `cwd` is the cwd of its first typed message, else of its first entry.
- The first user message is the first main-thread user entry that is not a tool result
  and not `isMeta`. Its text is the string content, or the text blocks joined by "\\n".
  A message carrying a <command-name> tag is compared as "/name" plus " args" when
  <command-args> is non-empty, so "/fe-kit:review" typed with no arguments is bare.
- A desktop or IDE app runs Claude Code through the Agent SDK, so its transcripts say
  promptSource "sdk" for text the person typed. `origin.kind` "human" marks those: they are
  typed. The entrypoint tells the two apart: an app's is its own ("claude-desktop"), a
  script's starts with "sdk". An app message with promptSource "sdk" and no `origin` could
  be either, so it is pending, under the source "<entrypoint>:sdk".
- automated = true when: the entrypoint starts with "sdk"; or the first user message's
  promptSource is a known non-typed value (and the rule above does not apply); or that
  message has no promptSource (older transcripts) and the same normalised text opens 3 or
  more sessions, is at least 40 characters long and is not a bare slash command.
- A promptSource in the kept list is the person, never automated, however often the
  same prompt repeats (typed retries are not a script).
- A promptSource in neither list makes the session "pending": the person is asked
  whether the value is theirs, and the script is re-run with it added to --kept or
  --not-typed.
- `repo` is the git repo a session worked in: the repo that holds its cwd (a linked worktree
  counts as its main repo), else, for a cwd that is a workspace folder over several repos,
  the repo whose files its tool calls touched most (`repo_via` "workspace").
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from functools import lru_cache

KEPT_DEFAULT = ("typed", "queued", "suggestion_accepted")
NOT_TYPED_DEFAULT = ("sdk", "system", "peer", "scheduled")
LOCAL_TAGS = ("<command-name>", "<local-command-stdout>", "<local-command-caveat>")
CMD_NAME = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")
CMD_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
BARE = re.compile(r"/[A-Za-z][\w:.\-]*")
MIN_REPEAT, MIN_CHARS = 3, 40


def message_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and b.get("type") == "text")
    return ""


def normalise(text: str) -> str:
    """'<command-message>…<command-name>/x:y</command-name><command-args>a</command-args>' -> '/x:y a'."""
    m = CMD_NAME.search(text)
    if not m:
        return text
    a = CMD_ARGS.search(text)
    args = a.group(1).strip() if a else ""
    return "/" + m.group(1) + (" " + args if args else "")


def is_bare_command(norm: str) -> bool:
    return bool(BARE.fullmatch(norm.strip()))


def is_tool_result(content) -> bool:
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result"
                                             for b in content)


def is_user_message(e: dict) -> bool:
    return (e.get("type") == "user" and not e.get("isSidechain") and not e.get("isMeta")
            and not is_tool_result((e.get("message") or {}).get("content")))


def source_of(e: dict) -> str | None:
    """The message's promptSource, corrected for apps built on the Agent SDK (see the docstring)."""
    ps, ep = e.get("promptSource"), e.get("entrypoint") or ""
    if ps == "sdk" and ep and ep != "cli" and not ep.startswith("sdk"):
        origin = e.get("origin")
        if not isinstance(origin, dict) or not origin.get("kind"):
            return f"{ep}:sdk"
        return "typed" if origin["kind"] == "human" else "sdk"
    return ps


def is_typed(e: dict, kept: set[str]) -> bool:
    ps = source_of(e)
    if ps is not None:
        return ps in kept
    content = (e.get("message") or {}).get("content")
    return isinstance(content, str) and not any(t in content for t in LOCAL_TAGS)


def _digest(e: dict | None) -> tuple:
    if e is None:
        return None, None, None, False
    norm = normalise(message_text((e.get("message") or {}).get("content")))
    return source_of(e), hashlib.sha256(norm.encode("utf-8")).hexdigest(), len(norm), is_bare_command(norm)


@lru_cache(maxsize=None)
def repo_root(path: str) -> str | None:
    """Root of the git repo that holds path (its nearest existing directory); the main repo for a worktree."""
    d = os.path.abspath(path)
    while not os.path.isdir(d) and os.path.dirname(d) != d:
        d = os.path.dirname(d)
    try:
        r = subprocess.run(["git", "-C", d, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"],
                           capture_output=True, text=True, timeout=30, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = r.stdout.splitlines()
    if r.returncode != 0 or len(lines) != 2:
        return None
    top, common = lines
    return os.path.dirname(common) if os.path.basename(common) == ".git" else top


@lru_cache(maxsize=None)
def remote_slug(repo: str) -> str | None:
    """`owner/name` of the repo's origin, without host or credentials. Read from git config; no network."""
    try:
        r = subprocess.run(["git", "-C", repo, "config", "--get", "remote.origin.url"], capture_output=True, text=True,
                           timeout=30, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"[:/]([^/:\s]+/[^/:\s]+?)(?:\.git)?/?$", r.stdout.strip())
    return m.group(1) if m else None


def touched_repo(entries: list[dict]) -> str | None:
    """The repo whose files this session's tool calls named most often."""
    hits: Counter = Counter()
    for e in entries:
        content = (e.get("message") or {}).get("content") if e.get("type") == "assistant" else None
        for b in content if isinstance(content, list) else []:
            path = (b.get("input") or {}).get("file_path") if isinstance(b, dict) and b.get("type") == "tool_use" else None
            root = repo_root(os.path.dirname(path)) if isinstance(path, str) and os.path.isabs(path) else None
            if root:
                hits[root] += 1
    return hits.most_common(1)[0][0] if hits else None


def add_repo(row: dict, entries: list[dict], transcript: str) -> None:
    cwd = row["cwd"]
    root = repo_root(cwd) if isinstance(cwd, str) and os.path.isabs(cwd) else None
    via = "cwd"
    if root is None:
        via, root = "workspace", touched_repo(entries)
    if root is None:     # the work may all have been handed to subagents
        subs = glob.glob(os.path.join(glob.escape(transcript[: -len(".jsonl")]), "subagents", "*.jsonl"))
        root = touched_repo([e for p in subs for e in read_session(p)])
    row["repo"], row["repo_via"] = root, via if root else None


def session_row(entries: list[dict], kept: set[str]) -> dict:
    main = [e for e in entries if not e.get("isSidechain") and e.get("type") in ("user", "assistant", "system")]
    users = [e for e in main if is_user_message(e)]
    first_user = users[0] if users else None
    first_typed = next((u for u in users if is_typed(u, kept)), None)
    tps, tsha, tlen, _ = _digest(first_typed)
    ups, usha, ulen, ubare = _digest(first_user)
    stamps = [e["timestamp"] for e in main if isinstance(e.get("timestamp"), str)]
    first = next((e for e in main if e.get("sessionId")), {})
    cwd_src = first_typed or next((e for e in main if e.get("cwd")), first)
    return {"session_id": first.get("sessionId"), "cwd": cwd_src.get("cwd"), "git_branch": first.get("gitBranch"),
            "start": min(stamps) if stamps else None, "end": max(stamps) if stamps else None,
            "entrypoint": next((e.get("entrypoint") for e in main if e.get("entrypoint")), None),
            "first_typed_prompt_source": tps, "first_typed_sha256": tsha, "first_typed_chars": tlen,
            "first_user_prompt_source": ups, "first_user_sha256": usha, "first_user_chars": ulen,
            "first_user_is_bare_command": ubare, "automated": False}


def classify(rows: list[dict], kept: set[str], not_typed: set[str]) -> dict[str, str]:
    """Sets row['automated'] to True, False or 'pending'; returns {session_id: reason} for True."""
    repeats = Counter(r["first_user_sha256"] for r in rows
                      if r["first_user_sha256"] and r["first_user_prompt_source"] is None)
    auto: dict[str, str] = {}
    for r in rows:
        ps, ep = r["first_user_prompt_source"], r["entrypoint"] or ""
        if ep.startswith("sdk"):
            r["automated"], why = True, f"entrypoint {ep}"
        elif ps is not None and ps in not_typed:
            r["automated"], why = True, f"promptSource {ps}"
        elif ps is not None and ps not in kept:
            r["automated"], why = "pending", None
        elif (ps is None and r["first_user_sha256"] and repeats[r["first_user_sha256"]] >= MIN_REPEAT
              and (r["first_user_chars"] or 0) >= MIN_CHARS and not r["first_user_is_bare_command"]):
            r["automated"], why = True, f"first message repeated in {repeats[r['first_user_sha256']]} sessions"
        else:
            r["automated"], why = False, None
        if why:
            auto[r["session_id"]] = why
    return auto


def read_session(path: str) -> list[dict]:
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                out.append(e)
    return out


def build(cfg: str, cutoff: str, kept: set[str], not_typed: set[str]) -> tuple[list[dict], dict, dict]:
    rows = []
    for path in sorted(glob.glob(os.path.join(cfg, "projects", "*", "*.jsonl"))):
        entries = read_session(path)
        if not any(isinstance(e.get("timestamp"), str) and e["timestamp"] >= cutoff
                   for e in entries if not e.get("isSidechain")):
            continue
        row = session_row(entries, kept)
        if row["session_id"]:
            add_repo(row, entries, path)
            rows.append(row)
    auto = classify(rows, kept, not_typed)
    pending: dict[str, dict] = {}
    for r in rows:
        if r["automated"] == "pending":
            p = pending.setdefault(r["first_user_prompt_source"], {"sessions": 0, "sample_session_ids": []})
            p["sessions"] += 1
            if len(p["sample_session_ids"]) < 3:
                p["sample_session_ids"].append(r["session_id"])
    return rows, auto, pending


def is_plugin_source(repo: str) -> bool:
    return os.path.isfile(os.path.join(repo, ".claude-plugin", "marketplace.json"))


def marketplace_clones(cfg: str, repos: list[str]) -> list[dict]:
    """GitHub marketplaces that have a local clone among repos: the person may edit plugins there.
    Claude Code's own copy under CFG/plugins/ is not a clone the person works in."""
    try:
        with open(os.path.join(cfg, "plugins", "known_marketplaces.json"), encoding="utf-8") as fh:
            known = json.load(fh)
    except (OSError, ValueError):
        return []
    out = []
    own = os.path.realpath(cfg) + os.sep
    for name, entry in known.items() if isinstance(known, dict) else []:
        src = (entry or {}).get("source") if isinstance(entry, dict) else None
        want = str((src or {}).get("repo") or (src or {}).get("url") or "") if isinstance(src, dict) else ""
        m = re.search(r"([^/:\s]+/[^/:\s]+?)(?:\.git)?/?$", want)
        if not m:
            continue
        for repo in repos:
            if (not (os.path.realpath(repo) + os.sep).startswith(own) and is_plugin_source(repo)
                    and (remote_slug(repo) or "").lower() == m.group(1).lower()):
                out.append({"marketplace": name, "path": repo})
    return out


def repo_candidates(cfg: str, rows: list[dict], search: list[str]) -> dict:
    """Repos the person's own sessions worked in, most used first, and local clones of their marketplaces."""
    own = [r for r in rows if r["automated"] is not True]
    by: dict[str, Counter] = {}
    for r in own:
        if r["repo"]:
            by.setdefault(r["repo"], Counter())[r["repo_via"]] += 1
    repos = [{"path": p, "sessions": sum(c.values()), "from_workspace": c["workspace"]} for p, c in by.items()]
    repos.sort(key=lambda x: (-x["sessions"], x["path"]))
    unresolved = Counter(r["cwd"] for r in own if not r["repo"] and r["cwd"])
    clones = sorted(set(by) | {root for d in search for root in [repo_root(d)] if root})
    return {"repos": repos, "no_repo": [{"cwd": c, "sessions": n} for c, n in unresolved.most_common()],
            "marketplace_clones": marketplace_clones(cfg, clones)}


def children(root: str) -> list[str]:
    """Directories one level below root: where clones usually sit."""
    try:
        return [d.path for d in os.scandir(root) if d.is_dir() and not d.name.startswith(".")
                and os.path.exists(os.path.join(d.path, ".git"))]
    except OSError:
        return []


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cfg", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--cutoff", required=True)
    ap.add_argument("--kept", default=",".join(KEPT_DEFAULT))
    ap.add_argument("--not-typed", default=",".join(NOT_TYPED_DEFAULT))
    ap.add_argument("--home", default=os.path.expanduser("~"), help="its child repos are checked for marketplace clones")
    a = ap.parse_args(argv)
    kept = {x for x in a.kept.split(",") if x}
    not_typed = {x for x in a.not_typed.split(",") if x} - kept
    rows, auto, pending = build(a.cfg, a.cutoff, kept, not_typed)
    pre = os.path.join(a.run, "preflight")
    os.makedirs(pre, exist_ok=True)
    with open(os.path.join(pre, "sessions.jsonl"), "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    # Clones often sit side by side: look at ~ and next to every repo the sessions used.
    near = {a.home} | {os.path.dirname(r["repo"]) for r in rows if r["repo"]}
    repos = repo_candidates(a.cfg, rows, sorted(d for n in near for d in children(n)))
    for name, obj in (("automated-sessions.json", auto), ("prompt-sources-pending.json", pending),
                      ("repo-candidates.json", repos)):
        with open(os.path.join(pre, name), "w", encoding="utf-8") as fh:
            json.dump(obj, fh, indent=1)
            fh.write("\n")
    eps = Counter(r["entrypoint"] or "none" for r in rows)
    sources = Counter(r["first_user_prompt_source"] or "absent" for r in rows)
    print("entrypoints: " + ", ".join(f"{k}={v}" for k, v in eps.most_common()))
    print("prompt_sources: " + ", ".join(f"{k}={v}" for k, v in sources.most_common()))
    # Summary for the person, on stderr so that stdout holds only the two tools.txt lines.
    print(f"sessions: {len(rows)}; automated: {len(auto)}; pending: {sum(p['sessions'] for p in pending.values())}",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
