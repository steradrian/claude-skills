#!/usr/bin/env python3
"""Offline token cost of one installed plugin, read from its files (01-preflight-inventory.md §1.2).
Standard library only. Makes no network call and runs nothing from the plugin.

    python3 -I plugin_costs.py --plugin NAME --marketplace MK --dir INSTALL_PATH [--out FILE]

INSTALL_PATH is the plugin's `installPath` from CFG/plugins/installed_plugins.json: that is
the copy that runs. Components are read from the default directories (skills/*/SKILL.md,
agents/*.md, commands/**/*.md) plus any extra paths `.claude-plugin/plugin.json` lists
under `skills`, `agents` or `commands`.

Costs use the same estimate as the rest of the workflow, characters / 4:
- always-on: frontmatter `name` + `description`; 0 when `disable-model-invocation: true`;
- on-invoke: the body after the frontmatter.
Each row is an items.jsonl row without `sha256` and `usage` (the caller adds them) and
with cost_method "chars/4 (offline, plugin files)". Hooks and MCP servers are counted
in the summary line for reconcile.txt; their always-on cost is not knowable offline.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

METHOD = "chars/4 (offline, plugin files)"


def split_frontmatter(text: str) -> tuple[dict, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return {}, text
    fm: dict = {}
    key = None
    block: list[str] = []
    for line in lines[1:end]:
        if key and (line.startswith((" ", "\t")) or not line.strip()):
            block.append(line.strip())
            continue
        if key:
            fm[key] = " ".join(x for x in block if x)
            key, block = None, []
        k, sep, v = line.partition(":")
        if not sep or line.startswith((" ", "\t", "-")):
            continue
        k, v = k.strip(), v.strip()
        if v in ("|", ">", "|-", ">-", "|+", ">+", ""):
            key, block = k, []
        else:
            fm[k] = v.strip("\"'")
    if key:
        fm[key] = " ".join(x for x in block if x)
    return fm, "\n".join(lines[end + 1:])


def _paths(value, root: str) -> list[str]:
    vals = value if isinstance(value, list) else [value] if isinstance(value, str) else []
    return [os.path.normpath(os.path.join(root, v)) for v in vals]


def component_files(root: str) -> dict[str, list[str]]:
    manifest = {}
    try:
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError):
        pass
    dirs = {"skill": [os.path.join(root, "skills")] + _paths(manifest.get("skills"), root),
            "agent": [os.path.join(root, "agents")] + _paths(manifest.get("agents"), root),
            "command": [os.path.join(root, "commands")] + _paths(manifest.get("commands"), root)}
    out: dict[str, set[str]] = {k: set() for k in dirs}
    for d in dirs["skill"]:
        out["skill"] |= set(glob.glob(os.path.join(d, "*", "SKILL.md")))
        if os.path.isfile(os.path.join(d, "SKILL.md")):
            out["skill"].add(os.path.join(d, "SKILL.md"))
    for kind in ("agent", "command"):
        for d in dirs[kind]:
            if os.path.isfile(d) and d.endswith(".md"):
                out[kind].add(d)
            out[kind] |= set(glob.glob(os.path.join(d, "**", "*.md"), recursive=True) if kind == "command"
                             else glob.glob(os.path.join(d, "*.md")))
    return {k: sorted(v) for k, v in out.items()}


def cost_rows(plugin: str, marketplace: str, root: str) -> list[dict]:
    prefix = {"skill": "sk", "agent": "ag", "command": "cmd"}
    rows = []
    for kind, files in component_files(root).items():
        for path in files:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            fm, body = split_frontmatter(text)
            if kind == "skill":
                name = fm.get("name") or os.path.basename(os.path.dirname(path))
            else:
                name = fm.get("name") or os.path.splitext(os.path.basename(path))[0]
            invocable = str(fm.get("disable-model-invocation", "")).lower() != "true"
            always = (len(name) + len(fm.get("description", ""))) // 4 if invocable else 0
            rows.append({"id": f"{prefix[kind]}:{plugin}:{name}", "kind": kind,
                         "source": f"plugin:{plugin}@{marketplace}", "path": path, "tracked": None,
                         "always_on_tokens": always, "on_invoke_tokens": len(body) // 4,
                         "cost_method": METHOD, "model_invocable": invocable})
    return rows


def other_counts(root: str) -> dict[str, int]:
    hooks = 0
    try:
        with open(os.path.join(root, "hooks", "hooks.json"), encoding="utf-8") as fh:
            for groups in (json.load(fh).get("hooks") or {}).values():
                hooks += sum(len((g or {}).get("hooks") or []) for g in groups or [])
    except (OSError, ValueError, AttributeError):
        pass
    servers = 0
    for name in (".mcp.json", os.path.join(".claude-plugin", "plugin.json")):
        try:
            with open(os.path.join(root, name), encoding="utf-8") as fh:
                servers += len(json.load(fh).get("mcpServers") or {})
        except (OSError, ValueError, AttributeError):
            pass
    return {"hooks": hooks, "mcp_servers": servers}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--plugin", required=True)
    ap.add_argument("--marketplace", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if not os.path.isdir(a.dir):
        print(f"plugin_costs: --dir is not a directory: {a.dir} (check installPath)", file=sys.stderr)
        return 2
    rows = cost_rows(a.plugin, a.marketplace, a.dir)
    text = "".join(json.dumps(r) + "\n" for r in rows)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    kinds = {k: sum(1 for r in rows if r["kind"] == k) for k in ("skill", "agent", "command")}
    print(f"{a.plugin}: {kinds} {other_counts(a.dir)}; always_on_tokens "
          f"{sum(r['always_on_tokens'] for r in rows)}; method {METHOD}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
