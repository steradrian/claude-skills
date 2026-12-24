#!/usr/bin/env python3
"""Gate checks for the setup audit (SKILL.md rule 7). Standard library only.

    python3 -I gatecheck.py RUN G<n>
    python3 -I gatecheck.py RUN G0 --draft LAB/audit-config.yaml     (dry run before 0.9)

Reads RUN/audit-config.yaml and RUN/preregistration.yaml with analyze.load_yaml, and
RUN/state.json. Recomputes every check from raw artifacts, writes RUN/gates/G<n>.json,
prints one line per check, and exits 0 only when every check passes.

--draft reads the unconfirmed config from LAB, writes RUN/gates/G0.draft.json and never passes
the gate: it shows which rows still fail for a reason other than the person's answers. Never
put an unconfirmed copy at RUN/audit-config.yaml.

P0.1 copies this file and analyze.py into RUN/harness/. It ships with G0, G1 and G2. Before
running a later gate, add a function for it to GATES: one check per row of that gate's
table in references/, in the same order. A row that needs the person's words can only
check that a non-empty string is stored; it cannot judge the words.

Never print the contents of CLAUDE_JSON, a project .mcp.json or a settings file: they can
hold credentials. Checks report counts and paths only.
"""
from __future__ import annotations

import datetime as _dt
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze  # noqa: E402
import contradiction_pairs  # noqa: E402
import feasibility  # noqa: E402
import instruction_files  # noqa: E402

FLOW_ROW_STATUSES = {"found", "not found", "dispatched, no flow file found"}
EFFORT_SOURCES = {"model-setting", "setting", "cli-default", "person", "unpinned"}
KEY_SOURCES = {"macos-keychain", "secret-tool", "command", "deferred"}
RELATIONS = {"shared", "copy", "claude-only"}
SHAPE_KEYS = ["os", "claude_version", "main_model", "effort", "transcript_window_days",
              "automated_session_share", "instruction_docs", "skills", "agents", "commands",
              "hooks", "permission_rules", "mcp_servers", "connectors", "memory_files",
              "plugins_enabled", "marketplaces", "local_plugin_sources", "repos_in_scope",
              "stacks", "delegation_flows", "flow_types_not_found"]
PROJECT_KINDS = ["instructions", "skills", "agents", "commands", "settings", "mcp"]
# Keep in step with the `find … -prune` list in 01-preflight-inventory.md §0.2 (the plugin's
# validation/tools/consistency_check.py compares the two; it is not shipped with the skill).
PRUNE_DIRS = {"node_modules", ".git", ".venv", "venv", "vendor", "target", "dist", "build", "__pycache__"}
INSTRUCTION_NAMES = ("CLAUDE.md", "CLAUDE.local.md")
# Instruction files other tools read, looked for at ~ and at each repo root (01 §0.2, "other tools" row).
OTHER_TOOL_FILES = ("AGENTS.md", "GEMINI.md", ".cursorrules", ".windsurfrules",
                    os.path.join(".github", "copilot-instructions.md"), os.path.join(".cursor", "rules"))
AGENTS_MD_BEHAVIOURS = {"fallback", "always", "not-loaded", "unknown"}  # transcript_facts.py, 01 §0.2
MODES = {"triage-only", "partial", "full"}
DEFERRED = "deferred"  # 0.8 repo fields and downloads may wait until the mode is known (01 §0.2, §0.8)
CONTRADICTION_KINDS = {"rule-vs-rule", "spec-vs-default", "handoff-vs-rule"}
FIDELITY_KINDS = {"spec-vs-default", "handoff-vs-rule"}


# --------------------------------------------------------------------------- context

class Ctx:
    def __init__(self, run: str, draft: str | None = None):
        self.run = os.path.abspath(run)
        self.config_path = os.path.abspath(draft) if draft else self.p("audit-config.yaml")
        self.config = self._yaml(self.config_path)
        self.prereg = self._yaml("preregistration.yaml")
        self.state = self.json("state.json") or {}
        lab = (self.config.get("paths") or {}).get("lab")
        self.lab = os.path.abspath(lab) if lab else os.path.dirname(os.path.dirname(self.run))

    def p(self, *parts: str) -> str:
        return os.path.join(self.run, *parts)

    def _yaml(self, name: str) -> dict:
        try:
            return analyze.load_yaml(self.p(name))
        except OSError:
            return {}
        except ValueError as e:
            raise SystemExit(f"gatecheck: {name} does not parse: {e}")

    def json(self, *parts: str):
        try:
            with open(self.p(*parts), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def jsonl(self, *parts: str) -> list | None:
        try:
            with open(self.p(*parts), encoding="utf-8") as fh:
                return [json.loads(line) for line in fh if line.strip()]
        except (OSError, ValueError):
            return None

    def text(self, *parts: str) -> str | None:
        try:
            with open(self.p(*parts), encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            return None

    def tools(self) -> dict:
        out: dict = {}
        for line in (self.text("preflight", "tools.txt") or "").splitlines():
            key, sep, val = line.partition(":")
            if sep and key.strip():
                out[key.strip()] = val.strip()
        return out

    def env(self) -> dict:
        return self.state.get("env") or {}

    def gate_approval(self, gate: str):
        return ((self.state.get("gates") or {}).get(gate) or {}).get("approval")

    def approval_words(self, topic: str) -> bool:
        return any(isinstance(a, dict) and a.get("topic") == topic and nonempty(a.get("words"))
                   for a in self.state.get("approvals") or [])

    def has_words(self, gate: str, topic: str) -> bool:
        """The person's words for a G<n> decision: an approvals entry with this topic, or the gate's approval."""
        return self.approval_words(topic) or nonempty(self.gate_approval(gate))


def nonempty(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def row(check: str, ok: bool, value, threshold: str, evidence: list[str]) -> dict:
    return {"check": check, "value": value, "threshold": threshold, "pass": bool(ok), "evidence": evidence}


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def last_line(text: str | None) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def nearest_existing(path: str) -> str:
    path = os.path.abspath(path)
    while not os.path.isdir(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    return path


def in_git_repo(path: str) -> str | None:
    """git's toplevel for the nearest existing directory at or above path, else None.
    A path that does not exist yet must not pass just because git cannot cd into it."""
    path = nearest_existing(path)
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    try:
        r = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"], capture_output=True,
                           text=True, env=env, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


# --------------------------------------------------------------------------- project scan

def agents_md_behaviour(ctx: Ctx) -> str | None:
    """What transcript_facts.py detected about AGENTS.md on this machine (01 §0.2); None when it has not run."""
    data = ctx.json("preflight", "loaded-instructions.json")
    b = (data.get("agents_md") or {}).get("behaviour") if isinstance(data, dict) else None
    return b if b in AGENTS_MD_BEHAVIOURS else None


def agents_md_files(repo: str, home: str, skip: tuple[str, ...], behaviour: str | None) -> set[str]:
    """AGENTS.md files Claude Code loads for a session in this repo: its own and its parents'.
    `unknown` counts as loaded: listing and backing up a file too many costs nothing."""
    if behaviour not in ("fallback", "always", "unknown"):
        return set()
    return {real(f) for f in instruction_files.fallback_agents_files(repo, home, skip, always=behaviour == "always")}


def scan_project(repo: str) -> dict[str, set[str]]:
    """The project files P0.2 must list for one repo (01-preflight-inventory.md §0.2), AGENTS.md aside."""
    found: dict[str, set[str]] = {k: set() for k in PROJECT_KINDS}
    c = os.path.join(repo, ".claude")
    found["skills"] |= set(glob.glob(os.path.join(c, "skills", "*", "SKILL.md")))
    found["agents"] |= set(glob.glob(os.path.join(c, "agents", "*.md")))
    found["commands"] |= set(glob.glob(os.path.join(c, "commands", "**", "*.md"), recursive=True))
    found["instructions"] |= set(glob.glob(os.path.join(c, "rules", "**", "*.md"), recursive=True))
    for name in ("settings.json", "settings.local.json"):
        if os.path.isfile(os.path.join(c, name)):
            found["settings"].add(os.path.join(c, name))
    if os.path.isfile(os.path.join(repo, ".mcp.json")):
        found["mcp"].add(os.path.join(repo, ".mcp.json"))
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in PRUNE_DIRS]
        for f in files:
            if f in ("CLAUDE.md", "CLAUDE.local.md"):
                found["instructions"].add(os.path.join(root, f))
    return found


def parent_instruction_files(repo: str, home: str, skip: tuple[str, ...] = ()) -> set[str]:
    """CLAUDE.md / CLAUDE.local.md in the repo's parent directories: up to and including home
    when the repo is under home, else up to (not including) the filesystem root. Files under a
    directory in `skip` (LAB) and files listed in `skip` (the user's own CFG/CLAUDE.md) are left out."""
    out: set[str] = set()
    skip_r = tuple(os.path.realpath(x) for x in skip if x)
    repo, home = os.path.realpath(repo), os.path.realpath(home)
    under_home = repo.startswith(home + os.sep)
    d = os.path.dirname(repo)
    while True:
        if not under_home and os.path.dirname(d) == d:
            break
        for name in INSTRUCTION_NAMES:
            f = os.path.join(d, name)
            if os.path.isfile(f) and not any(real(f) == x or real(f).startswith(x + os.sep) for x in skip_r):
                out.add(f)
        if (under_home and d == home) or os.path.dirname(d) == d:
            break
        d = os.path.dirname(d)
    return out


def real(path: str) -> str:
    return os.path.realpath(path)


def listed_paths(entry: dict, kind: str) -> set[str]:
    out = set()
    for x in entry.get(kind) or []:
        path = x.get("path") if isinstance(x, dict) else x
        if isinstance(path, str):
            out.add(os.path.abspath(path))
    return out


def project_files(ctx: Ctx) -> dict:
    """Per-repo entries only; the top-level `parents` list is read by parent_entries()."""
    pf = ctx.json("preflight", "project-files.json")
    return {k: v for k, v in pf.items() if k != "parents"} if isinstance(pf, dict) else {}


def parent_entries(ctx: Ctx) -> list[dict]:
    pf = ctx.json("preflight", "project-files.json")
    parents = pf.get("parents") if isinstance(pf, dict) else None
    return [p for p in parents or [] if isinstance(p, dict) and isinstance(p.get("path"), str)]


def instruction_file_paths(ctx: Ctx) -> set[str] | None:
    data = ctx.json("preflight", "instruction-files.json")
    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        return None
    return {real(f["path"]) for f in data["files"] if isinstance(f, dict) and isinstance(f.get("path"), str)}


def references(ctx: Ctx) -> set[str]:
    """Files only pointed to by path: listed in instruction-files.json, but not loaded at session start."""
    data = ctx.json("preflight", "instruction-files.json") or {}
    return {real(f["path"]) for f in data.get("files") or [] if isinstance(f, dict) and f.get("via") == "reference"
            and isinstance(f.get("path"), str)}


def home_dir(ctx: Ctx) -> str:
    return os.path.expanduser("~")


def fresh_roots(ctx: Ctx) -> list[str]:
    cfg_dir = (ctx.config.get("paths") or {}).get("config_dir")
    pf = ctx.p("preflight", "project-files.json")
    shared = (ctx.config.get("instructions") or {}).get("shared_files") or {}
    extra = [v["path"] for v in shared.values()
             if isinstance(v, dict) and v.get("loaded_by_claude") is True and nonempty(v.get("path"))]
    return instruction_files.roots_from(cfg_dir if nonempty(cfg_dir) else None,
                                        pf if os.path.isfile(pf) else None, extra)


def other_tool_files(ctx: Ctx) -> list[str]:
    """Other tools' instruction files that exist at ~ and at each repo root."""
    dirs = [home_dir(ctx)] + [r["path"] for r in (ctx.config.get("repos") or {}).values()
                              if isinstance(r, dict) and nonempty(r.get("path")) and os.path.isdir(r["path"])]
    found = []
    for d in dirs:
        for name in OTHER_TOOL_FILES:
            if os.path.exists(os.path.join(d, name)):
                found.append(real(os.path.join(d, name)))
    return sorted(set(found))


def read_json_file(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------- G0

def g0(ctx: Ctx) -> list[dict]:
    out = []
    cfg, env, tools = ctx.config, ctx.env(), ctx.tools()
    repos = cfg.get("repos") or {}

    # 1 run files, LAB outside git
    need = ["state.json", "preregistration.yaml", "log.md", os.path.join("harness", "gatecheck.py")]
    missing = [f for f in need if not os.path.exists(ctx.p(f))]
    top = in_git_repo(ctx.lab)
    out.append(row("RUN files exist; LAB outside every git repo", not missing and top is None
                   and tools.get("lab_git_toplevel") == "none",
                   {"missing": missing, "lab_git_toplevel": top}, "no missing file; git rev-parse fails",
                   need + ["preflight/tools.txt"]))

    # 2 window and sessions
    wd = env.get("transcript_window_days")
    sessions = ctx.jsonl("preflight", "sessions.jsonl")
    auto = ctx.json("preflight", "automated-sessions.json")
    ok = (isinstance(wd, int) and 1 <= wd <= 90 and env.get("cleanup_period_days") is not None
          and nonempty(env.get("window_start")) and sessions is not None
          and all("session_id" in s and s.get("automated") in (True, False, "pending") for s in sessions)
          and isinstance(auto, dict))
    pending = sum(1 for s in sessions or [] if s.get("automated") == "pending")
    out.append(row("Transcript window measured; automated sessions listed; no session pending", ok and pending == 0,
                   {"window_days": wd, "sessions": None if sessions is None else len(sessions), "pending": pending},
                   "1 <= window_days <= 90; files parse; pending == 0", ["state.json", "preflight/sessions.jsonl",
                                                                           "preflight/automated-sessions.json"]))

    # 3 secret scan (counts and locations only)
    scan = ctx.json("preflight", "secret-scan.json")
    srcs = (scan or {}).get("sources") if isinstance(scan, dict) else None
    found = sum((scan.get("findings") or {}).values()) if isinstance(scan, dict) else 0
    ok = (isinstance(srcs, dict) and all(isinstance(srcs.get(k), int) for k in ("transcripts", "history",
                                                                                "instruction-files"))
          and isinstance(scan.get("findings"), dict) and (found == 0 or ctx.approval_words("secrets")))
    after_02 = isinstance(scan, dict) and scan.get("instruction_files_read") is True
    out.append(row("Secret scan over transcripts, history and instruction files; findings shown to the person",
                   ok and after_02, {"possible_secrets": found, "acknowledged": ctx.approval_words("secrets"),
                                     "instruction_files_read": after_02},
                   "scan re-run after 0.2 with instruction-files.json; if any finding, the person's answer "
                   "stored (topic secrets)",
                   ["preflight/secret-scan.json", "state.json"]))

    # 4 setup shape
    shape = ctx.json("preflight", "setup-shape.json")
    miss = [k for k in SHAPE_KEYS if not isinstance(shape, dict) or shape.get(k) is None]
    out.append(row("Setup shape: every detection row has a result", not miss, {"missing": miss},
                   "no missing key (always_on_tokens may wait for P1)", ["preflight/setup-shape.json"]))

    # 5 project files complete
    pf = project_files(ctx)
    problems = [] if ctx.json("preflight", "project-files.json") is not None else ["project-files.json missing"]
    behaviour = agents_md_behaviour(ctx)
    if behaviour is None:
        problems.append("loaded-instructions.json missing: run transcript_facts.py collect (01 §0.1 step 7)")
    loaded_agents: set[str] = set()
    for rid, r in repos.items():
        entry = pf.get(rid)
        if not isinstance(entry, dict) or any(not isinstance(entry.get(k), list) for k in PROJECT_KINDS):
            problems.append(f"{rid}: no entry")
            continue
        path = (r or {}).get("path")
        if not isinstance(path, str) or not os.path.isdir(path):
            continue  # reported by check 6
        scanned = scan_project(path)
        for kind in PROJECT_KINDS:
            gap = {os.path.abspath(x) for x in scanned[kind]} - listed_paths(entry, kind)
            problems += [f"{rid}: {kind} not listed: {g}" for g in sorted(gap)]
        listed_parents = {real(p["path"]) for p in parent_entries(ctx) if rid in (p.get("repos") or [])}
        # A snapshot under LAB has the person's folder as its real place (N2): its parents are that folder's.
        where = r.get("snapshot_of") if nonempty(r.get("snapshot_of")) else path
        cfg_dir = (cfg.get("paths") or {}).get("config_dir") or ""
        skip = (ctx.lab, os.path.join(cfg_dir, "CLAUDE.md") if cfg_dir else "")
        agents = agents_md_files(where, home_dir(ctx), skip, behaviour)
        own_agents = {f for f in agents if f.startswith(real(where) + os.sep)}
        loaded_agents |= agents
        listed_own = {real(x) for x in listed_paths(entry, "instructions")}
        # In a snapshot the repo's own AGENTS.md is the copy, at the same relative path.
        problems += [f"{rid}: instructions not listed: {g} (Claude Code loads it: AGENTS.md is {behaviour})"
                     for g in sorted(real(os.path.join(path, os.path.relpath(f, real(where)))) for f in own_agents)
                     if g not in listed_own]
        parents = {real(x) for x in parent_instruction_files(where, home_dir(ctx), skip)} | (agents - own_agents)
        for g in sorted(parents - listed_parents):
            problems.append(f"{rid}: parent instruction file not listed under parents: {g}")
    reached = instruction_file_paths(ctx)
    if reached is None:
        problems.append("instruction-files.json missing")
    else:
        # Seeded independently of instruction-files.json (N13): the user config, project and parent
        # files, and shared files Claude Code loads; a walk run without --cfg is caught here.
        fresh = instruction_files.walk(fresh_roots(ctx), real(home_dir(ctx)))
        problems += [f"reached from instruction files but not listed: {f['path']}"
                     for f in fresh["files"] if real(f["path"]) not in reached]
    out.append(row("Every repo in scope scanned for project files; none missing", not problems,
                   {"problems": problems}, "== []", ["preflight/project-files.json",
                                                     "preflight/instruction-files.json"]))

    # 6 shared files
    shared = (cfg.get("instructions") or {}).get("shared_files") or {}
    bad = [k for k, v in shared.items() if not isinstance(v, dict) or not nonempty(v.get("path"))
           or v.get("relation") not in RELATIONS or not nonempty(v.get("read_by"))
           or not isinstance(v.get("loaded_by_claude"), bool)]
    listed = {real(v["path"]) for v in shared.values() if isinstance(v, dict) and nonempty(v.get("path"))}
    unasked = [f for f in other_tool_files(ctx)
               if not any(f == x or f.startswith(x + os.sep) or x.startswith(f + os.sep) for x in listed)]
    # Loaded by the detected AGENTS.md rule or reached by the instruction walk: `false` would drop it from the audit.
    loaded_now = (reached or set()) - references(ctx)
    loaded_now = loaded_now - loaded_agents if behaviour == "unknown" else loaded_now | loaded_agents
    wrong = [k for k, v in shared.items() if isinstance(v, dict) and nonempty(v.get("path"))
             and v.get("loaded_by_claude") is False and real(v["path"]) in loaded_now]
    out.append(row("Every instruction file another tool may read has the person's answer",
                   not bad and not unasked and not wrong,
                   {"files": len(shared), "incomplete": bad, "on_disk_not_in_config": unasked,
                    "loaded_but_marked_false": wrong}, "== []",
                   ["audit-config.yaml", "preflight/loaded-instructions.json"]))

    # 7 repos
    bad = []
    for rid, r in repos.items():
        r = r or {}
        path = r.get("path")
        if not nonempty(path) or not os.path.isdir(path):
            bad.append(f"{rid}: path does not exist: {path} (remove it from config.repos, or give the right path)")
            continue
        if not feasibility.is_git_work_tree(path):
            bad.append(f"{rid}: not a git work tree: {path} (exclude it, or use a snapshot under LAB, 01 §0.2)")
        bad += repo_setup_problems(rid, r, allow_deferred=True)
    triage_only = (ctx.state.get("mode") or {}).get("name") == "triage-only"
    if not repos and not triage_only:
        bad.append("no repo in scope: only triage-only is possible; record state.json.mode.name triage-only "
                   "(the person's words, topic mode) or add a git repo or a snapshot (01 §0.2)")
    out.append(row("Every repo exists, is a git work tree, and has stack, restore and checks (or the person's words)",
                   not bad, {"repos": len(repos), "triage_only": triage_only, "problems": bad},
                   ">= 1 repo, or none with triage-only preselected; no problem", ["audit-config.yaml", "state.json"]))

    # 8 scope
    scope = ctx.state.get("scope") or {}
    out.append(row("Scope approved by the person", ctx.has_words("G0", "scope")
                   and isinstance(scope.get("include"), list) and len(scope["include"]) > 0
                   and isinstance(scope.get("exclude"), list),
                   {"include": len(scope.get("include") or [])}, "approval stored; include non-empty",
                   ["state.json"]))

    # 9 config confirmed and snapshotted
    cfg_path = ctx.config_path
    h = sha256_file(cfg_path) if os.path.isfile(cfg_path) else None
    out.append(row("Audit config confirmed and snapshotted", cfg.get("confirmed") is True
                   and h is not None and h == ctx.state.get("config_hash"),
                   {"confirmed": cfg.get("confirmed"), "hash_matches": h == ctx.state.get("config_hash")},
                   "confirmed true; hash equal", ["audit-config.yaml", "state.json"]))

    # 10 model and effort
    out.append(row("Model, effort and effort source recorded",
                   ctx.json("preflight", "model-mix.json") is not None
                   and str(env.get("main_model") or "").startswith("claude-")
                   and nonempty(env.get("effort")) and env.get("effort_source") in EFFORT_SOURCES,
                   {"main_model": env.get("main_model"), "effort": env.get("effort"),
                    "effort_source": env.get("effort_source")}, "full ID; effort and source set",
                   ["preflight/model-mix.json", "state.json"]))

    # 11 backup
    out.append(backup_check(ctx, pf))

    # 12 SRC
    srcs = cfg.get("plugin_sources") or {}
    if srcs:
        miss = [f"src-{sid}-{suf}" for sid in srcs for suf in ("head.txt", "uncommitted.patch", "untracked.tar.gz")
                if not os.path.exists(ctx.p("backup", f"src-{sid}-{suf}"))]
    else:
        miss = [] if os.path.exists(ctx.p("backup", "src-none.txt")) else ["src-none.txt"]
    out.append(row("Each SRC HEAD, patch and untracked files recorded, or no SRC", not miss, {"missing": miss},
                   "== []", ["backup/"]))

    # 13 tools
    tool_ok = (tools.get("bare") == "yes" and all(nonempty(tools.get(k)) and tools.get(k) != "missing"
                                                  for k in ("jq", "git", "python3"))
               and tools.get("mined_reader") == "available")
    out.append(row("Tools present and setup-lab:mined-reader available", tool_ok,
                   {k: tools.get(k) for k in ("bare", "jq", "git", "python3", "mined_reader")},
                   "bare yes; mined_reader available", ["preflight/tools.txt"]))

    # 14 key and organization, or deferred
    out.append(key_check(ctx, "or deferred to G2", allow_deferred=True))

    # 15 disk
    runs = ctx.prereg.get("runs") or {}
    try:
        largest = float(tools.get("largest_checkout_gb", "nan"))
    except ValueError:
        largest = float("nan")
    free = shutil.disk_usage(os.environ.get("TMPDIR") or "/tmp").free // 2 ** 30
    need_gb = (runs.get("min_free_disk_gb") or 0) + (runs.get("max_concurrency") or 0) * largest
    out.append(row("Free disk >= floor + concurrency x largest checkout", largest == largest and free >= need_gb,
                   {"free_gb": free, "need_gb": need_gb}, ">= need_gb", ["preflight/tools.txt", "preregistration.yaml"]))

    # 16 ceiling (0 is valid: no headless runs, triage-only)
    ceiling = (cfg.get("budget") or {}).get("ceiling_usd")
    out.append(row("Ceiling recorded", isinstance(ceiling, (int, float)) and not isinstance(ceiling, bool)
                   and ceiling >= 0, ceiling, ">= 0 (0: triage-only, no headless runs)", ["audit-config.yaml"]))

    # 17 downloads
    dl = cfg.get("downloads") or {}
    ok_val = lambda v: isinstance(v, bool) or v == DEFERRED  # noqa: E731
    out.append(row("Downloads answered", ok_val(dl.get("dependencies")) and ok_val(dl.get("playwright_browsers"))
                   and ok_val(dl.get("plugin_details", False)),
                   {k: dl.get(k) for k in ("dependencies", "playwright_browsers", "plugin_details")},
                   "true, false or deferred (plugin_details may be absent: false)",
                   ["audit-config.yaml"]))

    # 18 retention
    short = isinstance(wd, int) and wd < 60
    answered = ctx.approval_words("retention")
    out.append(row("Window under 60 days: retention offered and answered", (not short) or answered,
                   {"window_days": wd, "answered": answered}, "answered if window < 60", ["state.json"]))

    # 19 flows
    flows = ctx.json("preflight", "flows.json")
    types = (ctx.prereg.get("fidelity") or {}).get("flow_types") or []
    problems = []
    if not isinstance(flows, list):
        problems.append("flows.json missing or not a list")
        flows = []
    for t in types:
        if not any(isinstance(f, dict) and f.get("type") == t and f.get("status") in ("found", "not found")
                   for f in flows):
            problems.append(f"flow type {t}: no row")
    names = {f.get("flow") for f in flows if isinstance(f, dict) and f.get("flow")}
    chosen = set((cfg.get("flows") or {}).get("fidelity") or [])
    for fid in sorted(chosen):
        if fid not in names:
            problems.append(f"in scope but not in flows.json: {fid}")
    for f in flows:
        if isinstance(f, dict) and f.get("flow") and (f.get("in_scope") is True) != (f["flow"] in chosen):
            problems.append(f"flows.json in_scope is {f.get('in_scope')!r} for {f['flow']}, but config.flows.fidelity "
                            f"{'lists' if f['flow'] in chosen else 'does not list'} it")
    if not ctx.has_words("G0", "flows"):
        problems.append("no approval of the flows (approvals topic 'flows' or G0 approval)")
    out.append(row("Every flow type has a row (found or not); flows in scope approved", not problems,
                   {"problems": problems}, "== []", ["preflight/flows.json", "audit-config.yaml", "state.json"]))
    return out


def repo_setup_problems(rid: str, r: dict, allow_deferred: bool) -> list[str]:
    """0.8 fields: stack, restore and checks, or the person's words; `deferred` until the mode needs them."""
    if allow_deferred and r.get("setup") == DEFERRED:
        return []
    bad = []
    checks_ok = (isinstance(r.get("checks"), dict) and r["checks"]) or nonempty(r.get("no_checks"))
    restore = r.get("restore")
    restore_ok = nonempty(restore) and (restore != "none" or nonempty(r.get("no_restore")))
    if not (nonempty(r.get("stack")) and restore_ok and checks_ok):
        bad.append(f"{rid}: stack, restore (or none with no_restore) or checks (or no_checks) missing")
    # The lockfile hash is the one placeholder a command may hold; run.py fills it (01 §0.8).
    for field in ("restore", "build_cache"):
        val = r.get(field)
        if isinstance(val, str) and any(m != "<hash>" for m in re.findall(r"<[^<>]*>", val)):
            bad.append(f"{rid}: {field} holds a placeholder other than <hash>: write the exact command")
    return bad


def key_check(ctx: Ctx, label: str, allow_deferred: bool) -> dict:
    key = ctx.config.get("api_key") or {}
    src = key.get("source")
    if allow_deferred and src == "deferred":
        return row(f"API key present and organization approved, {label}", True, "deferred",
                   "present and approved, or deferred", ["audit-config.yaml"])
    ok = (src in KEY_SOURCES and src != "deferred" and ctx.tools().get("api_key") == "present"
          and all(nonempty(key.get(k)) for k in ("ref", "org", "org_approved")))
    return row(f"API key present and organization approved, {label}", ok,
               {"source": src, "tools_api_key": ctx.tools().get("api_key")},
               "present; ref, org and the person's approval stored", ["preflight/tools.txt", "audit-config.yaml"])


def backup_check(ctx: Ctx, pf: dict) -> dict:
    problems = []
    if last_line(ctx.text("backup", "verify.txt")) != "mismatches: 0":
        problems.append("verify.txt does not end with 'mismatches: 0'")
    archive, manifest = ctx.p("backup", "config.tar.gz"), ctx.p("backup", "manifest.sha256")
    for f in (archive, manifest):
        if not os.path.isfile(f):
            problems.append(f"missing {os.path.basename(f)}")
        elif stat.S_IMODE(os.stat(f).st_mode) != 0o600:
            problems.append(f"{os.path.basename(f)} is not mode 600")
    listed_rel = set((ctx.text("backup", "files.txt") or "").split("\n")) - {""}
    listed = listed_rel | {real("/" + r).lstrip("/") for r in listed_rel}
    metadata = []
    claude_json = (ctx.config.get("paths") or {}).get("claude_json") or ""
    skip = {claude_json.lstrip("/"), real(claude_json).lstrip("/")} if claude_json else set()
    if os.path.isfile(archive) and os.path.isfile(manifest):
        expected = {}
        for line in ctx.text("backup", "manifest.sha256").splitlines():
            if line.strip():
                digest, _, rel = line.partition("  ")
                expected[rel] = digest
        try:
            with tarfile.open(archive, "r:gz") as tf:
                for m in tf.getmembers():
                    if not m.isfile() or m.name in skip:
                        continue
                    if os.path.basename(m.name).startswith("._"):
                        metadata.append(m.name)  # macOS AppleDouble metadata, not a backed-up file
                        continue
                    fh = tf.extractfile(m)
                    digest = hashlib.sha256(fh.read()).hexdigest() if fh else None
                    if expected.get(m.name) != digest:
                        problems.append(f"hash differs: {m.name}")
        except (tarfile.TarError, OSError) as e:
            problems.append(f"archive unreadable: {type(e).__name__}")
    must: list[tuple[str, str]] = []
    for rid, entry in pf.items():
        if not isinstance(entry, dict):
            continue
        must += [(rid, path) for kind in PROJECT_KINDS for path in sorted(listed_paths(entry, kind))]
    must += [("parents", p["path"]) for p in parent_entries(ctx)]
    must += [("instruction-files", p) for p in sorted(instruction_file_paths(ctx) or set())]
    for (where, path) in must:
        if path.lstrip("/") not in listed and real(path).lstrip("/") not in listed:
            problems.append(f"{where}: not backed up: {path}")
    return row("Backup verified; archive mode 600; every project file backed up", not problems,
               {"problems": problems, "macos_metadata_members_ignored": len(metadata)}, "== []",
               ["backup/verify.txt", "backup/files.txt", "backup/manifest.sha256"])


# --------------------------------------------------------------------------- G1

def count_hooks(settings: dict) -> int:
    n = 0
    for groups in (settings.get("hooks") or {}).values():
        for g in groups or []:
            n += len((g or {}).get("hooks") or [])
    return n


def count_perms(settings: dict) -> int:
    p = settings.get("permissions") or {}
    return sum(len(p.get(k) or []) for k in ("allow", "deny", "ask"))


def _plugin_component_dirs(install: str, kind: str) -> list[str]:
    """The default component directory plus any extra paths the plugin's plugin.json names."""
    dirs = [os.path.join(install, kind)]
    manifest = read_json_file(os.path.join(install, ".claude-plugin", "plugin.json")) or {}
    extra = manifest.get(kind)
    for x in ([extra] if isinstance(extra, str) else extra if isinstance(extra, list) else []):
        if isinstance(x, str):
            dirs.append(os.path.normpath(os.path.join(install, x)))
    return dirs


def count_files(kind: str, dirs: list[str]) -> int:
    found: set[str] = set()
    for d in dirs:
        if kind == "skills":
            found |= {real(x) for x in glob.glob(os.path.join(d, "*", "SKILL.md"))}
            if os.path.isfile(os.path.join(d, "SKILL.md")):
                found.add(real(os.path.join(d, "SKILL.md")))
        elif kind == "agents":
            found |= {real(x) for x in glob.glob(os.path.join(d, "*.md"))} if os.path.isdir(d) else (
                {real(d)} if d.endswith(".md") and os.path.isfile(d) else set())
        else:
            found |= {real(x) for x in glob.glob(os.path.join(d, "**", "*.md"), recursive=True)} if os.path.isdir(d) \
                else ({real(d)} if d.endswith(".md") and os.path.isfile(d) else set())
    return len(found)


def independent_counts(ctx: Ctx, items: list[dict]) -> list[str]:
    """G1 row 1, recomputed (N14): user skills, agents and commands, memory files, and each enabled
    plugin's installed skills, agents and commands, counted on disk and compared with items.jsonl."""
    cfg_dir = (ctx.config.get("paths") or {}).get("config_dir")
    if not nonempty(cfg_dir):
        return ["config.paths.config_dir missing"]
    ids = [str(i.get("id") or "") for i in items]

    def n_items(prefix: str) -> int:
        return sum(1 for x in ids if x.startswith(prefix))

    want: list[tuple[str, int, int]] = [
        ("user skills", count_files("skills", [os.path.join(cfg_dir, "skills")]), n_items("sk:user:")),
        ("user agents", count_files("agents", [os.path.join(cfg_dir, "agents")]), n_items("ag:user:")),
        ("user commands", count_files("commands", [os.path.join(cfg_dir, "commands")]), n_items("cmd:user:")),
        ("memory", len(glob.glob(os.path.join(cfg_dir, "projects", "*", "memory", "*.md"))),
         sum(1 for i in items if i.get("kind") == "memory")),
    ]
    settings = read_json_file(os.path.join(cfg_dir, "settings.json")) or {}
    enabled = [k for k, v in (settings.get("enabledPlugins") or {}).items() if v is True]
    installed = read_json_file(os.path.join(cfg_dir, "plugins", "installed_plugins.json")) or {}
    entries = installed.get("plugins", installed) if isinstance(installed, dict) else {}
    exclude = set((ctx.state.get("scope") or {}).get("exclude") or [])
    for key in sorted(enabled):
        name = key.split("@", 1)[0]
        rec = entries.get(key) if isinstance(entries, dict) else None
        rec = rec[0] if isinstance(rec, list) and rec else rec
        install = rec.get("installPath") if isinstance(rec, dict) else None
        has_items = any(x.split(":")[1:2] == [name] for x in ids if x.startswith(("sk:", "ag:", "cmd:")))
        if f"plugin:{name}" in exclude and not has_items:
            continue
        if not nonempty(install) or not os.path.isdir(install):
            want.append((f"{name}: installPath", 1, 0))
            continue
        for kind, prefix in (("skills", "sk"), ("agents", "ag"), ("commands", "cmd")):
            want.append((f"{name} {kind}", count_files(kind, _plugin_component_dirs(install, kind)),
                         n_items(f"{prefix}:{name}:")))
    return [f"{what}: {disk} on disk, {have} items" for what, disk, have in want if disk != have]


def g1(ctx: Ctx) -> list[dict]:
    out = []
    items = ctx.jsonl("inventory", "items.jsonl")

    gaps = independent_counts(ctx, items or [])
    has_reconcile = os.path.isfile(ctx.p("inventory", "reconcile.txt"))
    out.append(row("Item counts match an independent count", items is not None and not gaps and has_reconcile,
                   {"differences": gaps, "reconcile_txt": has_reconcile},
                   "recomputed on disk: every count equals items.jsonl; reconcile.txt written",
                   ["inventory/items.jsonl", "inventory/reconcile.txt"]))

    problems = []
    if ctx.json("preflight", "project-files.json") is None:
        problems.append("project-files.json missing")
    if items is None:
        problems.append("items.jsonl missing or unreadable")
        items_ = []
    else:
        items_ = items
    paths = {os.path.abspath(i["path"]) for i in items_ if isinstance(i.get("path"), str)}
    paths |= {real(p) for p in paths}
    for p in sorted((instruction_file_paths(ctx) or set()) | {real(x["path"]) for x in parent_entries(ctx)}):
        if p not in paths:
            problems.append(f"no doc item for instruction file: {p}")
    backed = set((ctx.text("backup", "files.txt") or "").split("\n")) - {""}
    backed |= {real("/" + r).lstrip("/") for r in backed}
    for i in items_:
        if i.get("kind") in ("doc", "memory") and i.get("source") != "managed" and isinstance(i.get("path"), str):
            if i["path"].lstrip("/") not in backed and real(i["path"]).lstrip("/") not in backed:
                problems.append(f"{i.get('kind')} item not in backup/files.txt: {i.get('id')}")
    for rid, entry in project_files(ctx).items():
        if not isinstance(entry, dict):
            continue
        for kind in ("instructions", "skills", "agents", "commands"):
            problems += [f"{rid}: no item for {p}" for p in sorted(listed_paths(entry, kind) - paths)]
        src = f"project:{rid}"
        want = {"hook": 0, "permission": 0, "mcp": 0}
        for path in listed_paths(entry, "settings"):
            s = read_json_file(path) or {}
            want["hook"] += count_hooks(s)
            want["permission"] += count_perms(s)
        for path in listed_paths(entry, "mcp"):
            want["mcp"] += len((read_json_file(path) or {}).get("mcpServers") or {})
        for kind, n in want.items():
            have = sum(1 for i in items_ if i.get("kind") == kind and i.get("source") == src)
            if have != n:
                problems.append(f"{rid}: {kind} items {have}, files define {n}")
    out.append(row("Every project file, instruction file, hook, permission and server has an item; docs and memory backed up",
                   not problems,
                   {"problems": problems}, "== []", ["preflight/project-files.json", "inventory/items.jsonl"]))

    req = ["id", "kind", "source", "path", "sha256", "always_on_tokens", "on_invoke_tokens"]
    bad = []
    for i in items_:
        if any(k not in i for k in req) or any(i.get(k) is None for k in req if k != "path"):
            bad.append(i.get("id"))
        elif i.get("path") is None and i.get("kind") not in ("permission", "mcp"):
            bad.append(i.get("id"))
    ids = [i.get("id") for i in items_]
    dupes = sorted({x for x in ids if ids.count(x) > 1 and x is not None})
    out.append(row("Every item has a unique ID, path, source, sha256 and costs", items is not None and not bad
                   and not dupes, {"items": len(items_), "incomplete": bad[:20], "duplicate_ids": dupes[:20]},
                   "== []", ["inventory/items.jsonl"]))

    shape = ctx.json("preflight", "setup-shape.json") or {}
    aot = shape.get("always_on_tokens")
    out.append(row("always_on_tokens filled in the setup shape",
                   isinstance(aot, (int, float)) and not isinstance(aot, bool), aot, "a number",
                   ["preflight/setup-shape.json"]))

    spot = ctx.text("inventory", "usage-spotcheck.md")
    lines = [ln.lower() for ln in (spot or "").splitlines()]
    neg = sum(1 for ln in lines if "not confirmed" in ln)
    pos = sum(1 for ln in lines if "confirmed" in ln and "not confirmed" not in ln)
    events = ctx.jsonl("inventory", "usage-events.jsonl")
    n_events = len(events) if events is not None else None
    need = min(3, n_events or 0)
    if n_events == 0:
        # Nothing to check is recorded as such; a "confirmed" line here would be made up.
        spot_ok = any("no usage to check" in ln for ln in lines) and pos == 0 and neg == 0
    else:
        spot_ok = n_events is not None and pos >= need and neg == 0
    out.append(row("Usage computed; min(3, invocations found) spot-checks confirmed, or no usage to check",
                   ctx.json("inventory", "usage.json") is not None and spot_ok,
                   {"invocations": n_events, "needed": need, "confirmed": pos, "not_confirmed": neg},
                   ">= min(3, invocations) and 0; with 0 invocations: 'no usage to check'",
                   ["inventory/usage.json", "inventory/usage-events.jsonl", "inventory/usage-spotcheck.md"]))

    drift = [f for f in glob.glob(ctx.p("inventory", "drift-*.txt")) if os.path.getsize(f) > 0]
    choice = (ctx.state.get("scope") or {}).get("plugin_source")
    if not ctx.config.get("plugin_sources"):
        # No SRC: P1.4 is skipped and the installed copy is what runs; no question to ask.
        ok = choice == "installed"
    else:
        ok = choice in ("SRC", "installed") and ((not drift) or nonempty(ctx.gate_approval("G1")))
    out.append(row("Drift recorded; the person's choice recorded if drift exists", ok,
                   {"drift_files": len(drift), "plugin_source": choice, "src": bool(ctx.config.get("plugin_sources"))},
                   "no SRC: installed; with SRC: SRC or installed, and the person's words if drift",
                   ["inventory/drift-*.txt", "state.json"]))

    out.append(row("Collisions listed", os.path.isfile(ctx.p("inventory", "collisions.md")),
                   None, "file exists", ["inventory/collisions.md"]))

    out.append(feasibility_check(ctx))
    return out


def feasibility_check(ctx: Ctx) -> dict:
    stored = ctx.json("inventory", "feasibility.json")
    problems = []
    try:
        fresh = feasibility.check(ctx.run)
    except (OSError, ValueError, KeyError) as e:
        fresh = None
        problems.append(f"feasibility.py could not recompute: {e}")
    if not isinstance(stored, dict):
        problems.append("inventory/feasibility.json missing")
    elif fresh is not None and (stored.get("verdict"), stored.get("facts")) != (fresh["verdict"], fresh["facts"]):
        problems.append(f"stored verdict {stored.get('verdict')} differs from a fresh recompute ({fresh['verdict']})")
    mode = ctx.state.get("mode") or {}
    name = mode.get("name")
    if name not in MODES:
        problems.append(f"state.json.mode.name is {name!r}, not one of {sorted(MODES)}")
    if not ctx.approval_words("mode"):
        problems.append("no approvals entry with topic 'mode' (the person's words)")
    if fresh is not None and fresh["verdict"] == "impossible" and name in ("partial", "full"):
        problems.append(f"verdict impossible: mode {name} cannot run; only triage-only")
    if name == "partial" and not (mode.get("items") or mode.get("flows")):
        problems.append("partial mode names no item and no flow")
    if name in ("partial", "full"):
        # What G0 let wait until the mode was known must be answered now (01 §0.2, §0.8).
        for rid, r in (ctx.config.get("repos") or {}).items():
            problems += repo_setup_problems(rid, r or {}, allow_deferred=False)
        dl = ctx.config.get("downloads") or {}
        problems += [f"downloads.{k} still deferred" for k in ("dependencies", "playwright_browsers",
                                                                 "plugin_details") if dl.get(k) == DEFERRED]
        ceiling = (ctx.config.get("budget") or {}).get("ceiling_usd")
        if not (isinstance(ceiling, (int, float)) and ceiling > 0):
            problems.append(f"mode {name} needs a ceiling above 0 (config.budget.ceiling_usd is {ceiling!r})")
    if fresh is not None and mode.get("verdict") != fresh["verdict"]:
        problems.append("state.json.mode.verdict does not equal the verdict")
    return row("Feasibility verdict computed and shown; the person's mode recorded", not problems,
               {"verdict": None if fresh is None else fresh["verdict"], "mode": name, "problems": problems},
               "verdict recomputes; mode valid for it; the person's words stored",
               ["inventory/feasibility.json", "inventory/feasibility.md", "state.json"])


# --------------------------------------------------------------------------- G2

def _ws(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _structure(line: str, nxt: str) -> bool:
    """A line P2.2 calls structure: heading, rule, table header or separator, @import, list lead-in."""
    s = line.strip()
    return (not s or s.startswith("#") or s.startswith("@") or set(s) <= set("-*_ ") or set(s) <= set("|-: ")
            or s.endswith(":") or (s.startswith("|") and set(nxt.strip()) <= set("|-: ") and nxt.strip() != ""))


def reassembly_problems(ctx: Ctx, units: list[dict], items: list[dict]) -> list[str]:
    """Recompute 2.2's blocking check: per document, units cover every non-structure line once, and the
    units on each line range concatenate to exactly that text (whitespace ignored)."""
    docs = {i["id"]: i for i in items if i.get("kind") == "doc" and isinstance(i.get("path"), str)}
    by_doc: dict[str, list[dict]] = {}
    for u in units:
        by_doc.setdefault(u.get("doc"), []).append(u)
    problems = []
    for did, item in sorted(docs.items()):
        must_split = item.get("loaded_by_claude", True) is not False and item.get("source") != "managed"
        us = by_doc.get(did, [])
        if not must_split:
            if us:
                problems.append(f"{did}: not loaded by Claude Code, so not split, but has units")
            continue
        try:
            with open(item["path"], encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            problems.append(f"{did}: file unreadable")
            continue
        ranges: dict[tuple[int, int], list[dict]] = {}
        for u in us:
            ln = u.get("lines")
            if not (isinstance(ln, list) and len(ln) == 2 and all(isinstance(x, int) for x in ln)
                    and 1 <= ln[0] <= ln[1] <= len(lines)):
                problems.append(f"{u.get('id')}: bad lines {ln}")
                continue
            ranges.setdefault((ln[0], ln[1]), []).append(u)
        covered: set[int] = set()
        for (a, b), group in sorted(ranges.items()):
            span = set(range(a, b + 1))
            if span & covered:
                problems.append(f"{did}: lines {a}-{b} overlap another unit's lines")
            covered |= span
            want = _ws("\n".join(x for x in lines[a - 1:b] if not _structure(x, "")))
            got = _ws("".join(str(u.get("text") or "") for u in group))
            if got != want and got != _ws("\n".join(lines[a - 1:b])):
                problems.append(f"{did}: lines {a}-{b} do not reassemble from units {[u.get('id') for u in group]}")
        for n, line in enumerate(lines, 1):
            nxt = lines[n] if n < len(lines) else ""
            if n not in covered and not _structure(line, nxt):
                problems.append(f"{did}: line {n} is in no unit")
    return problems[:40]


def _final_class(unit_id: str, a: dict, b: dict, adj: dict, units: dict) -> str | None:
    if unit_id in adj and nonempty(adj[unit_id].get("class")):
        return adj[unit_id]["class"]
    if nonempty((units.get(unit_id) or {}).get("class")):
        return units[unit_id]["class"]
    ca, cb = (a.get(unit_id) or {}).get("class"), (b.get(unit_id) or {}).get("class")
    return ca if ca == cb or not b else None


def g2(ctx: Ctx) -> list[dict]:
    out = []
    units = ctx.jsonl("triage", "units.jsonl")
    items = ctx.jsonl("inventory", "items.jsonl") or []
    units_ = units or []
    by_id = {u.get("id"): u for u in units_}

    # 1 reassembly, recomputed
    problems = ["units.jsonl missing"] if units is None else reassembly_problems(ctx, units_, items)
    out.append(row("Units reassemble to the source documents", not problems, {"problems": problems},
                   "recomputed: every non-structure line in exactly one unit, text equal",
                   ["triage/units.jsonl", "inventory/items.jsonl"]))

    # 2 classification
    a = {r.get("id"): r for r in ctx.jsonl("triage", "classification-a.jsonl") or []}
    b_rows = ctx.jsonl("triage", "classification-b.jsonl")
    b = {r.get("id"): r for r in b_rows or []}
    adj = {r.get("id"): r for r in ctx.jsonl("triage", "adjudication.jsonl") or []}
    ids = [u.get("id") for u in units_]
    problems = []
    if len(ids) < 10:
        problems += [f"not classified: {i}" for i in ids if i not in a]
        if not ctx.has_words("G2", "classification"):
            problems.append("fewer than 10 units: the person must confirm the one classifier's table "
                            "(approvals topic classification, or the G2 approval)")
    else:
        problems += [f"not classified by a: {i}" for i in ids if i not in a]
        problems += [f"not classified by b: {i}" for i in ids if i not in b]
        if not (ctx.text("triage", "kappa.txt") or "").strip():
            problems.append("kappa.txt missing or empty")
        problems += [f"disagreement not adjudicated: {i}" for i in ids
                     if i in a and i in b and a[i].get("class") != b[i].get("class")
                     and not nonempty((adj.get(i) or {}).get("class"))]
    problems += [f"uncertain without the person's decision: {i}" for i, r in adj.items()
                 if r.get("uncertain") and not nonempty(r.get("decision"))]
    out.append(row("Classification complete: one classifier confirmed by the person below 10 units, else two "
                   "with kappa recorded and every disagreement adjudicated; uncertain ones decided by the person",
                   not problems, {"units": len(ids), "problems": problems[:40]}, "== []",
                   ["triage/classification-a.jsonl", "triage/classification-b.jsonl", "triage/adjudication.jsonl",
                    "triage/kappa.txt"]))

    # 3 VISIBLE evidence paths exist
    roots = [ctx.lab]
    for r in (ctx.config.get("repos") or {}).values():
        if isinstance(r, dict):
            roots += [x for x in (r.get("path"), r.get("snapshot_of")) if nonempty(x)]
    bad = []
    for i in ids:
        if _final_class(i, a, b, adj, by_id) != "VISIBLE":
            continue
        ev = " ".join(str(x.get("evidence") or x.get("class_evidence") or "")
                      for x in (a.get(i) or {}, b.get(i) or {}, adj.get(i) or {}, by_id.get(i) or {}))
        tokens = re.findall(r"[~\w./-]*[\w-]+(?:/[\w.-]+)*\.?[\w-]*", ev.replace("`", " "))
        cands = [os.path.expanduser(t) for t in tokens if "/" in t or "." in t]
        if not any(os.path.exists(c) if os.path.isabs(c) else any(os.path.exists(os.path.join(rt, c)) for rt in roots)
                   for c in cands):
            bad.append(i)
    out.append(row("Every VISIBLE unit cites an existing file path", not bad, {"without_path": bad[:40]}, "== []",
                   ["triage/classification-*.jsonl", "triage/adjudication.jsonl"]))

    # 4 groups
    groups = ctx.json("triage", "groups.json")
    problems = []
    if not isinstance(groups, list):
        problems.append("groups.json missing or not a list")
        groups = []
    tok = {u.get("id"): int(u.get("tokens") or 0) for u in units_}
    for g in groups:
        uids = (g or {}).get("unit_ids") or []
        if len(uids) > 8 and sum(tok.get(x, 0) for x in uids) > 600:
            problems.append(f"{(g or {}).get('group_id')}: {len(uids)} units and over 600 tokens")
    if len(groups) > 31:
        problems.append(f"{len(groups)} prose groups: more than 31")
    if not os.path.isfile(ctx.p("triage", "summary.md")):
        problems.append("summary.md missing (merges are explained there)")
    out.append(row("Groups written; each within 8 units or 600 tokens; at most 31; merges explained", not problems,
                   {"groups": len(groups), "problems": problems}, "== []", ["triage/groups.json", "triage/summary.md"]))

    # 5 contradictions: every candidate reviewed, every fidelity-relevant one has a fidelity_candidate decision
    out.append(contradiction_check(ctx, units_))

    # 6 hygiene
    out.append(row("Hygiene approved, hashes matched before applying, applied, re-inventoried",
                   nonempty(ctx.gate_approval("G2")) and os.path.isfile(ctx.p("triage", "hygiene.md"))
                   and os.path.isfile(ctx.p("triage", "hygiene-applied.md")),
                   {"approval": nonempty(ctx.gate_approval("G2"))}, "approval stored; hygiene-applied.md written",
                   ["state.json", "triage/hygiene.md", "triage/hygiene-applied.md"]))

    # 7 baseline
    bl = ctx.p("baseline.json")
    h = sha256_file(bl) if os.path.isfile(bl) else None
    out.append(row("Baseline frozen", h is not None and h == ctx.state.get("baseline_hash"),
                   {"hash_matches": h is not None and h == ctx.state.get("baseline_hash")}, "hash equal",
                   ["baseline.json", "state.json"]))

    # 8 key before P3 (or, in triage-only with no key, the person's words that deny rules go untested)
    key = key_check(ctx, "before P3", allow_deferred=False)
    if not key["pass"] and (ctx.state.get("mode") or {}).get("name") == "triage-only" \
            and ctx.approval_words("deny-untested"):
        key = row(key["check"], True, "triage-only: deny rules untested, in the person's words",
                  key["threshold"], key["evidence"] + ["state.json"])
    out.append(key)
    return out


def contradiction_check(ctx: Ctx, units: list[dict]) -> dict:
    problems = []
    stored = ctx.jsonl("triage", "contradiction-candidates.jsonl")
    extra = ctx.jsonl("triage", "contradiction-extra.jsonl")
    flows = ctx.json("preflight", "flows.json")
    if stored is None:
        problems.append("contradiction-candidates.jsonl missing")
        stored = []
    if extra is None:
        problems.append("contradiction-extra.jsonl missing (memory, skill, agent and command paragraphs)")
    fresh = contradiction_pairs.candidates(units + (extra or []), flows if isinstance(flows, list) else [])
    key = lambda p: frozenset((p.get("a"), p.get("b")))  # noqa: E731
    if {key(p) for p in fresh} != {key(p) for p in stored}:
        problems.append(f"candidates differ from a fresh contradiction_pairs.py run ({len(stored)} stored, "
                        f"{len(fresh)} fresh): re-run it with --extra and --flows")
    review = {key(r): r for r in ctx.jsonl("triage", "contradiction-review.jsonl") or []}
    found = {key(r): r for r in ctx.jsonl("triage", "contradictions.jsonl") or []}
    for p in fresh:
        r = review.get(key(p))
        if r is None or not isinstance(r.get("conflict"), bool):
            problems.append(f"no review row with conflict true/false: {p['a']} / {p['b']}")
            continue
        if (p["fidelity_relevant"] or r["conflict"]) and not isinstance(r.get("fidelity_candidate"), bool):
            problems.append(f"no fidelity_candidate decision (true/false): {p['a']} / {p['b']}")
        if r["conflict"] and key(p) not in found:
            problems.append(f"conflict not written to contradictions.jsonl: {p['a']} / {p['b']}")
    for k, c in found.items():
        kind = c.get("kind")
        if kind not in CONTRADICTION_KINDS:
            problems.append(f"bad kind {kind!r}: {c.get('a')} / {c.get('b')}")
        if not isinstance(c.get("fidelity_candidate"), bool):
            problems.append(f"fidelity_candidate not true/false: {c.get('a')} / {c.get('b')}")
        if kind in FIDELITY_KINDS and not (c.get("fidelity_candidate") is True and c.get("flow_types")):
            problems.append(f"{kind} row not marked as a PF candidate with flow_types: {c.get('a')} / {c.get('b')}")
        if not nonempty(c.get("decision")):
            problems.append(f"no decision from the person: {c.get('a')} / {c.get('b')}")
    return row("Contradictions: candidates rebuilt by contradiction_pairs.py; every candidate reviewed; every "
               "fidelity-relevant one has a fidelity_candidate decision; spec-vs-default and handoff-vs-rule rows "
               "are PF candidates; each has the person's decision", not problems,
               {"candidates": len(fresh), "conflicts": len(found), "problems": problems[:40]}, "== []",
               ["triage/contradiction-candidates.jsonl", "triage/contradiction-review.jsonl",
                "triage/contradictions.jsonl"])


# --------------------------------------------------------------------------- main

GATES = {
    "G0": ("references/01-preflight-inventory.md#g0-checklist", g0),
    "G1": ("references/01-preflight-inventory.md#g1-checklist", g1),
    "G2": ("references/02-triage-enforcement.md#g2-checklist", g2),
}


def run_gate(run: str, gate: str, draft: str | None = None) -> dict:
    if gate not in GATES:
        raise SystemExit(f"gatecheck: {gate} has no checks yet; add them to GATES before running it")
    spec, fn = GATES[gate]
    if draft and gate != "G0":
        raise SystemExit("gatecheck: --draft is for G0 only; later gates need the confirmed config")
    if draft and not os.path.isfile(draft):
        raise SystemExit(f"gatecheck: no draft config at {draft}")
    ctx = Ctx(run, draft)
    checks = fn(ctx)
    result = {"gate": gate, "checked_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "spec": spec, "checks": checks, "pass": not draft and all(c["pass"] for c in checks), "verified_by": None}
    if draft:
        result["draft_config"] = ctx.config_path
    os.makedirs(ctx.p("gates"), exist_ok=True)
    with open(ctx.p("gates", f"{gate}.draft.json" if draft else f"{gate}.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1)
        fh.write("\n")
    return result


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    draft = argv[3] if len(argv) == 4 and argv[2] == "--draft" else None
    if len(argv) != 2 and draft is None:
        print(__doc__)
        return 2
    result = run_gate(argv[0], argv[1], draft)
    for c in result["checks"]:
        print(("PASS " if c["pass"] else "FAIL ") + c["check"])
    print(f"{result['gate']}: {'pass' if result['pass'] else 'dry run, not a pass' if draft else 'fail'}")
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
