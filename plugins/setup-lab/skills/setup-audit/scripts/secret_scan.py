#!/usr/bin/env python3
"""Secret scanner and redactor (references/01-preflight-inventory.md §0.1 step 8, 03 §5.7).
Standard library only. It never prints, stores or returns a secret's value.

  python3 -I secret_scan.py scan --out RUN/preflight/secret-scan.json \
      [--transcripts CFG/projects] [--history CFG/history.jsonl] \
      [--instruction-files RUN/preflight/instruction-files.json] [PATH ...]
  python3 -I secret_scan.py redact < text > redacted     (count of replacements on stderr)

`scan` walks the given files and directories (.jsonl, .json, .md, .txt, .yaml, .yml,
.toml, .env*), parses JSONL lines and scans every string inside them, and writes
counts by kind and locations (path, line, kind) only; emails get locations too, in
`personal_locations`. `rotate` lists the kinds the person should rotate. Before 0.2 has
written instruction-files.json, a missing --instruction-files file is read as empty with
a warning, and the output says `instruction_files_read: false`; G0 needs the re-run
after 0.2 (`true`). A high-entropy token that matches no named pattern is reported as
`high-entropy` ("check whether this is a secret"). Emails are counted as personal data.

`redact` replaces every secret with [REDACTED] and every email with [EMAIL]. Every
step that hands prompt text to a subagent, stores a task, or stores a test run's
output runs text through it first.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections import Counter

# Start of a token: not after a letter or digit, except after a literal escape such as "\\n"
# (text pasted from JSON or logs often keeps "\\n" before the value).
PRE = r"(?:(?<![A-Za-z0-9])|(?<=\\[nrt]))"
PATTERNS: list[tuple[str, re.Pattern]] = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)")),
    ("anthropic-key", re.compile(PRE + r"sk-ant-[A-Za-z0-9_\-]{16,}")),
    ("openai-key", re.compile(PRE + r"sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}")),
    ("github-token", re.compile(PRE + r"(?:(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("aws-access-key-id", re.compile(PRE + r"(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])")),
    ("aws-secret-key", re.compile(r"(?i)aws.{0,20}secret.{0,20}?['\"=:\s]+[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+])")),
    ("slack-token", re.compile(PRE + r"xox[abposr]-[A-Za-z0-9-]{10,}")),
    ("slack-webhook", re.compile(r"https://hooks\.slack\.com/services/[A-Za-z0-9/_-]+")),
    ("jwt", re.compile(PRE + r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("credential-url", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@'\"]+:[^\s@/'\"]+@")),
    ("env-secret", re.compile(r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD)[A-Z0-9_]*"
                              r"\s*[=:]\s*['\"]?(?!\[REDACTED\])[^\s'\"$<{]{12,}")),
]
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
CANDIDATE = re.compile(r"(?<![A-Za-z0-9+_=-])[A-Za-z0-9+_=-]{32,}(?![A-Za-z0-9+_=-])")
ENTROPY_MIN = 4.3
NOT_ROTATED = {"high-entropy"}
TEXT_EXT = (".jsonl", ".json", ".md", ".txt", ".yaml", ".yml", ".toml")


def entropy(s: str) -> float:
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def high_entropy(token: str) -> bool:
    has = (any(c.islower() for c in token), any(c.isupper() for c in token), any(c.isdigit() for c in token))
    if sum(has) < 3:
        return False  # hex digests, UUIDs and lowercase slugs are not flagged
    return entropy(token) >= ENTROPY_MIN


def find(text: str) -> list[tuple[str, int, int]]:
    """(kind, start, end) for every secret in text; named patterns first, then high entropy."""
    spans: list[tuple[str, int, int]] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= x or a >= y for x, y in taken)

    for kind, pat in PATTERNS:
        for m in pat.finditer(text):
            if free(m.start(), m.end()):
                spans.append((kind, m.start(), m.end()))
                taken.append((m.start(), m.end()))
    for m in CANDIDATE.finditer(text):
        if free(m.start(), m.end()) and high_entropy(m.group(0)):
            spans.append(("high-entropy", m.start(), m.end()))
            taken.append((m.start(), m.end()))
    return sorted(spans, key=lambda s: s[1])


def redact_text(text: str) -> tuple[str, int]:
    spans = find(text)
    out, last = [], 0
    for _kind, a, b in spans:
        out.append(text[last:a])
        out.append("[REDACTED]")
        last = b
    out.append(text[last:])
    red = "".join(out)
    red, n_mail = EMAIL.subn("[EMAIL]", red)
    return red, len(spans) + n_mail


# Transcript fields that hold IDs, signatures or encoded media, never typed text.
SKIP_KEYS = {"signature", "data", "id", "uuid", "parentUuid", "requestId", "sessionId", "tool_use_id",
             "leafUuid", "messageId"}


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k not in SKIP_KEYS:
                yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def scan_file(path: str) -> list[tuple[int, str]]:
    """(line number, kind) per finding; emails reported as kind `email`."""
    hits: list[tuple[int, str]] = []
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return hits
    with fh:
        for n, line in enumerate(fh, 1):
            texts = [line]
            if path.endswith(".jsonl") and line.strip():
                try:
                    texts = list(_strings(json.loads(line)))
                except ValueError:
                    pass
            for t in texts:
                hits += [(n, kind) for kind, _a, _b in find(t)]
                hits += [(n, "email") for _ in EMAIL.finditer(t)]
    return hits


def files_under(path: str) -> list[str]:
    if os.path.isfile(path):
        return [path]
    out = []
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
        out += [os.path.join(root, f) for f in files
                if f.endswith(TEXT_EXT) or f.startswith(".env")]
    return sorted(out)


def scan(sources: dict[str, list[str]]) -> dict:
    findings: Counter = Counter()
    personal: Counter = Counter()
    locations: list[dict] = []
    personal_locations: list[dict] = []
    counts: dict[str, int] = {}
    seen: set[str] = set()
    for name, paths in sources.items():
        files = [f for p in paths for f in files_under(p) if os.path.exists(p)]
        counts[name] = 0
        for f in files:
            real = os.path.realpath(f)
            if real in seen:
                continue
            seen.add(real)
            counts[name] += 1
            for line, kind in scan_file(f):
                if kind == "email":
                    personal[kind] += 1
                    personal_locations.append({"path": f, "line": line, "kind": kind, "source": name})
                    continue
                findings[kind] += 1
                locations.append({"path": f, "line": line, "kind": kind, "source": name})
    rotate = sorted(k for k in findings if k not in NOT_ROTATED)
    return {"sources": counts, "files_scanned": len(seen), "findings": dict(sorted(findings.items())),
            "personal_data": dict(personal), "locations": locations, "personal_locations": personal_locations,
            "rotate": rotate,
            "check": ["high-entropy"] if findings.get("high-entropy") else []}


def instruction_paths(path: str) -> list[str]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return [f["path"] for f in data.get("files", []) if isinstance(f, dict) and isinstance(f.get("path"), str)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--out", required=True)
    s.add_argument("--transcripts", action="append", default=[])
    s.add_argument("--history", action="append", default=[])
    s.add_argument("--instruction-files")
    s.add_argument("paths", nargs="*")
    sub.add_parser("redact")
    a = ap.parse_args(argv)
    if a.cmd == "redact":
        text, n = redact_text(sys.stdin.read())
        sys.stdout.write(text)
        print(f"secret_scan: {n} replacements", file=sys.stderr)
        return 0
    instr: list[str] = []
    read = False
    if a.instruction_files and not os.path.exists(a.instruction_files):
        print(f"secret_scan: warning: {a.instruction_files} does not exist yet; instruction files not scanned. "
              "Re-run after 0.2 writes it.", file=sys.stderr)
    elif a.instruction_files:
        try:
            instr, read = instruction_paths(a.instruction_files), True
        except (OSError, ValueError) as e:
            print(f"secret_scan: {e}", file=sys.stderr)
            return 2
    res = scan({"transcripts": a.transcripts, "history": a.history,
                "instruction-files": instr + list(a.paths)})
    res["instruction_files_read"] = read
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
        fh.write("\n")
    total = sum(res["findings"].values())
    print(f"secret_scan: {res['files_scanned']} files; {total} possible secrets "
          f"{res['findings']}; rotate: {', '.join(res['rotate']) or 'none'}; "
          f"emails: {res['personal_data'].get('email', 0)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
