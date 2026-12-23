#!/usr/bin/env python3
"""Session index and automated-session detection (01-preflight-inventory.md §0.1 step 6).
Standard library only. Never prints or stores prompt text: only hashes and lengths.

    python3 -I sessions.py --cfg CFG --run RUN --cutoff 2026-11-23T00:00:00Z \
        [--kept typed,queued,suggestion_accepted] [--not-typed sdk,system,peer,scheduled]

Writes RUN/preflight/sessions.jsonl, RUN/preflight/automated-sessions.json and
RUN/preflight/prompt-sources-pending.json, and prints the `entrypoints:` and
`prompt_sources:` lines for RUN/preflight/tools.txt.

Rules (the reference states them with examples; this file is their implementation):
- A session is in the window when any of its main-thread entries is at or after CUTOFF.
  Its `cwd` is the cwd of its first typed message, else of its first entry.
- The first user message is the first main-thread user entry that is not a tool result
  and not `isMeta`. Its text is the string content, or the text blocks joined by "\\n".
  A message carrying a <command-name> tag is compared as "/name" plus " args" when
  <command-args> is non-empty, so "/fe-kit:review" typed with no arguments is bare.
- automated = true when: the entrypoint starts with "sdk"; or the first user message's
  promptSource is a known non-typed value; or that message has no promptSource (older
  transcripts) and the same normalised text opens 3 or more sessions, is at least 40
  characters long and is not a bare slash command.
- A promptSource in the kept list is the person, never automated, however often the
  same prompt repeats (typed retries are not a script).
- A promptSource in neither list makes the session "pending": the person is asked
  whether the value is theirs, and the script is re-run with it added to --kept or
  --not-typed.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import sys
from collections import Counter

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


def is_typed(e: dict, kept: set[str]) -> bool:
    ps = e.get("promptSource")
    if ps is not None:
        return ps in kept
    content = (e.get("message") or {}).get("content")
    return isinstance(content, str) and not any(t in content for t in LOCAL_TAGS)


def _digest(e: dict | None) -> tuple:
    if e is None:
        return None, None, None, False
    norm = normalise(message_text((e.get("message") or {}).get("content")))
    return e.get("promptSource"), hashlib.sha256(norm.encode("utf-8")).hexdigest(), len(norm), is_bare_command(norm)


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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cfg", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--cutoff", required=True)
    ap.add_argument("--kept", default=",".join(KEPT_DEFAULT))
    ap.add_argument("--not-typed", default=",".join(NOT_TYPED_DEFAULT))
    a = ap.parse_args(argv)
    kept = {x for x in a.kept.split(",") if x}
    not_typed = {x for x in a.not_typed.split(",") if x} - kept
    rows, auto, pending = build(a.cfg, a.cutoff, kept, not_typed)
    pre = os.path.join(a.run, "preflight")
    os.makedirs(pre, exist_ok=True)
    with open(os.path.join(pre, "sessions.jsonl"), "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    for name, obj in (("automated-sessions.json", auto), ("prompt-sources-pending.json", pending)):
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
