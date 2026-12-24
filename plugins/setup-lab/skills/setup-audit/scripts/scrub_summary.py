#!/usr/bin/env python3
"""Scrubber for the report's shareable summary (references/08-apply-verify.md §10.4).
Standard library only.

  python3 -I scrub_summary.py --report RUN/report/report.md --template templates/report.md
      [--config RUN/audit-config.yaml] [--items RUN/inventory/items.jsonl]
      [--state RUN/state.json] [--tasks RUN/tasks ...] [--out RUN/report/shareable-check.json]

Checks only the text between <!-- shareable:start --> and <!-- shareable:end -->.
The section must hold the run-status rows (REQUIRED_ROWS), each with an allowed value,
so a stopped or reduced run never reads as a finished one. The rows must agree with each
other (`completed` only for a full or partial run at P11; a triage-only run reaches at
most P3) and, with --state, with state.json: mode, phase reached and stop reason, and the
stop-reason rule of 08 §Stopped runs. Every --tasks path must exist (a mistyped path
would silently turn the prompt-leak check off), except that with --state a run whose
phase reached is before P5 has no tasks yet: a missing tasks directory is then skipped.
It passes when every placeholder is filled and the text holds nothing but the template's own words, numbers, model
IDs and the known stack labels, and none of: inline code or code blocks, URLs,
emails, paths or file names, secret patterns, inventory item IDs, names of repos,
plugins, marketplaces or items, and any six-word run from a task prompt.
Exit 0 on pass, 1 on findings, 2 on a usage error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import parse_prereg_text  # noqa: E402  (same YAML subset as audit-config.yaml)

START, END = "<!-- shareable:start -->", "<!-- shareable:end -->"

# Values the summary may hold that are not words of the template itself.
STACKS = {"node-pnpm", "node-npm", "node-yarn", "node-bun", "python-uv", "python-poetry",
          "python-pip", "go", "rust", "make", "other"}
EXTRA_WORDS = STACKS | {"macos", "linux", "low", "medium", "high", "xhigh", "max",
                        "pass", "fail", "none", "yes", "no", "default"}

# Run-status rows every shareable summary carries (08-apply-verify.md §10.4), with their values.
PHASES = {f"p{i}" for i in range(12)} | {"pf"}
STOP_REASONS = {"completed", "triage only chosen", "partial run chosen", "setup too small", "no git history",
                "no api key", "budget reached", "stop condition", "person stopped"}
REQUIRED_ROWS = {"run mode": {"full", "partial", "triage only"},
                 "phase reached": PHASES,
                 "stopped because": STOP_REASONS}

WORD = re.compile(r"[A-Za-z][A-Za-z_'-]*[A-Za-z]|[A-Za-z]")
NUMBER = re.compile(r"^[+\-−±]?\d[\d,]*(\.\d+)?%?$")
MODEL_ID = re.compile(r"\bclaude-[a-z0-9][a-z0-9.\-]*\b")

DENY = [
    ("unfilled", re.compile(r"<[^>]*>")),
    ("code", re.compile(r"`|^\s*(```|~~~)")),
    ("url", re.compile(r"\b[a-z][a-z0-9+.-]*://|\bwww\.", re.I)),
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("path", re.compile(r"(?:^|[\s(\[\"'])(?:~|\.{1,2})?/[\w.\-]+|\b[A-Za-z]:\\|\\\\[\w.]")),
    ("file", re.compile(r"\b[\w-]+\.(?:md|mdx|py|ts|tsx|js|jsx|mjs|cjs|json|jsonl|ya?ml|toml|lock|go|rs|rb|"
                        r"java|kt|swift|sh|txt|css|scss|html|sql|env|cfg|ini)\b", re.I)),
    ("item_id", re.compile(r"\b(?:doc|u|sk|ag|cmd|hk|perm|mcp|mem|ctl|plugin):[\w:#.@/-]+")),
]
SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"\b[A-Z][A-Z0-9_]{2,}=\S{16,}"),
    re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s@/]+@"),
]


def section(text: str) -> tuple[list[tuple[int, str]], str | None]:
    """Lines strictly between the markers, with 1-based line numbers."""
    lines = text.splitlines()
    starts = [i for i, l in enumerate(lines) if l.strip() == START]
    ends = [i for i, l in enumerate(lines) if l.strip() == END]
    if len(starts) != 1 or len(ends) != 1 or ends[0] <= starts[0]:
        return [], "exactly one shareable:start marker followed by one shareable:end marker is required"
    return [(i + 1, lines[i]) for i in range(starts[0] + 1, ends[0])], None


def words(text: str) -> list[str]:
    return [w.lower() for w in WORD.findall(MODEL_ID.sub(" ", text))]


def shingles(ws: list[str], k: int = 6) -> set[tuple[str, ...]]:
    return {tuple(ws[i:i + k]) for i in range(len(ws) - k + 1)}


def config_names(path: str) -> set[str]:
    with open(path, encoding="utf-8") as fh:
        cfg = parse_prereg_text(fh.read())
    names: set[str] = set()
    for repo in (cfg.get("repos") or {}).values():
        if not isinstance(repo, dict):
            continue
        for key in ("path", "snapshot_of"):   # a snapshot's own folder name is the person's (N5)
            if repo.get(key):
                names.add(os.path.basename(str(repo[key]).rstrip("/")))
    for src in (cfg.get("plugin_sources") or {}).values():
        if not isinstance(src, dict):
            continue
        if src.get("path"):
            names.add(os.path.basename(str(src["path"]).rstrip("/")))
        if src.get("marketplace"):
            names.add(str(src["marketplace"]))
        plugins = src.get("plugins") or []
        names.update(str(p) for p in (plugins if isinstance(plugins, list) else [plugins]))
    for f in ((cfg.get("instructions") or {}).get("shared_files") or {}).values():
        if isinstance(f, dict) and f.get("read_by"):
            names.add(str(f["read_by"]))
    return {n for n in names if n}


def item_names(path: str) -> set[str]:
    names: set[str] = set()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            parts = str(row.get("id", "")).split(":")[1:]
            names.update(p.split("#")[0] for p in parts)
            src = str(row.get("source") or "")
            if ":" in src:
                names.update(re.split(r"[@:]", src.split(":", 1)[1]))
    return {n for n in names if n and n not in ("user",)}


def task_shingles(dirs: list[str]) -> set[tuple[str, ...]]:
    out: set[tuple[str, ...]] = set()
    for d in dirs:
        for root, _, files in os.walk(d):
            for f in files:
                if f in ("task.yaml", "reference.md") or f.endswith(".prompt.txt"):
                    with open(os.path.join(root, f), encoding="utf-8", errors="replace") as fh:
                        out |= shingles(words(fh.read()))
    return out


MODE_WORDS = {"triage-only": "triage only", "partial": "partial", "full": "full"}
TRIAGE_PHASES = {"p0", "p1", "p2", "p3"}


def phase_number(phase: str) -> int:
    """P0..P11 -> 0..11; PF counts as after P6 (it starts after G6)."""
    return 6 if phase == "pf" else int(phase[1:]) if phase[1:].isdigit() else -1


def expected_reason(state: dict) -> str | None:
    """08 §Stopped runs: a triage-only run chosen on a small or impossible setup names that cause."""
    mode = state.get("mode") or {}
    if mode.get("name") == "triage-only":
        return {"not-worthwhile": "setup too small", "impossible": "no git history"}.get(
            mode.get("verdict"), "triage only chosen")
    return None


def status_findings(status: dict, state: dict | None) -> list[tuple[int, str, str]]:
    """Run-status rows that contradict each other or state.json."""
    out = []
    get = lambda k: status.get(k, (0, None))  # noqa: E731
    (nm, mode), (nph, phase), (nr, reason) = get("run mode"), get("phase reached"), get("stopped because")
    if reason == "completed" and not (mode in ("full", "partial") and phase == "p11"):
        out.append((nr, "status_mismatch", "completed needs a full or partial run that reached P11"))
    if mode == "triage only" and phase is not None and phase not in TRIAGE_PHASES:
        out.append((nph, "status_mismatch", f"a triage-only run cannot reach {phase}"))
    if state is None:
        return out
    want_mode = MODE_WORDS.get((state.get("mode") or {}).get("name"))
    if want_mode and mode != want_mode:
        out.append((nm, "state_mismatch", f"run mode {mode}, state.json says {want_mode}"))
    stop = state.get("stop") or {}
    want_phase = str(stop.get("phase_reached") or "").lower() or None
    want_reason = str(stop.get("reason") or "").lower() or None
    if want_phase and phase != want_phase:
        out.append((nph, "state_mismatch", f"phase reached {phase}, state.json says {want_phase}"))
    if want_reason and reason != want_reason:
        out.append((nr, "state_mismatch", f"stopped because {reason}, state.json says {want_reason}"))
    if not want_reason and reason != "completed":
        out.append((nr, "state_mismatch", "state.json has no stop: the run completed"))
    exp = expected_reason(state)
    if exp and reason in ("triage only chosen", "setup too small", "no git history") and reason != exp:
        out.append((nr, "stop_reason_rule", f"verdict {(state.get('mode') or {}).get('verdict')}: use '{exp}'"))
    return out


def scrub(report: str, template: str, banned: set[str] = frozenset(),
          prompt_shingles: set[tuple[str, ...]] = frozenset(), state: dict | None = None) -> dict:
    findings: list[dict] = []
    tsec, err = section(template)
    if err:
        return {"pass": False, "findings": [{"line": 0, "kind": "template", "text": err}], "checked_lines": 0}
    rsec, err = section(report)
    if err:
        return {"pass": False, "findings": [{"line": 0, "kind": "markers", "text": err}], "checked_lines": 0}
    ttext = "\n".join(l for _, l in tsec)
    vocab = set(words(ttext)) | EXTRA_WORDS
    allowed_shingles = shingles(words(ttext))
    banned_l = {b.lower() for b in banned if b.lower() not in vocab and len(b) >= 2}

    def add(n: int, kind: str, text: str) -> None:
        findings.append({"line": n, "kind": kind, "text": text})

    all_words: list[tuple[int, str]] = []
    for n, line in rsec:
        if any(p.search(line) for p in SECRETS):
            add(n, "secret", "[REDACTED]")
            continue
        for kind, pat in DENY:
            m = pat.search(line)
            if m:
                add(n, kind, m.group(0).strip())
        low = line.lower()
        for b in sorted(banned_l):
            if re.search(r"(?<![\w-])" + re.escape(b) + r"(?![\w-])", low):
                add(n, "name", b)
        for tok in re.split(r"[\s|/<>(),:;=*]+", MODEL_ID.sub(" ", line)):
            tok = tok.strip(".!?\"'[]{}")
            if not tok or NUMBER.match(tok) or not re.search(r"[A-Za-z]", tok):
                continue
            for w in words(tok):
                if w not in vocab:
                    add(n, "vocabulary", w)
        all_words += [(n, w) for w in words(line)]

    status = {}
    for n, line in rsec:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].lower() in REQUIRED_ROWS:
            status[cells[0].lower()] = (n, cells[1].lower().rstrip("."))
    for name, allowed in REQUIRED_ROWS.items():
        if name not in status:
            add(0, "missing_row", name)
        elif status[name][1] not in allowed:
            add(status[name][0], "bad_value", f"{name}: {status[name][1]}")
    for n, kind, text in status_findings(status, state):
        add(n, kind, text)

    ws = [w for _, w in all_words]
    for i in range(len(ws) - 5):
        sh = tuple(ws[i:i + 6])
        if sh in prompt_shingles and sh not in allowed_shingles:
            add(all_words[i][0], "prompt_text", " ".join(sh))

    return {"pass": not findings, "findings": findings, "checked_lines": len(rsec)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True)
    ap.add_argument("--template", required=True)
    ap.add_argument("--config")
    ap.add_argument("--items")
    ap.add_argument("--tasks", action="append", default=[])
    ap.add_argument("--state")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    try:
        with open(a.report, encoding="utf-8") as fh:
            report = fh.read()
        with open(a.template, encoding="utf-8") as fh:
            template = fh.read()
        banned: set[str] = set()
        if a.config:
            banned |= config_names(a.config)
        if a.items:
            banned |= item_names(a.items)
        state = None
        if a.state:
            with open(a.state, encoding="utf-8") as fh:
                state = json.load(fh)
        missing = [t for t in a.tasks if not os.path.isdir(t)]
        tasks = [t for t in a.tasks if t not in missing]
        if missing:
            phase = str(((state or {}).get("stop") or {}).get("phase_reached") or "").lower()
            if state is not None and phase and phase_number(phase) < 5:
                print(f"scrub_summary: no tasks yet (phase reached {phase}); skipped: {', '.join(missing)}",
                      file=sys.stderr)
            else:
                raise OSError(f"--tasks is not a directory: {', '.join(missing)}")
        prompts = task_shingles(tasks)
    except (OSError, ValueError) as e:
        print(f"scrub_summary: {e}", file=sys.stderr)
        return 2
    result = scrub(report, template, banned, prompts, state)
    text = json.dumps(result, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(f"scrub_summary: {'PASS' if result['pass'] else 'FAIL'}, "
          f"{len(result['findings'])} findings in {result['checked_lines']} lines")
    for f in result["findings"]:
        print(f"  line {f['line']}: {f['kind']}: {f['text']}")
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
