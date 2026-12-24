#!/usr/bin/env python3
"""Consistency check for the setup-lab workflow text. Standard library only.

python3 -I consistency_check.py [PLUGIN_ROOT]   (default: ../.. from this file)

Checks:
  1. Every dotted prereg key referenced in a .md file (or in the prereg's own comments)
     exists in templates/preregistration.yaml, and every prereg leaf key is referenced
     in at least one .md file.
  2. Every "`key` (value)" in a .md file states the prereg's current value.
  3. Every gate G<n> / GF<n> and acceptance test T<n> referenced is defined; G0-G11, GF1
     and GF2 each have a checklist heading; templates/state.json has exactly those gates
     and phases; every phase P<n> or PF referenced is in SKILL.md's phase table.
  4. Every referenced workflow file exists, and every "<file>.md §Section" names a
     heading in that file.
  5. Sample sizes: the three tables in 06-statistics.md, the planned-n table, and the
     "= N pairs" notes in the prereg match the 06 formulas (recomputed here, not
     imported from analyze.py), and "a × b = c" arithmetic in the text holds.
  6. PF (11-subagent-fidelity.md): fidelity.tasks_per_flow covers the paired-mean n its
     note states, decision_level = 1 - 0.05/2, and the grader-validation thresholds are
     passable and behave as their notes say (Wilson bounds recomputed here).
  7. Audit config (templates/audit-config.yaml): every `config.<key>` referenced in a .md
     file exists in the template; every template key is referenced in a workflow file
     other than 10-schemas.md and has a row in 10-schemas.md's audit-config table (and
     every row there is a template key); config and prereg share no section; every
     `state.json.<key>` referenced exists in templates/state.json, and no fact that
     moved to the config is still kept in state.json; the G0 checklist confirms the
     config; the shareable summary has its markers, its scrubber, and a G10 check.
  8. Teammate dry-run fixes: code fences balance in every .md file; scripts/gatecheck.py
     implements exactly one check per row of the G0 and G1 checklists; project-level items
     have P1.1 IDs and are in the flow scan; every flow type gets a row in flows.json;
     the "leans helpful" flag is defined in 06, used in 08 and the report, has a schema
     field in 10, is computed in analyze.py and tested; no staleness check relies on the
     network; the README starts the plugin with --plugin-dir and installs nothing.
  9. Second teammate dry run: every tar that creates an archive in a .md file sets
     COPYFILE_DISABLE=1; the 01 nested-file `find` prunes exactly gatecheck.PRUNE_DIRS;
     the shipped detection scripts (sessions, instruction_files, plugin_costs) exist,
     are named in 01 and have tests; the audit-config template has no block lists; plugin
     details is gated behind config.downloads.plugin_details; hygiene has a broken-hook
     row; contradictions feed PF.
 10. Third teammate dry run and messy-setup re-test: the new scripts (secret_scan,
     feasibility, backup_verify, contradiction_pairs) ship, have tests and are named in
     a reference; the report template has the Run status rows and scrub_summary requires
     them; state.json has mode and stop; G1 ends with the feasibility row; no .md file
     tells the agent to run a recursive delete on a variable path; the prereg screen
     comment and 06 name the smaller designs; contradiction_pairs has the spec-fidelity
     group and crosses delegation with it; README states every feasibility threshold.
 11. Re-tests 3b and 2c: see check_retest_fixes.
 12. First live run: transcript_facts and backup_files ship, are tested and are named in 01;
     the AGENTS.md behaviours agree between 01 and the scripts; G0 has a draft dry run; the
     secret scan is resumable; no step waits for the load to fall.
Exit code 0 when every check passes.
"""
from __future__ import annotations

import glob
import json
import math
import os
import re
import sys
from statistics import NormalDist

Z = NormalDist().inv_cdf
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", ".."))
SKILL = os.path.join(ROOT, "skills", "setup-audit")
PREREG = os.path.join(SKILL, "templates", "preregistration.yaml")
AUDIT_CONFIG = os.path.join(SKILL, "templates", "audit-config.yaml")
FILE_EXT = {"md", "py", "json", "jsonl", "txt", "yaml", "yml", "sh", "diff", "patch", "lock", "gz", "tar"}

failures: list[str] = []
passes: list[str] = []


def check(ok: bool, msg: str) -> None:
    (passes if ok else failures).append(msg)


# --------------------------------------------------------------------------- inputs

def md_files() -> list[str]:
    out = [os.path.join(ROOT, "README.md"), os.path.join(SKILL, "SKILL.md")]
    out += sorted(glob.glob(os.path.join(SKILL, "references", "*.md")))
    out += sorted(glob.glob(os.path.join(SKILL, "templates", "*.md")))
    out += sorted(glob.glob(os.path.join(ROOT, "agents", "*.md")))
    return out


def rel(p: str) -> str:
    return os.path.relpath(p, ROOT)


def parse_prereg(path: str) -> tuple[dict, dict, list[tuple[str, str]]]:
    """Returns (leaves {dotted: raw value}, line comments {dotted: comment}, comment-only lines)."""
    leaves: dict[str, str] = {}
    comments: dict[str, str] = {}
    loose: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []
    last_key = None
    for raw in open(path, encoding="utf-8"):
        line = raw.rstrip("\n")
        body, _, com = line.partition("#")
        if not body.strip():
            if com.strip():
                if line[: len(line) - len(line.lstrip())] and last_key:
                    comments[last_key] = comments.get(last_key, "") + " " + com.strip()
                else:
                    loose.append(("(file)", com.strip()))
            continue
        indent = len(body) - len(body.lstrip(" "))
        key, sep, val = body.strip().partition(":")
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path_ = ".".join([k for _, k in stack] + [key.strip()])
        if val.strip() == "":
            stack.append((indent, key.strip()))
            last_key = None
        else:
            leaves[path_] = val.strip()
            last_key = path_
        if com.strip():
            comments[path_] = com.strip()
    return leaves, comments, loose


def num(v: str):
    try:
        return float(v)
    except ValueError:
        return None


# --------------------------------------------------------------------------- formulas (06)

def n_help(S: float, alpha: float = 0.05) -> int:
    return math.ceil(((Z(1 - alpha / 2) * 0.5 + Z(0.8) * math.sqrt(S * (1 - S))) / (S - 0.5)) ** 2)


def n_equivalence(d: float) -> int:
    return math.ceil((Z(0.95) + Z(0.9)) ** 2 * 0.25 / d ** 2)


def n_noninferiority(d: float) -> int:
    return math.ceil((Z(0.975) + Z(0.8)) ** 2 * 0.25 / d ** 2)


# --------------------------------------------------------------------------- 1, 2 prereg keys

# Section names the workflow has used; a reference to one of these that the prereg no
# longer has is reported instead of silently ignored.
KNOWN_SECTIONS = {"models", "prices", "runs", "fences", "task_bank", "noise", "judge", "controls",
                  "trigger_screen", "screen", "confirm", "regression", "watch", "fidelity",
                  "feasibility"}


def check_prereg_keys(leaves: dict, comments: dict, texts: dict) -> None:
    sections = {k.split(".")[0] for k in leaves}
    nested = {k.split(".")[0] for k in leaves if "." in k} | KNOWN_SECTIONS
    toplevel = {k for k in leaves if "." not in k}
    pat = re.compile(r"(?<![\w/.\-$])(" + "|".join(sorted(nested)) + r")\.([A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)*|\*)")
    referenced: set[str] = set()

    def scan(text: str, where: str) -> None:
        for m in pat.finditer(text):
            sec, rest = m.group(1), m.group(2)
            if rest.split(".")[-1] in FILE_EXT or rest.split(".")[0] in FILE_EXT:
                continue
            if rest == "*":
                ok = any(k.startswith(sec + ".") for k in leaves)
                check(ok, f"prereg ref `{sec}.*` in {where} matches a section")
                referenced.update(k for k in leaves if k.startswith(sec + "."))
                continue
            key = f"{sec}.{rest}"
            # a reference may name a leaf or a mapping that holds leaves
            ok = key in leaves or any(k.startswith(key + ".") for k in leaves)
            check(ok, f"prereg key `{key}` referenced in {where} exists")
            referenced.add(key)

    for path, text in texts.items():
        scan(text, rel(path))
    for key, com in comments.items():
        scan(com, f"prereg comment on {key}")

    alltext = "\n".join(texts.values())
    for key in sorted(leaves):
        if "." in key:
            ok = key in referenced
        else:
            ok = f"`{key}`" in alltext
        check(ok, f"prereg key `{key}` is referenced in at least one .md file")
    unknown = sections - nested - toplevel
    check(not unknown, f"no prereg section without keys ({sorted(unknown)})")
    check(not (sections - toplevel - KNOWN_SECTIONS),
          f"prereg sections are all in KNOWN_SECTIONS ({sorted(sections - toplevel - KNOWN_SECTIONS)})")

    # 2. "`key` (value" statements
    vpat = re.compile(r"`((?:" + "|".join(sorted(nested)) + r")\.[\w.]+)`\s*\((-?[\d.]+)(%?)")
    for path, text in texts.items():
        for m in vpat.finditer(text):
            key, stated, pct = m.group(1), m.group(2).rstrip("."), m.group(3)
            if key not in leaves:
                continue  # reported by the existence check
            actual = num(leaves[key])
            sv = num(stated)
            if sv is not None and pct:
                sv /= 100
            ok = actual is not None and sv is not None and abs(actual - sv) < 1e-9
            check(ok, f"{rel(path)}: `{key}` ({stated}) equals prereg value {leaves[key]}")


# --------------------------------------------------------------------------- 3 ids

def check_ids(texts: dict) -> None:
    refs_dir = os.path.join(SKILL, "references")
    ref_texts = {p: t for p, t in texts.items() if p.startswith(refs_dir)}
    gate_defs: set[str] = set()
    checklists: set[str] = set()
    for t in ref_texts.values():
        for m in re.finditer(r"^#{2,4} (GF?\d+)\b(.*)$", t, re.M):
            gate_defs.add(m.group(1))
            if "checklist" in m.group(2):
                checklists.add(m.group(1))
    gates = [f"G{g}" for g in range(12)] + ["GF1", "GF2"]
    for g in gates:
        check(g in checklists, f"{g} has a checklist heading in references/")
    for path, t in texts.items():
        for g in sorted(set(re.findall(r"\b(GF?\d+)\b", t))):
            check(g in gate_defs, f"{rel(path)}: gate {g} is defined")
    state = json.load(open(os.path.join(SKILL, "templates", "state.json"), encoding="utf-8"))
    check(set(state["gates"]) == set(gates), "templates/state.json gates are G0-G11, GF1, GF2")
    check(set(state["phases"]) == {f"P{p}" for p in range(12)} | {"PF"},
          "templates/state.json phases are P0-P11 and PF")

    harness = open(os.path.join(refs_dir, "04-harness.md"), encoding="utf-8").read()
    t_defs = {int(x) for x in re.findall(r"^\| \*\*T(\d+) ", harness, re.M)}
    check(t_defs == set(range(10)), f"04-harness.md defines T0-T9 (found {sorted(t_defs)})")
    for path, t in texts.items():
        for x in sorted({int(x) for x in re.findall(r"\bT(\d+)\b", t)}):
            check(x in t_defs, f"{rel(path)}: test T{x} is defined")

    skill = texts[os.path.join(SKILL, "SKILL.md")]
    p_defs = set(re.findall(r"^\| P(\d+|F) ", skill, re.M))
    want = {str(p) for p in range(12)} | {"F"}
    check(p_defs == want, f"SKILL.md phase table has P0-P11 and PF (found {sorted(p_defs)})")
    for path, t in texts.items():
        for x in sorted(set(re.findall(r"\bP(\d+|F)\b", t))):
            check(x in p_defs, f"{rel(path)}: phase P{x} is defined")


# --------------------------------------------------------------------------- 4 files

def headings(path: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"^#{1,6} (.+)$", open(path, encoding="utf-8").read(), re.M)]


def resolve(ref: str) -> str | None:
    if re.fullmatch(r"\d\d-[a-z0-9-]+\.md", ref):
        return os.path.join(SKILL, "references", ref)
    if ref in ("SKILL.md",):
        return os.path.join(SKILL, ref)
    if ref == "README.md":
        return os.path.join(ROOT, ref)
    if ref.startswith("agents/"):
        return os.path.join(ROOT, ref)
    if ref.startswith(("references/", "templates/", "scripts/")):
        return os.path.join(SKILL, ref)
    return None


def check_files(texts: dict) -> None:
    fpat = re.compile(r"(?<![\w/.-])((?:references|templates|scripts|agents)/[\w./-]*\w|\d\d-[a-z0-9-]+\.md|SKILL\.md|README\.md)")
    for path, t in texts.items():
        for ref in sorted(set(fpat.findall(t))):
            target = resolve(ref)
            if target is None:
                continue
            check(os.path.exists(target), f"{rel(path)}: referenced file {ref} exists")
    spat = re.compile(r"(\d\d-[a-z0-9-]+\.md|SKILL\.md)`?\s*§\s*([\w.]+)")
    for path, t in texts.items():
        for fname, sect in sorted(set(spat.findall(t))):
            target = resolve(fname)
            if not target or not os.path.exists(target):
                continue
            sect = sect.rstrip(".")
            hs = headings(target)
            ok = any(h.lower().startswith(sect.lower()) or h.lower().startswith(sect.lower() + " ")
                     for h in hs)
            check(ok, f"{rel(path)}: {fname} §{sect} names a heading in that file")


# --------------------------------------------------------------------------- 5 sample sizes

def table_after(text: str, header: str, occurrence: int = 0) -> list[tuple[float, int]]:
    idx = -1
    for _ in range(occurrence + 1):
        idx = text.index(header, idx + 1)
    rows = []
    for line in text[idx:].splitlines()[2:]:
        if not line.startswith("|"):
            break
        a, b = [c.strip() for c in line.strip("|").split("|")[:2]]
        rows.append((float(a), int(b)))
    return rows


def check_sizes(leaves: dict, comments: dict, texts: dict) -> None:
    v = {k: num(x) for k, x in leaves.items()}
    stats = texts[os.path.join(SKILL, "references", "06-statistics.md")]
    alpha = 1 - v["confirm.decision_level"]  # help/hurt is decided on this interval
    for S, n in table_after(stats, "| True *S* | Pairs needed |"):
        check(n == n_help(S, alpha), f"06 help table: S={S} -> {n} (formula {n_help(S, alpha)})")
    for d, n in table_after(stats, "| Margin δ | Pairs needed |", 0):
        check(n == n_equivalence(d), f"06 equivalence table: δ={d} -> {n} (formula {n_equivalence(d)})")
    for d, n in table_after(stats, "| Margin δ | Pairs needed |", 1):
        check(n == n_noninferiority(d), f"06 non-inferiority table: δ={d} -> {n} (formula {n_noninferiority(d)})")

    m = v["confirm.max_reps_per_task"]
    deff = 1 + (m - 1) * v["confirm.planning_icc"]
    cap = v["confirm.max_pairs_per_set"]

    def planned(base: int) -> tuple[int, int, bool]:
        raw = math.ceil(base * deff - 1e-9)
        n = min(raw, int(cap))
        return n, math.ceil(n / m), raw > cap

    expected = {
        "confirm.target_S": n_help(v["confirm.target_S"], alpha),
        "confirm.delta_trigger": n_equivalence(v["confirm.delta_trigger"]),
        "confirm.delta_bystander": n_equivalence(v["confirm.delta_bystander"]),
    }
    note = re.compile(r"(\d+) pairs x design effect ([\d.]+) = (\d+) pairs \((capped; )?(\d+) tasks\)")
    for key, base in expected.items():
        mm = note.search(comments.get(key, ""))
        check(mm is not None, f"prereg comment on {key} states its planned n")
        if not mm:
            continue
        n, tasks, capped = planned(base)
        ok = (int(mm.group(1)) == base and abs(float(mm.group(2)) - deff) < 1e-9
              and int(mm.group(3)) == n and int(mm.group(5)) == tasks and bool(mm.group(4)) == capped)
        check(ok, f"prereg {key}: '{mm.group(0)}' = formula {base} x {deff:g} -> {n} pairs, {tasks} tasks"
                  f"{', capped' if capped else ''}")
    mm = re.search(r"= ([\d.]+)", comments.get("confirm.planning_icc", ""))
    check(bool(mm) and abs(float(mm.group(1)) - deff) < 1e-9, f"prereg planning_icc note gives design effect {deff:g}")
    check(abs(v["confirm.decision_level"] - (1 - 0.05 / 3)) < 1e-4, "prereg decision_level = 1 - 0.05/3")
    mm = re.search(r"= (\d+) pairs", comments.get("confirm.confirm_bystander_tasks", ""))
    by = v["confirm.confirm_bystander_tasks"] * m
    check(bool(mm) and int(mm.group(1)) == by, f"prereg confirm_bystander_tasks note = {by:g} pairs")
    check(by <= cap, "bystander pairs within confirm.max_pairs_per_set")

    ni = n_noninferiority(v["regression.delta_ni"])
    mm = re.search(r"= (\d+) pairs", comments.get("regression.delta_ni", ""))
    check(bool(mm) and int(mm.group(1)) == ni, f"prereg delta_ni note = {ni} pairs")
    held = v["task_bank.heldout_tasks"] * v["regression.heldout_reps"]
    mm = re.search(r"(\d+) x regression\.heldout_reps = (\d+) pairs >= (\d+) needed",
                   comments.get("task_bank.heldout_tasks", ""))
    check(bool(mm) and int(mm.group(1)) == v["task_bank.heldout_tasks"] and int(mm.group(2)) == held
          and int(mm.group(3)) == ni, f"prereg heldout_tasks note: {held:g} pairs >= {ni}")
    check(held >= ni, f"held-out pairs {held:g} >= non-inferiority n {ni}")
    fb = v["regression.fallback_heldout_tasks"] * v["regression.heldout_reps"]
    fbn = n_noninferiority(v["regression.fallback_delta_ni"])
    check(fb >= fbn, f"fallback held-out pairs {fb:g} >= non-inferiority n {fbn} at δ {v['regression.fallback_delta_ni']}")
    mp = n_help(0.70)
    mm = re.search(r"S = ([\d.]+) = (\d+) pairs", comments.get("controls.moderate_pairs", ""))
    check(v["controls.moderate_pairs"] == mp and bool(mm) and int(mm.group(2)) == mp,
          f"controls.moderate_pairs = help formula at S 0.70, 95% interval = {mp}")
    for k in ("confirm.confirm_bystander_tasks", "noise.aa_tasks", "controls.tasks"):
        check(v["task_bank.bystander_min"] >= v[k], f"task_bank.bystander_min >= {k}")
    check(v["task_bank.handpicked_min"] <= v["task_bank.handpicked_max"], "handpicked_min <= handpicked_max")

    # planned-n table in 06
    ppat = re.compile(r"\(([\d.]+) → (\d+) pairs × ([\d.]+)(?: = (\d+) pairs|, capped at (\d+) pairs), (\d+) tasks\)")
    found = ppat.findall(stats)
    check(len(found) == 3, f"06 planned-n table has 3 sized rows (found {len(found)})")
    for x, base, d, n1, n2, tasks in found:
        x = float(x)
        exp_base = n_help(x, alpha) if x > 0.5 else n_equivalence(x)
        n, t, capped = planned(exp_base)
        stated = int(n1 or n2)
        ok = (int(base) == exp_base and abs(float(d) - deff) < 1e-9 and stated == n
              and int(tasks) == t and capped == bool(n2))
        check(ok, f"06 planned-n row ({x} → {base} pairs × {d} → {stated}, {tasks} tasks) matches formulas")

    # simple arithmetic in the text: "a × b = c", also "(a) × `key` (b) = c"
    apat = re.compile(r"(?<![\d.])(\d+(?:,\d{3})*)\)? ×\s*(?:`[^`]+`\s*\()?(\d+(?:,\d{3})*)\)?\s*=\s*"
                      r"(\d+(?:,\d{3})*)(?!\d)(?!\.\d)")
    n_arith = 0
    for path, t in texts.items():
        for a, b, c in apat.findall(t):
            n_arith += 1
            a_, b_, c_ = (int(x.replace(",", "")) for x in (a, b, c))
            check(a_ * b_ == c_, f"{rel(path)}: {a} × {b} = {c}")
    check(n_arith > 0, f"arithmetic statements found and checked ({n_arith})")


# --------------------------------------------------------------------------- 6 PF

def wilson(k: int, n: int, z: float = Z(0.95)) -> tuple[float, float]:
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def n_paired_mean(delta: float, sd: float, alpha: float) -> int:
    return math.ceil(((Z(1 - alpha / 2) + Z(0.8)) * sd / delta) ** 2)


def check_fidelity(leaves: dict, comments: dict, texts: dict) -> None:
    v = {k: num(x) for k, x in leaves.items()}
    lv = v["fidelity.decision_level"]
    check(abs(lv - (1 - 0.05 / 2)) < 1e-9, "prereg fidelity.decision_level = 1 - 0.05/2")
    n = n_paired_mean(v["fidelity.min_delta"], v["fidelity.planning_sd"], 1 - lv)
    mm = re.search(r"min_delta ([\d.]+), planning_sd ([\d.]+), alpha ([\d.]+) = (\d+) tasks",
                   comments.get("fidelity.tasks_per_flow", ""))
    ok = (bool(mm) and float(mm.group(1)) == v["fidelity.min_delta"]
          and float(mm.group(2)) == v["fidelity.planning_sd"]
          and abs(float(mm.group(3)) - (1 - lv)) < 1e-9 and int(mm.group(4)) == n)
    check(ok, f"prereg fidelity.tasks_per_flow note states the paired-mean n ({n} tasks)")
    check(v["fidelity.tasks_per_flow"] >= n, f"fidelity.tasks_per_flow >= {n}")
    plants, clean = int(v["fidelity.grader_plants_per_family"]), int(v["fidelity.grader_clean_controls"])
    md, mf = v["fidelity.grader_min_detection"], v["fidelity.grader_max_false_flag"]
    check(wilson(plants, plants)[0] >= md, "grader validation: perfect detection passes")
    check(wilson(0, clean)[1] <= mf, "grader validation: zero false flags passes")
    for key, side, limit, cmp in (("fidelity.grader_min_detection", 0, md, "ge"),
                                  ("fidelity.grader_max_false_flag", 1, mf, "le")):
        for k, n_, verb in re.findall(r"(\d+)/(\d+) (passes|fails)", comments.get(key, "")):
            b = wilson(int(k), int(n_))[side]
            passes = b >= limit if cmp == "ge" else b <= limit
            check(passes == (verb == "passes"), f"prereg {key} note: {k}/{n_} {verb} (bound {b:.3f})")
    ref = texts.get(os.path.join(SKILL, "references", "11-subagent-fidelity.md"), "")
    for k, n_, verb in re.findall(r"(\d+) of (\d+) detected (passes|fails)", ref):
        b = wilson(int(k), int(n_))[0]
        check((b >= md) == (verb == "passes"), f"11: {k} of {n_} detected {verb}")
    for k, n_, verb in re.findall(r"(\d+) false flags? in (\d+) (passes|fail)", ref):
        b = wilson(int(k), int(n_))[1]
        check((b <= mf) == (verb == "passes"), f"11: {k} false flag(s) in {n_} {verb}")
    runs = re.search(r"With (\d+) roles that is\s+(\d+) runs per flow", ref)
    if runs:
        exp = int(runs.group(1)) * int(v["fidelity.tasks_per_flow"]) * int(v["fidelity.reps"])
        check(int(runs.group(2)) == exp, f"11: runs per flow = {exp}")
    else:
        check(False, "11 states runs per flow")


# --------------------------------------------------------------------------- 7 audit config

# Facts that moved from state.json to the audit config; state.json must not keep them.
MOVED_FROM_STATE = ["scope.repos", "scope.agents_md_shared", "scope.fidelity_flows",
                    "env.keychain_service", "env.api_org_confirmed", "budget.ceiling_usd"]


def flatten(d: dict, prefix: str = "") -> set[str]:
    out: set[str] = set()
    for k, v in d.items():
        key = f"{prefix}{k}"
        out.add(key)
        if isinstance(v, dict):
            out |= flatten(v, key + ".")
    return out


def check_config(prereg_leaves: dict, texts: dict) -> None:
    leaves, _, _ = parse_prereg(AUDIT_CONFIG)
    check(bool(leaves), "templates/audit-config.yaml parses and has keys")
    schemas_path = os.path.join(SKILL, "references", "10-schemas.md")
    schemas = texts[schemas_path]

    # references exist
    pat = re.compile(r"(?<![\w/.\-$])config\.([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)")
    referenced_outside_schemas: set[str] = set()
    for path, text in texts.items():
        for m in pat.finditer(text):
            key = m.group(1)
            if key.split(".")[0] in FILE_EXT:
                continue  # config.json, config.tar.gz
            ok = key in leaves or any(k.startswith(key + ".") for k in leaves)
            check(ok, f"{rel(path)}: audit-config key `config.{key}` exists in the template")
            if path != schemas_path:
                referenced_outside_schemas.add(key)
    for key in sorted(leaves):
        check(key in referenced_outside_schemas,
              f"audit-config key `config.{key}` is used by at least one workflow file besides 10-schemas.md")

    # documented in 10-schemas, both directions
    try:
        sec = schemas[schemas.index("## `audit-config.yaml`"):]
        sec = sec[: sec.index("\n## ", 5)]
    except ValueError:
        sec = ""
    check(bool(sec), "10-schemas.md has an `audit-config.yaml` section")
    rows = set(re.findall(r"^\| `config\.([\w.]+)` \|", sec, re.M))
    for key in sorted(leaves):
        check(key in rows, f"audit-config key `config.{key}` has a row in 10-schemas.md")
    for key in sorted(rows - set(leaves)):
        check(False, f"10-schemas.md documents `config.{key}`, which the template does not have")

    # distinct from the preregistration
    csec = {k.split(".")[0] for k in leaves}
    psec = {k.split(".")[0] for k in prereg_leaves}
    shared = sorted((csec & psec) - {"version"})
    check(not shared, f"audit config and preregistration share no section ({shared})")

    # state.json references and moved facts
    state = json.load(open(os.path.join(SKILL, "templates", "state.json"), encoding="utf-8"))
    skeys = flatten(state)
    for moved in MOVED_FROM_STATE:
        check(moved not in skeys, f"templates/state.json no longer keeps `{moved}` (now in the audit config)")
    spat = re.compile(r"state\.json\.([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)")
    for path, text in texts.items():
        for m in spat.finditer(text):
            key = m.group(1)
            ok = key in skeys or any(k.startswith(key + ".") for k in skeys)
            check(ok, f"{rel(path)}: `state.json.{key}` exists in templates/state.json")
    check("config_hash" in state, "templates/state.json has config_hash")

    # G0 confirms the config
    pre = texts[os.path.join(SKILL, "references", "01-preflight-inventory.md")]
    g0 = pre[pre.index("### G0 checklist"):pre.index("## P1 Inventory")] if "### G0 checklist" in pre else ""
    check("`config.confirmed`" in g0 and "state.json.config_hash" in g0,
          "G0 checklist checks the confirmed audit config and its hash")

    # shareable summary
    report = texts[os.path.join(SKILL, "templates", "report.md")]
    check(report.count("<!-- shareable:start -->") == 1 and report.count("<!-- shareable:end -->") == 1
          and report.index("<!-- shareable:start -->") < report.index("<!-- shareable:end -->"),
          "templates/report.md has one shareable section with start and end markers")
    check(os.path.exists(os.path.join(SKILL, "scripts", "scrub_summary.py")), "scripts/scrub_summary.py exists")
    apply = texts[os.path.join(SKILL, "references", "08-apply-verify.md")]
    g10 = apply[apply.index("### G10 checklist"):apply.index("## P11")]
    check("shareable-check.json" in g10, "G10 checklist checks the scrubber output")


# --------------------------------------------------------------------------- 8 teammate dry run

def table_rows(text: str, heading: str) -> int:
    sec = text[text.index(heading):]
    nxt = re.search(r"\n#{2,3} ", sec[len(heading):])
    sec = sec[: len(heading) + nxt.start()] if nxt else sec
    rows = [ln for ln in sec.splitlines() if ln.startswith("| ") and not ln.startswith("| Check |")]
    return len(rows)


def check_teammate_fixes(texts: dict) -> None:
    for path, text in texts.items():
        fences = len(re.findall(r"^\s*```", text, re.M))
        check(fences % 2 == 0, f"{rel(path)}: code fences balance ({fences})")

    pre = texts[os.path.join(SKILL, "references", "01-preflight-inventory.md")]
    gc_path = os.path.join(SKILL, "scripts", "gatecheck.py")
    gc = open(gc_path, encoding="utf-8").read() if os.path.exists(gc_path) else ""
    check(bool(gc), "scripts/gatecheck.py exists")
    for gate, fn in (("G0", "g0"), ("G1", "g1")):
        m = re.search(rf"^def {fn}\(ctx: Ctx\).*?(?=^def |\Z)", gc, re.M | re.S)
        n_code = m.group(0).count("out.append(") if m else -1
        n_rows = table_rows(pre, f"### {gate} checklist")
        check(n_code == n_rows, f"gatecheck.py {gate}: {n_code} checks for {n_rows} checklist rows")
    check('"G0"' in gc and '"G1"' in gc and "GATES" in gc, "gatecheck.py registers G0 and G1 in GATES")
    check("load_yaml" in gc and "load_yaml" in open(os.path.join(SKILL, "scripts", "analyze.py"), encoding="utf-8").read(),
          "gatecheck.py reads YAML with analyze.load_yaml")

    for prefix in ("sk:proj-", "ag:proj-", "cmd:proj-", "hk:proj-", "perm:proj-", "mcp:proj-", "doc:proj-"):
        check(prefix in pre, f"01 P1.1 gives project items an ID ({prefix}<repo>…)")
    check("project-files.json" in pre and "Project skills, agents, commands" in pre,
          "01 detects project skills, agents and commands into project-files.json")
    fid = texts[os.path.join(SKILL, "references", "11-subagent-fidelity.md")]
    check("project" in fid[fid.index("1. **Static scan.**"):fid.index("2. **Usage.**")],
          "11 static flow scan covers project files")
    check("isSidechain: false" in fid, "11 counts main-thread dispatches")
    check('"status": "not found"' in fid or "`not found`" in fid or '"not found"' in fid,
          "11 writes a row for every flow type that was not found")
    schemas = texts[os.path.join(SKILL, "references", "10-schemas.md")]
    check('"status": "not found"' in schemas and "## `preflight/project-files.json`" in schemas,
          "10 documents not-found flow rows and project-files.json")

    stats = texts[os.path.join(SKILL, "references", "06-statistics.md")]
    apply_ = texts[os.path.join(SKILL, "references", "08-apply-verify.md")]
    report = texts[os.path.join(SKILL, "templates", "report.md")]
    check("**Leans helpful.**" in stats, "06 defines the leans-helpful flag")
    check("leans_helpful" in apply_ and "never part of an" in apply_, "08 never deletes a leans-helpful item in a batch")
    check('"leans_helpful"' in schemas, "10 verdicts.jsonl has a leans_helpful field")
    check("Leans helpful" in report and "leans helpful" in report, "report template shows leans-helpful items")
    analyze_src = open(os.path.join(SKILL, "scripts", "analyze.py"), encoding="utf-8").read()
    tests_src = open(os.path.join(SKILL, "scripts", "tests", "test_analyze.py"), encoding="utf-8").read()
    check("def leans_helpful(" in analyze_src and '"leans_helpful": leans_helpful(' in analyze_src,
          "analyze.py computes leans_helpful on every verdict")
    check("test_absorbed_leans_helpful" in tests_src and "test_leans_helpful_rule" in tests_src,
          "leans_helpful has unit tests")

    banned = ["check the current settings docs", "current documentation", "does the repo, path, service, or name still exist"]
    for path, text in texts.items():
        for phrase in banned:
            check(phrase not in text, f"{rel(path)}: no network-implying staleness phrase '{phrase}'")
    tri = texts[os.path.join(SKILL, "references", "02-triage-enforcement.md")]
    check("never resolve or contact" in tri, "02 stale FACT check is local-only")

    readme = texts[os.path.join(ROOT, "README.md")]
    check("claude --plugin-dir" in readme and "install `setup-lab` from there" not in readme,
          "README starts with --plugin-dir and installs nothing")
    check("claude --plugin-dir" in pre and "resume <run-id>" in pre, "01 P0.4 says exactly how to restart with the plugin")
    cfg_leaves, _, _ = parse_prereg(AUDIT_CONFIG)
    check(cfg_leaves.get("downloads.dependencies") == "null", "audit-config template asks about dependency downloads (null)")
    check("cli-default" in pre and "claude --help" in pre, "01 pins the CLI's documented default effort, read from claude --help")


# --------------------------------------------------------------------------- 9 second teammate dry run

def check_teammate2_fixes(texts: dict) -> None:
    for path, text in texts.items():
        for line in text.splitlines():
            if re.search(r"\btar\b(?:(?!\|).)*\s-c[a-z]*f\b", line):
                check("COPYFILE_DISABLE=1" in line,
                      f"{rel(path)}: archive-creating tar sets COPYFILE_DISABLE=1: {line.strip()[:70]}")
    pre = texts[os.path.join(SKILL, "references", "01-preflight-inventory.md")]
    gc = open(os.path.join(SKILL, "scripts", "gatecheck.py"), encoding="utf-8").read()
    m = re.search(r"PRUNE_DIRS = \{([^}]*)\}", gc)
    code_dirs = set(re.findall(r'"([^"]+)"', m.group(1))) if m else set()
    f = re.search(r"`find <repo> \\\((.*?)\\\) -prune", pre)
    doc_dirs = set(re.findall(r"-name (\S+)", f.group(1))) if f else set()
    check(bool(code_dirs) and code_dirs == doc_dirs,
          f"01 nested-file find prunes the same directories as gatecheck.PRUNE_DIRS ({sorted(doc_dirs ^ code_dirs)})")
    for script, test in (("sessions.py", "test_sessions.py"), ("instruction_files.py", "test_instruction_files.py"),
                         ("plugin_costs.py", "test_plugin_costs.py")):
        check(os.path.exists(os.path.join(SKILL, "scripts", script)), f"scripts/{script} ships")
        check(os.path.exists(os.path.join(SKILL, "scripts", "tests", test)), f"scripts/tests/{test} exists")
        check(script in pre, f"01 tells the agent to run {script}")
    tmpl = open(AUDIT_CONFIG, encoding="utf-8").read()
    check(not re.search(r"^\s*- ", tmpl, re.M), "audit-config template has no block lists")
    check("plugin_details" in pre and "plugin_costs.py" in pre, "01 gates claude plugin details and has an offline cost method")
    tri = texts[os.path.join(SKILL, "references", "02-triage-enforcement.md")]
    fid = texts[os.path.join(SKILL, "references", "11-subagent-fidelity.md")]
    check("| Broken hook |" in tri, "02 hygiene has a broken-hook row")
    check("spec-vs-default" in tri and "contradictions.jsonl" in fid, "02 contradictions feed PF planted conflicts")
    check("instruction-files.json" in pre and "instruction-files.json" in tri, "imports are backed up and covered at G2")


# --------------------------------------------------------------------------- 10 third dry run, re-test

def check_teammate3_fixes(texts: dict) -> None:
    refs = "\n".join(t for p, t in texts.items() if os.sep + "references" + os.sep in p)
    for script in ("secret_scan.py", "feasibility.py", "backup_verify.py", "contradiction_pairs.py"):
        stem = script[:-3]
        check(os.path.isfile(os.path.join(SKILL, "scripts", script)), f"scripts/{script} ships")
        tested = any(re.search(rf"^import {stem}\b", open(t, encoding="utf-8").read(), re.M)
                     for t in glob.glob(os.path.join(SKILL, "scripts", "tests", "test_*.py")))
        check(tested, f"a test in scripts/tests imports {stem}")
        check(script in refs, f"{script} is named in a reference")
    report = open(os.path.join(SKILL, "templates", "report.md"), encoding="utf-8").read()
    scrub = open(os.path.join(SKILL, "scripts", "scrub_summary.py"), encoding="utf-8").read()
    for row in ("Run mode", "Phase reached", "Stopped because"):
        check(f"| {row} |" in report, f"report template has the `{row}` row")
        check(f'"{row.lower()}"' in scrub, f"scrub_summary requires the `{row}` row")
    state = json.load(open(os.path.join(SKILL, "templates", "state.json"), encoding="utf-8"))
    check(set(state.get("mode") or {}) == {"name", "items", "flows", "verdict"}, "state.json has mode {name, items, flows, verdict}")
    check(set(state.get("stop") or {}) == {"phase_reached", "reason"}, "state.json has stop {phase_reached, reason}")
    pre = texts[os.path.join(SKILL, "references", "01-preflight-inventory.md")]
    m = re.search(r"### G1 checklist\n(.*?)(?:\n#|\Z)", pre, re.S)
    rows = [l for l in (m.group(1) if m else "").splitlines() if l.startswith("| ") and not l.startswith("| Check") and "---" not in l]
    check(bool(rows) and "Feasibility" in rows[-1], "G1 checklist ends with the feasibility row")
    for path, text in texts.items():
        if os.sep + "validation" + os.sep in path:
            continue
        for line in text.splitlines():
            check(not re.search(r"rm -r[f]?\s+\"?\$", line),
                  f"{rel(path)}: no recursive delete of a variable path: {line.strip()[:70]}")
    prereg = open(PREREG, encoding="utf-8").read()
    check("H4" in prereg and "H8" in prereg, "prereg screen comment names H4 and H8")
    stats = texts[os.path.join(SKILL, "references", "06-statistics.md")]
    check("`H4` if k ≤ 3" in stats, "06 design size starts at H4")
    cp = open(os.path.join(SKILL, "scripts", "contradiction_pairs.py"), encoding="utf-8").read()
    check('"spec-fidelity"' in cp and '("delegation", "spec-fidelity")' in cp,
          "contradiction_pairs has the spec-fidelity group and the delegation cross")
    readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    for key in ("min_factors", "min_typed_sessions", "min_window_days", "run_usd_low", "run_usd_high", "run_minutes"):
        check(f"`feasibility.{key}`" in readme, f"README states feasibility.{key}")


# --------------------------------------------------------------------------- 11 re-tests 3b and 2c

def check_retest_fixes(texts: dict) -> None:
    gc = open(os.path.join(SKILL, "scripts", "gatecheck.py"), encoding="utf-8").read()
    tri = texts[os.path.join(SKILL, "references", "02-triage-enforcement.md")]
    m = re.search(r"^def g2\(ctx: Ctx\).*?(?=^def |\Z)", gc, re.M | re.S)
    n_code = m.group(0).count("out.append(") if m else -1
    n_rows = table_rows(tri, "### G2 checklist")
    check(n_code == n_rows, f"gatecheck.py G2: {n_code} checks for {n_rows} checklist rows")
    check('"G2"' in gc, "gatecheck.py registers G2 in GATES")
    corpus_path = os.path.join(SKILL, "scripts", "tests", "contradiction_corpus.json")
    check(os.path.isfile(corpus_path), "contradiction regression corpus ships")
    corpus = json.load(open(corpus_path, encoding="utf-8")) if os.path.isfile(corpus_path) else {}
    pairs = " ".join(c.get("a", "") + " || " + c.get("b", "") for c in corpus.get("conflicting", []))
    for needle in ("Treat the design spec as a guideline", "NEVER use inline styles", "design tokens only"):
        check(needle in pairs, f"corpus holds the dry-run pair with '{needle}'")
    cp = open(os.path.join(SKILL, "scripts", "contradiction_pairs.py"), encoding="utf-8").read()
    for cross in ('("styling", "design-values")', '("delegation", "spec-fidelity")', '("handoff", "spec-fidelity")'):
        check(cross in cp, f"contradiction_pairs crosses {cross}")
    check("def normalise(" in cp and "def stem(" in cp, "contradiction_pairs normalises and stems before matching")
    check("contradiction-review.jsonl" in tri and "handoff-vs-rule" in tri and "commands" in tri,
          "02 requires a review row per candidate, the handoff kind and command text")
    app = texts[os.path.join(SKILL, "references", "08-apply-verify.md")]
    check('--state "$RUN/state.json"' in app, "08 scrubber command passes --state")
    pre = texts[os.path.join(SKILL, "references", "01-preflight-inventory.md")]
    check('backup_files.py" --out-dir "$RUN/backup"' in pre, "01 backup list comes from backup_files.py (de-duplicated, links followed)")
    check("snapshot_of" in pre and "Never walk from the snapshot" in pre, "01 walks parents from snapshot_of")
    check("(?<![\\w:-])NAME(?![\\w-])" in pre, "01 states the agent-name token boundary")


# --------------------------------------------------------------------------- 12 first live run

def check_live_run_fixes(texts: dict) -> None:
    pre = texts[os.path.join(SKILL, "references", "01-preflight-inventory.md")]
    fid = texts[os.path.join(SKILL, "references", "11-subagent-fidelity.md")]
    for script in ("transcript_facts.py", "backup_files.py"):
        check(os.path.isfile(os.path.join(SKILL, "scripts", script)), f"scripts/{script} ships")
        check(os.path.isfile(os.path.join(SKILL, "scripts", "tests", "test_" + script)), f"scripts/tests/test_{script} exists")
        check(script in pre, f"01 tells the agent to run {script}")
    facts = open(os.path.join(SKILL, "scripts", "transcript_facts.py"), encoding="utf-8").read()
    gc = open(os.path.join(SKILL, "scripts", "gatecheck.py"), encoding="utf-8").read()
    for b in ("fallback", "always", "not-loaded", "unknown"):
        check(f"| `{b}` |" in pre and f'"{b}"' in facts and f'"{b}"' in gc, f"AGENTS.md behaviour `{b}` is in 01, transcript_facts and gatecheck")
    m = re.search(r"^MAX_TURNS = (\d+)", facts, re.M)
    check(bool(m) and f"at most {m.group(1)} typed messages" in fid, "11 states transcript_facts.MAX_TURNS")
    check("--draft" in pre and "--draft" in gc, "01 dry-runs G0 on the draft config")
    check("--max-seconds" in pre, "01 runs the secret scan in resumable steps")
    for name in ("SKILL.md", os.path.join("references", "04-harness.md")):
        text = texts[os.path.join(SKILL, name)]
        check(not re.search(r"\(else wait\)|wait while the\s+1-minute load", text), f"{name}: a busy machine lowers concurrency, no waiting")


# --------------------------------------------------------------------------- main

def main() -> int:
    leaves, comments, _ = parse_prereg(PREREG)
    texts = {p: open(p, encoding="utf-8").read() for p in md_files()}
    check_prereg_keys(leaves, comments, texts)
    check_ids(texts)
    check_files(texts)
    check_sizes(leaves, comments, texts)
    check_fidelity(leaves, comments, texts)
    check_config(leaves, texts)
    check_teammate_fixes(texts)
    check_teammate2_fixes(texts)
    check_teammate3_fixes(texts)
    check_retest_fixes(texts)
    check_live_run_fixes(texts)
    skill_lines = texts[os.path.join(SKILL, "SKILL.md")].count("\n")
    check(skill_lines < 500, f"SKILL.md under 500 lines ({skill_lines})")
    print(f"consistency_check: root {ROOT}")
    print(f"{len(passes)} checks passed, {len(failures)} failed")
    for f in failures:
        print("FAIL " + f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
