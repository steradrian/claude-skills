#!/usr/bin/env python3
"""Secret scanner and redactor (references/01-preflight-inventory.md §0.1 step 8, 03 §5.7).
Standard library only. It never prints, stores or returns a secret's value.

  python3 -I secret_scan.py scan --out RUN/preflight/secret-scan.json \
      [--transcripts CFG/projects] [--history CFG/history.jsonl] \
      [--instruction-files RUN/preflight/instruction-files.json] [PATH ...] \
      [--jobs N] [--max-seconds S]
  python3 -I secret_scan.py redact < text > redacted     (count of replacements on stderr)

`scan` walks the given files and directories (.jsonl, .json, .md, .txt, .yaml, .yml,
.toml, .env*), parses JSONL lines and scans every string inside them, and writes
counts by kind and locations (path, line, kind) only; emails get locations too, in
`personal_locations`. `rotate` lists the kinds the person should rotate. Before 0.2 has
written instruction-files.json, a missing --instruction-files file is read as empty with
a warning, and the output says `instruction_files_read: false`; G0 needs the re-run
after 0.2 (`true`). Emails are counted as personal data.

It is parallel and resumable. Files are cut into shards at line boundaries and scanned by
worker processes at low priority; each finished shard is appended to `<out>.cache.jsonl`
(counts and line numbers only), keyed by path, size, mtime and this script's hash. Run the
same command again after an interruption, or after 0.2, and only new or changed files are
read. With --max-seconds it stops cleanly when the time is up: exit 3, `--out` untouched,
run it again to continue.

A long random-looking token that matches no named pattern is counted as `high-entropy`
("check whether this is a secret"): per file in `high_entropy_files`, highest first, never
one row per hit. The scan skips encoded media (unbroken runs over BLOB_CHARS characters) and
slugs. Every list is capped; `omitted` says how much was left out, and the counts in
`findings` and `personal_data` are always complete.

`redact` replaces every secret with [REDACTED] and every email with [EMAIL]. It keeps the
wide high-entropy rule, without the scan's exceptions: over-redacting is harmless. Every
step that hands prompt text to a subagent, stores a task, or stores a test run's
output runs text through it first.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing
import os
import re
import sys
import time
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
# Literal text each named pattern cannot match without. Skipping a pattern whose text is
# absent changes no result and makes the scan several times faster.
NEEDLES: dict[str, tuple[str, ...]] = {
    "private-key": ("PRIVATE KEY-----",), "anthropic-key": ("sk-ant-",), "openai-key": ("sk-",),
    "github-token": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"),
    "aws-access-key-id": ("AKIA", "ASIA"), "slack-token": ("xox",), "slack-webhook": ("hooks.slack.com",),
    "jwt": ("eyJ",), "credential-url": ("://",), "env-secret": ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "PWD"),
}
RUN = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
BLOB_CHARS = 200       # a longer unbroken run is encoded media or a data dump, not a pasted token
SOLID_CHARS = 16       # a random token has an unbroken alphanumeric stretch this long; a slug has not
SHARD_BYTES = 32 << 20
MAX_LINES = 20         # location rows per file and named kind
MAX_ROWS = 5000        # rows in each output list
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


def scan_candidates(text: str):
    """High-entropy candidates for the scan: CANDIDATE tokens outside encoded blobs, with a solid mixed stretch."""
    for run in RUN.finditer(text):
        if run.end() - run.start() > BLOB_CHARS:
            continue
        for m in CANDIDATE.finditer(run.group(0)):
            if any(len(p) >= SOLID_CHARS and any(c.islower() for c in p) and any(c.isupper() for c in p)
                   and any(c.isdigit() for c in p) for p in re.split(r"[-_=+]", m.group(0))):
                yield run.start() + m.start(), run.start() + m.end(), m.group(0)


def find(text: str, wide: bool = True) -> list[tuple[str, int, int]]:
    """(kind, start, end) for every secret in text; named patterns first, then high entropy.
    `wide` is the redaction rule; the scan passes False (see the module docstring)."""
    if len(text) < 8:
        return []      # shorter than any pattern
    spans: list[tuple[str, int, int]] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= x or a >= y for x, y in taken)

    for kind, pat in PATTERNS:
        needles = NEEDLES.get(kind)
        if needles and not any(n in text for n in needles):
            continue
        for m in pat.finditer(text):
            if free(m.start(), m.end()):
                spans.append((kind, m.start(), m.end()))
                taken.append((m.start(), m.end()))
    tokens = ((m.start(), m.end(), m.group(0)) for m in CANDIDATE.finditer(text)) if wide else scan_candidates(text)
    for a, b, token in tokens:
        if high_entropy(token) and free(a, b):
            spans.append(("high-entropy", a, b))   # tokens never overlap each other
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


# Transcript fields that hold IDs, signatures, branch names or encoded media, never typed text.
SKIP_KEYS = {"signature", "data", "id", "uuid", "parentUuid", "requestId", "sessionId", "tool_use_id",
             "leafUuid", "messageId", "gitBranch", "branch"}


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


def scan_shard(job: tuple[str, int, int]) -> dict:
    """Scans the lines that start in [start, end) of one file. Returns the number of lines, and per
    kind the hit count and the first MAX_LINES distinct line numbers, relative to the shard."""
    path, start, end = job
    counts: Counter = Counter()
    where: dict[str, list[int]] = {}
    n = 0

    def hit(kind: str) -> None:
        counts[kind] += 1
        rows = where.setdefault(kind, [])
        if len(rows) < MAX_LINES and (not rows or rows[-1] != n):
            rows.append(n)

    with open(path, "rb") as fh:
        if start:
            fh.seek(start - 1)
            fh.readline()     # the line that crosses the boundary belongs to the shard before
        while fh.tell() < end:
            raw = fh.readline()
            if not raw:
                break
            n += 1
            line = raw.decode("utf-8", errors="replace")
            texts = [line]
            if path.endswith(".jsonl") and line.strip():
                try:
                    texts = list(_strings(json.loads(line)))
                except (ValueError, RecursionError):
                    pass
            for t in texts:
                for kind, _a, _b in find(t, wide=False):
                    hit(kind)
                if "@" in t:
                    for _ in EMAIL.finditer(t):
                        hit("email")
    return {"lines": n, "counts": dict(counts), "where": where}


def _worker(job: tuple[str, int, int]) -> tuple[tuple[str, int, int], dict]:
    try:
        return job, scan_shard(job)
    except OSError as e:
        return job, {"lines": 0, "counts": {}, "where": {}, "error": type(e).__name__}


def _low_priority() -> None:
    os.nice(10)


def files_under(path: str) -> list[str]:
    if os.path.isfile(path):
        return [path]
    out = []
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
        out += [os.path.join(root, f) for f in files
                if f.endswith(TEXT_EXT) or f.startswith(".env")]
    return sorted(out)


def shards(path: str, size: int) -> list[tuple[str, int, int]]:
    return [(path, a, min(a + SHARD_BYTES, size)) for a in range(0, size, SHARD_BYTES)]


def _version() -> str:
    with open(os.path.abspath(__file__), "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()[:16]


def load_cache(path: str, version: str) -> dict[tuple, dict]:
    out: dict[tuple, dict] = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                    if r["v"] == version:
                        out[tuple(r["key"])] = r["res"]
                except (ValueError, KeyError, TypeError):
                    continue  # a line cut off when an earlier scan was interrupted
    except OSError:
        pass
    return out


def scan(sources: dict[str, list[str]], cache_path: str | None = None, jobs: int = 1,
         max_seconds: float | None = None) -> dict | None:
    """The scan result, or None when max_seconds ran out first (finished shards are in the cache)."""
    began = time.monotonic()
    counts: dict[str, int] = {}
    files: list[tuple[str, str, list[tuple]]] = []      # path, source, shard keys
    seen: set[str] = set()
    unreadable: list[str] = []
    for name, paths in sources.items():
        counts[name] = 0
        for f in (f for p in paths for f in files_under(p)):
            real = os.path.realpath(f)
            if real in seen:
                continue
            seen.add(real)
            try:
                st = os.stat(f)
            except OSError:
                unreadable.append(f)
                continue
            counts[name] += 1
            files.append((f, name, [(p, a, b, st.st_size, st.st_mtime_ns) for p, a, b in shards(f, st.st_size)]))
    version = _version()
    done = load_cache(cache_path, version) if cache_path else {}
    todo = {k[:3]: k for _f, _n, keys in files for k in keys if k not in done}
    # Largest first, so that one big shard does not run alone at the end.
    order = sorted(todo, key=lambda j: j[1] - j[2])
    fd = os.open(cache_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600) if cache_path else None
    cache = os.fdopen(fd, "a", encoding="utf-8") if fd is not None else None

    def store(job: tuple[str, int, int], res: dict) -> bool:
        """Keeps one result; False when the time is up."""
        done[todo[job]] = res
        if cache and "error" not in res:
            cache.write(json.dumps({"v": version, "key": todo[job], "res": res}) + "\n")
            cache.flush()
        return max_seconds is None or time.monotonic() - began < max_seconds

    in_time = True
    try:
        if cache:
            cache.write("\n")       # closes a line cut off by an interrupted scan
        if jobs > 1 and len(order) > 1:
            with multiprocessing.get_context("spawn").Pool(min(jobs, len(order)), _low_priority) as pool:
                for job, res in pool.imap_unordered(_worker, order):
                    in_time = store(job, res)
                    if not in_time:
                        break        # leaving the block stops the workers
        else:
            for job in order:
                in_time = store(*_worker(job))
                if not in_time:
                    break
    finally:
        if cache:
            cache.close()
    left = sum(1 for k in todo.values() if k not in done)
    if left:
        print(f"secret_scan: time is up; {len(order) - left} of {len(order)} shards done in this run, {left} left. "
              "Run the same command again to continue.", file=sys.stderr)
        return None
    return summarise(files, done, counts, unreadable)


def summarise(files: list, done: dict, counts: dict[str, int], unreadable: list[str]) -> dict:
    findings: Counter = Counter()
    personal: Counter = Counter()
    locations: list[dict] = []
    personal_locations: list[dict] = []
    entropy_files: list[dict] = []
    for path, source, keys in files:
        base = 0
        total: Counter = Counter()
        lines: dict[str, list[int]] = {}
        for k in keys:
            res = done[k]
            if "error" in res and path not in unreadable:
                unreadable.append(path)
            total.update(res["counts"])
            for kind, rel in res["where"].items():
                lines.setdefault(kind, []).extend(base + x for x in rel)
            base += res["lines"]
        for kind, n in sorted(total.items()):
            if kind == "email":
                personal[kind] += n
                personal_locations.append({"path": path, "line": lines[kind][0], "kind": kind, "source": source,
                                           "count": n})
                continue
            findings[kind] += n
            if kind == "high-entropy":
                entropy_files.append({"path": path, "first_line": lines[kind][0], "count": n, "source": source})
            else:
                locations += [{"path": path, "line": x, "kind": kind, "source": source}
                              for x in lines[kind][:MAX_LINES]]
    named = Counter({k: n for k, n in findings.items() if k != "high-entropy"})
    entropy_files.sort(key=lambda r: (-r["count"], r["path"]))
    personal_locations.sort(key=lambda r: (-r["count"], r["path"]))
    # Rare kinds first: a cap must not hide one leaked key behind thousands of rows of another kind.
    locations.sort(key=lambda r: (named[r["kind"]], r["kind"], r["path"], r["line"]))
    omitted = {"locations": max(0, len(locations) - MAX_ROWS),
               "high_entropy_files": max(0, len(entropy_files) - MAX_ROWS),
               "personal_locations": max(0, len(personal_locations) - MAX_ROWS)}
    return {"sources": counts, "files_scanned": len(files), "findings": dict(sorted(findings.items())),
            "personal_data": dict(personal), "locations": locations[:MAX_ROWS],
            "high_entropy_files": entropy_files[:MAX_ROWS], "personal_locations": personal_locations[:MAX_ROWS],
            "omitted": omitted, "max_lines_per_file_and_kind": MAX_LINES, "unreadable": unreadable,
            "rotate": sorted(k for k in findings if k not in NOT_ROTATED),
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
    s.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    s.add_argument("--max-seconds", type=float)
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
                "instruction-files": instr + list(a.paths)}, a.out + ".cache.jsonl", a.jobs, a.max_seconds)
    if res is None:
        return 3
    res["instruction_files_read"] = read
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
        fh.write("\n")
    total = sum(res["findings"].values())
    print(f"secret_scan: {res['files_scanned']} files; {total} possible secrets "
          f"{res['findings']}; rotate: {', '.join(res['rotate']) or 'none'}; "
          f"emails: {res['personal_data'].get('email', 0)}; unreadable files: {len(res['unreadable'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
