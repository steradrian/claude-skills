#!/usr/bin/env python3
"""Every file reached from the person's instruction files (01-preflight-inventory.md §0.2).
Standard library only. Reads files; never runs, fetches or changes anything.

    python3 -I instruction_files.py --home HOME --out RUN/preflight/instruction-files.json \
        [--cfg CFG] [--project-files RUN/preflight/project-files.json] [ROOT ...]

Roots: CFG/CLAUDE.md and CFG/rules/**/*.md (with --cfg), every `instructions` path and
every `parents` path in project-files.json (with --project-files), and any ROOT given.

From each root it follows `@path` imports recursively (cycle-safe, at most MAX_DEPTH hops,
as Claude Code does) and records local Markdown files a root or import points to by path
(a Markdown link or a backticked path that exists). References are recorded, not followed.
Imports and references inside code spans and fenced code blocks are ignored.

Output: {"files": [{"path", "via": "root|import|reference", "from", "depth"}],
         "broken": [{"from", "token", "line"}]}
`broken` lists path-like imports that resolve to no file; P2.5 reports them as stale.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

MAX_DEPTH = 5
FENCE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE = re.compile(r"`[^`\n]*`")
IMPORT = re.compile(r"(?<![\w@`/])@((?:~/|\.{1,2}/|/)?[A-Za-z0-9_.~][^\s`'\"()<>\[\]]*)")
MD_LINK = re.compile(r"\]\(([^)\s#]+\.(?:md|mdx|txt))(?:#[^)]*)?\)")
BACKTICK_PATH = re.compile(r"`((?:~/|\.{1,2}/|/)?[A-Za-z0-9_.\-/~]+\.(?:md|mdx|txt))`")
EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,8}$")


def _lines_outside_fences(text: str):
    in_fence = None
    for n, line in enumerate(text.splitlines(), 1):
        m = FENCE.match(line)
        if m:
            if in_fence is None:
                in_fence = m.group(1)
            elif m.group(1) == in_fence:
                in_fence = None
            continue
        if in_fence is None:
            yield n, line


def is_path_like(token: str) -> bool:
    """An import token that names a file: starts like a path, or ends in a file extension.
    `@types/node` or `@team` is not path-like; `@AGENTS.md` and `@~/.claude/x.md` are."""
    return token.startswith(("~/", "./", "../", "/")) or bool(EXTENSION.search(token))


def find_imports(text: str) -> list[tuple[int, str]]:
    out = []
    for n, line in _lines_outside_fences(text):
        for m in IMPORT.finditer(INLINE_CODE.sub("", line)):
            tok = m.group(1).rstrip(".,;:!?")
            if tok:
                out.append((n, tok))
    return out


def find_references(text: str) -> list[tuple[int, str]]:
    out = []
    for n, line in _lines_outside_fences(text):
        for rx in (MD_LINK, BACKTICK_PATH):
            for m in rx.finditer(line):
                out.append((n, m.group(1)))
    return out


def resolve(token: str, base_dir: str, home: str) -> str:
    if token.startswith("~/"):
        path = os.path.join(home, token[2:])
    elif os.path.isabs(token):
        path = token
    else:
        path = os.path.join(base_dir, token)
    return os.path.realpath(path)


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def walk(roots: list[str], home: str, max_depth: int = MAX_DEPTH) -> dict:
    files: list[dict] = []
    broken: list[dict] = []
    seen: set[str] = set()
    queue: list[tuple[str, str, str | None, int]] = []
    for r in roots:
        if os.path.isfile(r):
            queue.append((os.path.realpath(r), "root", None, 0))
    while queue:
        path, via, parent, depth = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        files.append({"path": path, "via": via, "from": parent, "depth": depth})
        if via == "reference":
            continue
        text = _read(path)
        if text is None:
            continue
        base = os.path.dirname(path)
        for line, tok in find_imports(text):
            if not is_path_like(tok):
                continue
            target = resolve(tok, base, home)
            if not os.path.isfile(target):
                broken.append({"from": path, "token": "@" + tok, "line": line})
            elif depth + 1 <= max_depth and target not in seen:
                queue.append((target, "import", path, depth + 1))
        for _line, tok in find_references(text):
            target = resolve(tok, base, home)
            if os.path.isfile(target) and target not in seen:
                queue.append((target, "reference", path, depth + 1))
    return {"files": files, "broken": broken}


def _chain(start: str, home: str) -> list[str]:
    """start and its parents: up to and including home when start is under home, else up to `/` (not included)."""
    start, home = os.path.realpath(start), os.path.realpath(home)
    out, d = [], start
    under_home = start == home or start.startswith(home + os.sep)
    while os.path.dirname(d) != d:
        out.append(d)
        if under_home and d == home:
            break
        d = os.path.dirname(d)
    return out


def fallback_agents_files(start: str, home: str, skip: tuple[str, ...] = (), always: bool = False) -> list[str]:
    """AGENTS.md files Claude Code loads for a session in `start`: every AGENTS.md in start and its
    parents, but none when any of those directories has a CLAUDE.md (unless `always`). `skip`: files
    and directories that do not count, such as CFG/CLAUDE.md, which is user-level, and LAB."""
    skip_r = tuple(os.path.realpath(x) for x in skip if x)

    def counts(path: str) -> bool:
        r = os.path.realpath(path)
        return os.path.isfile(path) and not any(r == x or r.startswith(x + os.sep) for x in skip_r)

    dirs = _chain(start, home)
    if not always and any(counts(os.path.join(d, *n)) for d in dirs for n in (("CLAUDE.md",), (".claude", "CLAUDE.md"))):
        return []
    return [os.path.join(d, "AGENTS.md") for d in dirs if counts(os.path.join(d, "AGENTS.md"))]


def roots_from(cfg: str | None, project_files: str | None, extra: list[str]) -> list[str]:
    roots: list[str] = []
    if cfg:
        roots.append(os.path.join(cfg, "CLAUDE.md"))
        roots += sorted(glob.glob(os.path.join(cfg, "rules", "**", "*.md"), recursive=True))
    if project_files:
        with open(project_files, encoding="utf-8") as fh:
            pf = json.load(fh)
        for key, entry in pf.items():
            if key == "parents" and isinstance(entry, list):
                roots += [p["path"] for p in entry if isinstance(p, dict) and isinstance(p.get("path"), str)]
            elif isinstance(entry, dict):
                roots += [x["path"] for x in entry.get("instructions") or []
                          if isinstance(x, dict) and isinstance(x.get("path"), str)]
    return roots + list(extra)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cfg")
    ap.add_argument("--project-files")
    ap.add_argument("roots", nargs="*")
    a = ap.parse_args(argv)
    result = walk(roots_from(a.cfg, a.project_files, a.roots), os.path.realpath(a.home))
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1)
        fh.write("\n")
    by_via: dict[str, int] = {}
    for f in result["files"]:
        by_via[f["via"]] = by_via.get(f["via"], 0) + 1
    print(f"files: {len(result['files'])} {by_via}; broken imports: {len(result['broken'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
