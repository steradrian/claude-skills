#!/usr/bin/env python3
"""Verify a config backup (references/01-preflight-inventory.md §0.3 step 3). Standard library only.

  python3 -I backup_verify.py --backup RUN/backup [--claude-json PATH]

Reads <backup>/config.tar.gz and <backup>/manifest.sha256, hashes every archived file
in memory (nothing is extracted, so nothing has to be deleted afterwards), and writes
<backup>/verify.txt: one line per problem, then a last line `mismatches: <n>`.
macOS AppleDouble members (`._*`) are skipped and counted. CLAUDE_JSON, which running
sessions rewrite constantly, is compared by its `mcpServers` value against the live
file instead of by its whole-file hash. Never prints any file's contents.
Exit 0 when mismatches is 0, 1 otherwise, 2 on a usage error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tarfile


def manifest(path: str) -> dict[str, str]:
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                digest, _, rel = line.rstrip("\n").partition("  ")
                out[rel] = digest
    return out


def _mcp(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8")).get("mcpServers")
    except (ValueError, AttributeError, UnicodeDecodeError):
        return ValueError


def verify(backup: str, claude_json: str | None) -> tuple[list[str], int]:
    expected = manifest(os.path.join(backup, "manifest.sha256"))
    # The list holds real paths (backup_files.py); CLAUDE_JSON may be a symlink into a dotfiles repo.
    skip = {p.lstrip("/") for p in (claude_json, os.path.realpath(claude_json)) if p} if claude_json else set()
    problems: list[str] = []
    metadata = 0
    seen: set[str] = set()
    with tarfile.open(os.path.join(backup, "config.tar.gz"), "r:gz") as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            if os.path.basename(m.name).startswith("._"):
                metadata += 1
                continue
            fh = tf.extractfile(m)
            raw = fh.read() if fh else b""
            seen.add(m.name)
            if m.name in skip:
                try:
                    with open(claude_json, "rb") as live:
                        live_mcp = _mcp(live.read())
                except OSError:
                    live_mcp = ValueError
                if _mcp(raw) is ValueError or _mcp(raw) != live_mcp:
                    problems.append(f"mcpServers differ from the live file: {m.name}")
                continue
            if m.name not in expected:
                problems.append(f"archived but not in manifest: {m.name}")
            elif hashlib.sha256(raw).hexdigest() != expected[m.name]:
                problems.append(f"hash differs: {m.name}")
    problems += [f"in manifest but not archived: {rel}" for rel in sorted(set(expected) - seen)]
    return problems, metadata


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backup", required=True)
    ap.add_argument("--claude-json")
    a = ap.parse_args(argv)
    try:
        problems, metadata = verify(a.backup, a.claude_json)
    except (OSError, tarfile.TarError) as e:
        print(f"backup_verify: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    lines = problems + [f"macos_metadata_members_ignored: {metadata}", f"mismatches: {len(problems)}"]
    old = os.umask(0o077)
    try:
        with open(os.path.join(a.backup, "verify.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    finally:
        os.umask(old)
    print(f"backup_verify: mismatches: {len(problems)}; macOS metadata members ignored: {metadata}")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
