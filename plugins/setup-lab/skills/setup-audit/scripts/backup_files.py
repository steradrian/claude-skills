#!/usr/bin/env python3
"""List the files of a config backup (01-preflight-inventory.md §0.3). Standard library only.

  python3 -I backup_files.py --out-dir RUN/backup PATH ...

Expands every PATH (file or directory; a missing one is skipped) and writes, without reading
any file's contents:

  files.txt   one real path per line, relative to `/`, sorted, each once
  links.txt   every symlink met on the way: `<link path>\t<target as stored>`

Symlinks are followed: a skill kept elsewhere and linked into a skills directory is live
config like any other. Files are listed under their real path, so a restore writes the file
itself and never replaces the link with a copy. A directory is entered once, so a link loop
ends. `node_modules` and `.DS_Store` are left out. Exit 1 when a link points nowhere (it is
still recorded in links.txt), 0 otherwise.
"""
from __future__ import annotations

import argparse
import os
import sys

SKIP = {"node_modules", ".DS_Store"}


def expand(paths: list[str]) -> tuple[list[str], dict[str, str], list[str]]:
    files: set[str] = set()
    links: dict[str, str] = {}
    broken: list[str] = []
    entered: set[str] = set()
    stack = [os.path.abspath(p) for p in paths]
    while stack:
        p = stack.pop()
        if os.path.islink(p):
            links[p] = os.readlink(p)
            if not os.path.exists(p):
                broken.append(p)
                continue
        real = os.path.realpath(p)
        if os.path.isfile(p):
            files.add(real)
        elif os.path.isdir(p) and real not in entered:
            entered.add(real)
            stack += [os.path.join(p, n) for n in os.listdir(p) if n not in SKIP]
    return sorted(files), links, sorted(broken)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("paths", nargs="+")
    a = ap.parse_args(argv)
    files, links, broken = expand(a.paths)
    bad = [f for f in files if "\n" in f]
    if bad:
        print(f"backup_files: {len(bad)} file names contain a line break and cannot be listed", file=sys.stderr)
        return 2
    os.makedirs(a.out_dir, exist_ok=True)
    with open(os.path.join(a.out_dir, "files.txt"), "w", encoding="utf-8") as fh:
        fh.writelines(f.lstrip("/") + "\n" for f in files)
    with open(os.path.join(a.out_dir, "links.txt"), "w", encoding="utf-8") as fh:
        fh.writelines(f"{k}\t{v}\n" for k, v in sorted(links.items()))
    print(f"backup_files: {len(files)} files; {len(links)} symlinks; broken: {len(broken)}")
    for b in broken:
        print(f"broken link: {b}", file=sys.stderr)
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
