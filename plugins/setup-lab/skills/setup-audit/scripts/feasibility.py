#!/usr/bin/env python3
"""Feasibility verdict at the end of P1 (references/01-preflight-inventory.md §1.6).
Standard library only.

  python3 -I feasibility.py check RUN       writes RUN/inventory/feasibility.json and .md
  python3 -I feasibility.py table PREREG [--ceiling USD]
                                            rough run counts for typical setup sizes (P0.5)

`check` reads RUN/inventory/items.jsonl, RUN/inventory/usage-events.jsonl,
RUN/preflight/sessions.jsonl, RUN/preflight/setup-shape.json, RUN/state.json,
RUN/audit-config.yaml and RUN/preregistration.yaml. It writes the measured facts, a
verdict (full-possible | full-over-ceiling | not-worthwhile | impossible), the
recommended mode, and for each mode (triage-only, partial, full) an estimated number of
headless runs and a cost range. The cost range is runs x the prereg's planning
assumption feasibility.run_usd_low / run_usd_high (judge calls included). It is not a
price: P6 measures the real cost per run before any large spend.

The recommended mode never costs more than the ceiling: its low estimate must fit
config.budget.ceiling_usd. When neither full nor the cheapest partial (fixed runs plus
one item or one flow) fits, it recommends triage-only and states what partial would
need. Prose groups are estimated with the P2.4 grouping rule (one topic per group,
at most 8 units or 600 tokens, whichever allows more units), from the documents
themselves: units are counted as bullets, table rows, ordered-step lists, paragraphs
and code blocks, and topics as H2 sections.

P8 and P9 count the same factors. Above MAX_FACTORS, skills and agents are grouped until
the design fits (07 §Factors), and a group is confirmed as one item first; confirming the
members of a kept group comes on top and is given separately (`p9_members_max`).

For partial, `plan` names concrete items: the best-evidenced ones that fit 80% of the ceiling
(where a run stops to ask) at the low estimate, with their run count. Each candidate (a
testable skill or agent, or one H2 section of an always-on document) scores the sum of three
shares, each relative to the highest candidate: always-on tokens, main-thread uses, and
contradictions with other candidates. Contradictions are the conflicts P2.5 confirmed
(RUN/triage/contradictions.jsonl) once that file exists; at P1.6 they are only possible ones,
from contradiction_pairs.py between document sections. Sections that copy another section are
listed once, with the others in `also_in`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze  # noqa: E402
import contradiction_pairs  # noqa: E402

VERDICTS = ("full-possible", "full-over-ceiling", "not-worthwhile", "impossible")
MODES = ("triage-only", "partial", "full")
RECOMMENDED = {"full-possible": "full", "full-over-ceiling": "partial",
               "not-worthwhile": "triage-only", "impossible": "triage-only"}  # before the ceiling check
ACCEPTANCE_FIXED_RUNS = 30   # T1-T4: isolation, toggles, side-effect guard, collector (04-harness.md)
PROSE_GROUP_TOKENS = 600     # 02-triage-enforcement.md §2.4: at most 8 units or 600 tokens,
PROSE_GROUP_UNITS = 8        # whichever allows more units, and one topic per group
MAX_FACTORS = 31             # 06-statistics.md: the largest screen design, H32
PLAN_MAX_ITEMS = 10          # a partial audit of more items than this is a full one in small steps
PLAN_ITEMS_OVER_CEILING = 3  # items shown as an example when nothing fits the ceiling
MAX_PROSE_GROUPS = 15        # 02 §2.4: aim for at most 15 prose groups


def _v(prereg: dict, dotted: str):
    cur = prereg
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise KeyError(f"preregistration.yaml has no {dotted}")
        cur = cur[part]
    return cur


def design_runs(k: int) -> int:
    """Rows of the smallest Sylvester design that holds k factors, with foldover (06 §Factorial)."""
    if k <= 0:
        return 0
    n = 4
    while n < k + 1:
        n *= 2
    return 2 * n


def pool_size(prereg: dict) -> int:
    return int(max(_v(prereg, "task_bank.bystander_min"), _v(prereg, "confirm.confirm_bystander_tasks"),
                   _v(prereg, "noise.aa_tasks"), _v(prereg, "controls.tasks")))


def run_parts(prereg: dict) -> dict:
    """Per-phase run counts that do not depend on the setup (06, 04 T0-T9, 11)."""
    ctl = int(_v(prereg, "controls.tasks") * _v(prereg, "controls.reps"))
    t6 = 2 * 2 * ctl + 2 * int(_v(prereg, "controls.moderate_pairs"))
    t7 = 2 * ctl
    p6 = (pool_size(prereg) + ACCEPTANCE_FIXED_RUNS
          + 2 * int(_v(prereg, "noise.aa_tasks") * _v(prereg, "noise.aa_pairs_per_task"))
          + t6 + t7 + 2 * int(_v(prereg, "judge.calibration_pairs")))
    per_item = 2 * int(_v(prereg, "confirm.max_pairs_per_set")
                       + _v(prereg, "confirm.confirm_bystander_tasks") * _v(prereg, "confirm.max_reps_per_task"))
    per_trigger_item = int((_v(prereg, "trigger_screen.pos_prompts") + _v(prereg, "trigger_screen.neg_prompts"))
                           * _v(prereg, "trigger_screen.reps"))
    per_flow = int(_v(prereg, "fidelity.tasks_per_flow") * _v(prereg, "fidelity.reps") * 3)
    p11 = 2 * int(_v(prereg, "task_bank.heldout_tasks") * _v(prereg, "regression.heldout_reps"))
    return {"p6": p6, "controls_rerun": t6 + t7, "p9_per_item": per_item, "p7_per_item": per_trigger_item,
            "pf_per_flow": per_flow, "p11": p11}


def estimate(prereg: dict, skills_agents: int, prose_groups: int, flows: int) -> dict:
    """Estimated headless runs per mode. Partial is given per named item and per named flow.
    With fewer than feasibility.min_factors factors, full skips P8 and confirms every factor
    in P9 (07-screens-confirmation.md §P8): a screen of so few factors only adds runs."""
    parts = run_parts(prereg)
    # One factor list for P8 and P9: prose groups first, skills and agents grouped into what is left.
    prose_factors = min(prose_groups, MAX_FACTORS)
    sa_factors = min(skills_agents, MAX_FACTORS - prose_factors)
    k = sa_factors + prose_factors
    if k < int(_v(prereg, "feasibility.min_factors")):
        p8, confirmed = 0, k
    else:
        p8 = design_runs(k) * pool_size(prereg) + 2 * int(_v(prereg, "fences.trigger_prompts_min")) * k
        confirmed = sa_factors + math.ceil(0.5 * prose_factors)
    full = {"P6": parts["p6"], "P7": skills_agents * parts["p7_per_item"], "P8": p8,
            "P9": confirmed * parts["p9_per_item"], "controls re-run": parts["controls_rerun"],
            "P11": parts["p11"], "PF": flows * parts["pf_per_flow"]}
    fixed = parts["p6"] + parts["controls_rerun"] + parts["p11"]
    members = skills_agents if skills_agents > sa_factors else 0
    return {"factors": k, "factors_before_grouping": skills_agents + prose_groups, "p9_items": confirmed,
            "full": {"runs": sum(full.values()), "by_phase": full, "p9_members_max": members * parts["p9_per_item"]},
            "partial": {"fixed_runs": fixed, "per_item": parts["p9_per_item"],
                        "per_skill_or_agent_extra": parts["p7_per_item"], "per_flow": parts["pf_per_flow"]},
            "triage-only": {"runs": 0, "note": "plus about 2 runs per deny rule tested in P3"}}


def cost_range(prereg: dict, runs: int) -> list[float]:
    return [round(runs * float(_v(prereg, "feasibility.run_usd_low")), 2),
            round(runs * float(_v(prereg, "feasibility.run_usd_high")), 2)]


def days(prereg: dict, runs: int) -> float:
    return round(runs * float(_v(prereg, "feasibility.run_minutes")) / float(_v(prereg, "runs.max_concurrency")) / 1440, 1)


# --------------------------------------------------------------------------- facts

def _jsonl(path: str) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            return [json.loads(x) for x in fh if x.strip()]
    except (OSError, ValueError):
        return []


def _json(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def is_git_work_tree(path: str) -> bool:
    if not isinstance(path, str) or not os.path.isdir(path):
        return False
    try:
        r = subprocess.run(["git", "-C", path, "rev-parse", "--is-inside-work-tree"], capture_output=True,
                           text=True, timeout=30, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and r.stdout.strip() == "true"


def _inside(path: str, root: str) -> bool:
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


def prose_shape(text: str) -> tuple[int, int]:
    """(units, topic sections) of one Markdown document, by the P2.2 splitting rule, without splitting.
    A run of numbered items is one unit (ordered steps); every other bullet, table body row,
    paragraph and code block is one; headings, table headers and rules are structure. Topics are
    H2 sections that hold a unit (the whole document is one topic when it has no H2)."""
    units = sections = 0
    in_fence = False
    prev = ""            # kind of the previous line: "", "para", "num", "table"
    section_has_unit = False
    saw_h2 = False
    for line in text.splitlines():
        s = line.strip()
        if in_fence:
            if s.startswith(("```", "~~~")):
                in_fence = False
            continue
        if s.startswith(("```", "~~~")):
            in_fence, kind = True, "fence"
        elif not s or s.startswith("#") or s.startswith("@") or set(s) <= set("-*_ ") or set(s) <= set("|-: "):
            if s.startswith("## ") or s.startswith("##\t"):
                saw_h2, section_has_unit = True, False
            prev = "" if not s.startswith("|") else prev
            continue
        elif s.startswith("|"):
            kind = "table"
            if prev != "table":   # header row: structure
                prev = "table"
                continue
        elif re.match(r"^\d+[.)]\s", s):
            kind = "num"
        elif re.match(r"^[-*+]\s", s):
            kind = "bullet"
        else:
            kind = "para"
        if line[:1] in (" ", "\t") and kind in ("bullet", "num", "para") and prev in ("bullet", "num", "para"):
            continue     # continuation or nested item: part of the unit above
        if (kind == "num" and prev == "num") or (kind == "para" and prev == "para"):
            continue
        units += 1
        if not section_has_unit:
            sections += 1
            section_has_unit = True
        prev = kind
    if not saw_h2:
        sections = 1 if units else 0
    return units, sections


def prose_groups(docs: list[tuple[str | None, int]]) -> dict:
    """Estimated P2.4 groups from (path, always-on tokens) of each prose document."""
    tokens = sum(t for _, t in docs)
    units = topics = 0
    unread = 0
    for path, t in docs:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                u, sec = prose_shape(fh.read())
        except (OSError, TypeError):
            unread += 1
            u, sec = math.ceil(t / 25), 1   # about 25 tokens per unit when the file cannot be read
        units += u
        topics += sec
    if tokens <= 0 or units <= 0:
        return {"tokens": tokens, "units": units, "topics": topics, "by_size": 0, "groups": 0, "unread": unread}
    per_group = max(PROSE_GROUP_UNITS, PROSE_GROUP_TOKENS * units // tokens)
    by_size = math.ceil(units / per_group)
    return {"tokens": tokens, "units": units, "topics": topics, "by_size": by_size,
            "groups": min(MAX_PROSE_GROUPS, max(by_size, topics)), "unread": unread}


def _sections(text: str) -> list[tuple[str, str]]:
    """(H2 title, text) per section that holds a unit; text before the first H2 has the title ''."""
    out: list[list] = [["", []]]
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith(("```", "~~~")):
            in_fence = not in_fence
        if not in_fence and re.match(r"##\s", line):
            out.append([line[2:].strip(), []])
        else:
            out[-1][1].append(line)
    joined = [(t, "\n".join(b)) for t, b in out]
    return [(t, b) for t, b in joined if prose_shape(b)[0] > 0]


def _lines(text: str) -> set[str]:
    return {" ".join(x.split()) for x in text.splitlines() if x.strip()}


def partial_candidates(items: list[dict], conflicts: list[dict] | None = None, units: list[dict] | None = None) -> list[dict]:
    """Items a partial audit could test, best evidence first. `items`: in-scope items.jsonl rows;
    `conflicts` and `units`: P2's contradictions.jsonl and units.jsonl, once they exist."""
    rows: list[dict] = []
    texts: list[str] = []       # section text of each row; empty for skills and agents
    for i in items:
        usage = i.get("usage") or {}
        uses = int(usage.get("main") or 0) + int(usage.get("commands") or 0)
        try:
            with open(i["path"], encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except (OSError, TypeError, KeyError):
            text = ""
        if i.get("kind") != "doc":     # a description states a trigger, not a rule: nothing to contradict
            parts = [(None, "", int(i.get("always_on_tokens") or 0))]
        else:
            parts = [(t, b, len(b) // 4) for t, b in _sections(text)]
        for title, body, tokens in parts:
            name = i["id"] if title is None else f"{i['id']} § {title or '(before the first section)'}"
            twin = next((n for n, r in enumerate(rows) if title is not None and r["kind"] == "doc"
                         and len(_lines(body) & _lines(texts[n])) * 2 > len(_lines(body) | _lines(texts[n]))), None)
            if twin is not None:
                rows[twin]["also_in"].append(name)
                continue
            rows.append({"item": name, "kind": i["kind"], "always_on_tokens": tokens,
                         "uses": None if i["kind"] == "doc" else uses, "contradictions": 0, "also_in": []})
            texts.append(body)
    if conflicts is None:
        for n, others in _possible_conflicts(texts).items():
            rows[n]["contradictions"] = len(others)
    else:
        section = {u.get("id"): f"{u.get('doc')} § {str(u.get('section_path') or '').split(' > ')[0]}" for u in units or []}
        for c in conflicts:
            sides = {section.get(c.get(k)) or str(c.get(k) or "")[2:].split("#")[0] for k in ("a", "b")}
            for r in rows:
                if sides & {r["item"], *r["also_in"]}:
                    r["contradictions"] += 1
    top = {k: max((r[k] or 0 for r in rows), default=0) for k in ("always_on_tokens", "uses", "contradictions")}
    for r in rows:
        r["score"] = round(sum((r[k] or 0) / m for k, m in top.items() if m), 3)
    return sorted(rows, key=lambda r: (-r["score"], r["item"]))


def _possible_conflicts(texts: list[str]) -> dict[int, set[int]]:
    """Per text, the other texts it may conflict with: two rules, one on each side of a
    contradiction_pairs.CROSS pair. Sharing one subject is too common to rank by."""
    by: dict[str, set[int]] = {}
    for n, text in enumerate(texts):
        for p in re.split(r"\n\s*\n|\n(?=\s*[-*+] )", text):
            if contradiction_pairs.is_rule(p):
                for s in contradiction_pairs.subjects(p):
                    by.setdefault(s, set()).add(n)
    out: dict[int, set[int]] = {}
    for left, right in contradiction_pairs.CROSS:
        for a in by.get(left, ()):
            for b in by.get(right, ()):
                if a != b:
                    out.setdefault(a, set()).add(b)
                    out.setdefault(b, set()).add(a)
    return out


def partial_plan(prereg: dict, candidates: list[dict], flows: list[str], ceiling: float | None) -> dict | None:
    """The top candidates that fit 80% of the ceiling (else all of it) at the low estimate, then
    in-scope flows with what is left. Nothing fits: an example, marked `fits_ceiling: false`."""
    parts = run_parts(prereg)
    fixed = parts["p6"] + parts["controls_rerun"] + parts["p11"]
    low = float(_v(prereg, "feasibility.run_usd_low"))

    def cost(c: dict) -> int:
        return parts["p9_per_item"] + (0 if c["kind"] == "doc" else parts["p7_per_item"])

    def pick(limit: float, most: int) -> tuple[list[dict], list[str], int]:
        runs, items, chosen = fixed, [], []
        for c in candidates:
            if len(items) < most and runs + cost(c) <= limit:
                items.append(c)
                runs += cost(c)
        for f in flows:
            if runs + parts["pf_per_flow"] <= limit:
                chosen.append(f)
                runs += parts["pf_per_flow"]
        return items, chosen, runs

    fits = False
    for share in (0.8, 1.0):
        items, chosen, runs = pick(math.inf if ceiling is None else share * ceiling / low, PLAN_MAX_ITEMS)
        fits = bool(items or chosen)
        if fits:
            break
    if not fits:
        items, chosen, runs = pick(math.inf, PLAN_ITEMS_OVER_CEILING)
    if not (items or chosen):
        return None
    return {"items": [{**c, "runs": cost(c)} for c in items], "flows": chosen, "runs_fixed": fixed, "runs": runs,
            "cost_usd": cost_range(prereg, runs), "days": days(prereg, runs), "fits_ceiling": fits}


def facts(run: str) -> dict:
    return measure(run)[0]


def measure(run: str) -> tuple[dict, list[dict], list]:
    """The measured facts, the partial-audit candidates and the flows in scope."""
    p = lambda *x: os.path.join(run, *x)  # noqa: E731
    config = analyze.load_yaml(p("audit-config.yaml"))
    state = _json(p("state.json")) or {}
    items = _jsonl(p("inventory", "items.jsonl"))
    include = set((state.get("scope") or {}).get("include") or [])
    by_id = any(":" in x for x in include)

    def in_scope(i: dict) -> bool:
        return i.get("source") != "managed" and (not by_id or i.get("id") in include)

    sa = [i for i in items if i.get("kind") in ("skill", "agent") and i.get("model_invocable", True) is not False
          and in_scope(i)]
    docs = [(i.get("path"), int(i.get("always_on_tokens") or 0)) for i in items
            if i.get("kind") == "doc" and i.get("loaded_by_claude", True) is not False and in_scope(i)
            and int(i.get("always_on_tokens") or 0) > 0]
    pg = prose_groups(docs)
    sessions = _jsonl(p("preflight", "sessions.jsonl"))
    typed = [s for s in sessions if s.get("automated") is False and s.get("first_typed_sha256")]
    repos = config.get("repos") or {}
    git = [r for r in repos.values() if isinstance(r, dict) and is_git_work_tree(r.get("path"))]
    git_paths = [r["path"] for r in git]
    # A snapshot's sessions ran in the person's own folder (snapshot_of), not in the snapshot.
    work_dirs = [r.get("snapshot_of") or r["path"] for r in git]
    # A session started in a workspace folder counts for the repo it worked in (sessions.py `repo`).
    real = [s for s in typed if any(isinstance(d, str) and _inside(d, g) for d in (s.get("cwd"), s.get("repo"))
                                    for g in work_dirs)]
    shape = _json(p("preflight", "setup-shape.json")) or {}
    flows = (config.get("flows") or {}).get("fidelity") or []
    testable = sa + [i for i in items if i.get("kind") == "doc" and i.get("loaded_by_claude", True) is not False
                     and in_scope(i) and int(i.get("always_on_tokens") or 0) > 0]
    f = {"skills_agents_testable": len(sa), "prose_always_on_tokens": pg["tokens"],
            "prose_units_estimated": pg["units"], "prose_topics": pg["topics"],
            "prose_groups_estimated": pg["groups"], "always_on_tokens": shape.get("always_on_tokens"),
            "window_days": (state.get("env") or {}).get("transcript_window_days"),
            "typed_sessions": len(typed), "repos_in_scope": len(repos), "git_repos": len(git_paths),
            "real_task_candidates": len(real),
            "usage_events": len(_jsonl(p("inventory", "usage-events.jsonl"))),
            "flows_in_scope": len(flows),
            "ceiling_usd": (config.get("budget") or {}).get("ceiling_usd")}
    has_p2 = os.path.isfile(p("triage", "contradictions.jsonl"))
    return f, partial_candidates(testable, _jsonl(p("triage", "contradictions.jsonl")) if has_p2 else None,
                                 _jsonl(p("triage", "units.jsonl"))), flows


def verdict(f: dict, prereg: dict, candidates: list[dict] | None = None, flows: list | None = None) -> dict:
    est = estimate(prereg, f["skills_agents_testable"], f["prose_groups_estimated"], f["flows_in_scope"])
    needed = int(_v(prereg, "task_bank.heldout_tasks")) + pool_size(prereg)
    non_synth_needed = math.ceil(needed * (1 - float(_v(prereg, "task_bank.max_synthetic_share"))) - 1e-9)
    potential = (f["real_task_candidates"] + int(_v(prereg, "task_bank.handpicked_max"))) if f["git_repos"] else 0
    full_cost = cost_range(prereg, est["full"]["runs"])
    reasons: list[str] = []
    if f["git_repos"] == 0:
        v = "impossible"
        reasons.append("no git repo in scope: no task can be replayed")
    elif potential < non_synth_needed:
        v = "impossible"
        reasons.append(f"at most {potential} real or hand-picked tasks, {non_synth_needed} needed")
    else:
        if est["factors"] < int(_v(prereg, "feasibility.min_factors")):
            reasons.append(f"{est['factors']} testable factors, fewer than {_v(prereg, 'feasibility.min_factors')}")
        if f["typed_sessions"] < int(_v(prereg, "feasibility.min_typed_sessions")):
            reasons.append(f"{f['typed_sessions']} typed sessions, fewer than {_v(prereg, 'feasibility.min_typed_sessions')}")
        wd = f["window_days"] if isinstance(f["window_days"], int) else 0
        if wd < int(_v(prereg, "feasibility.min_window_days")):
            reasons.append(f"{wd} days of transcripts, fewer than {_v(prereg, 'feasibility.min_window_days')}")
        ceiling = f["ceiling_usd"]
        if reasons:
            v = "not-worthwhile"
        elif isinstance(ceiling, (int, float)) and full_cost[0] > ceiling:
            v = "full-over-ceiling"
            reasons.append(f"full audit costs at least {full_cost[0]} USD by the planning assumption; ceiling {ceiling}")
        else:
            v = "full-possible"
    part = est["partial"]
    smallest = [part["per_item"]] if est["factors"] > 0 else []
    if f["flows_in_scope"]:
        smallest.append(part["per_flow"])
    partial_min = part["fixed_runs"] + min(smallest) if smallest else None
    smallest_is = None if not smallest else ("one flow" if min(smallest) != part["per_item"] else "one item")
    partial_cost = cost_range(prereg, partial_min) if partial_min is not None else None
    modes = {
        "triage-only": {"runs": 0, "cost_usd": [0.0, 0.0], "note": est["triage-only"]["note"]},
        "partial": {"runs_fixed": part["fixed_runs"], "runs_per_item": part["per_item"],
                    "runs_per_skill_or_agent_extra": part["per_skill_or_agent_extra"],
                    "runs_per_flow": part["per_flow"],
                    "cost_usd_one_item": cost_range(prereg, part["fixed_runs"] + part["per_item"]),
                    "runs_smallest": partial_min, "cost_usd_smallest": partial_cost, "smallest_is": smallest_is,
                    "possible": v != "impossible" and partial_min is not None},
        "full": {"runs": est["full"]["runs"], "by_phase": est["full"]["by_phase"], "cost_usd": full_cost,
                 "p9_items": est["p9_items"], "p9_members_max": est["full"]["p9_members_max"],
                 "days": days(prereg, est["full"]["runs"]), "possible": v != "impossible"},
    }
    ceiling = f["ceiling_usd"] if isinstance(f["ceiling_usd"], (int, float)) else None
    modes["partial"]["plan"] = (partial_plan(prereg, candidates or [], flows or [], ceiling)
                                if v != "impossible" else None)
    rec = RECOMMENDED[v]

    def fits(cost) -> bool:
        return cost is not None and (ceiling is None or cost[0] <= ceiling)

    if rec == "full" and not fits(full_cost):
        rec = "partial"
    if rec == "partial" and not (modes["partial"]["possible"] and fits(partial_cost)):
        rec = "triage-only"
        if partial_cost is None:
            reasons.append("partial has nothing to test: no testable item and no flow in scope")
        else:
            reasons.append(f"the smallest partial audit (one item or flow) costs at least {partial_cost[0]} USD "
                           f"by the planning assumption, above the ceiling of {ceiling}")
    return {"verdict": v, "reasons": reasons, "recommended_mode": rec, "factors": est["factors"],
            "factors_before_grouping": est["factors_before_grouping"],
            "smallest_ceiling_usd": {"triage-only": 0.0,
                                     "partial": None if partial_cost is None else partial_cost[0],
                                     "full": full_cost[0]},
            "tasks_needed": needed, "non_synthetic_needed": non_synth_needed, "non_synthetic_potential": potential,
            "modes": modes, "cost_assumption_usd_per_run": [float(_v(prereg, "feasibility.run_usd_low")),
                                                            float(_v(prereg, "feasibility.run_usd_high"))]}


def check(run: str) -> dict:
    prereg = analyze.load_yaml(os.path.join(run, "preregistration.yaml"))
    f, candidates, flows = measure(run)
    out = {"facts": f}
    out.update(verdict(f, prereg, candidates, flows))
    return out


def to_markdown(res: dict) -> str:
    f, m = res["facts"], res["modes"]
    lo, hi = res["cost_assumption_usd_per_run"]
    lines = ["# Feasibility (P1.6)", "",
             f"Verdict: **{res['verdict']}**. Recommended mode: **{res['recommended_mode']}**.", ""]
    lines += [f"- {r}" for r in res["reasons"]] + ([""] if res["reasons"] else [])
    lines += ["| Measured | Value |", "|---|---|"]
    lines += [f"| {k.replace('_', ' ')} | {v} |" for k, v in f.items()]
    lines += ["", f"Cost ranges assume {lo} to {hi} USD per headless run, judge included. This is a planning "
              "assumption, not a price; P6 measures the real cost.", "",
              "| Mode | What runs | Headless runs | Cost range (USD) |", "|---|---|---|---|",
              f"| triage-only | P0-P3: inventory, hygiene, enforcement; no ablation | 0 ({m['triage-only']['note']}) | 0 |",
              f"| partial | P2-P3, then only the items and flows you name; no factorial screen | "
              f"{m['partial']['runs_fixed']} fixed + {m['partial']['runs_per_item']} per item "
              f"(+{m['partial']['runs_per_skill_or_agent_extra']} per skill or agent) + {m['partial']['runs_per_flow']} per flow | "
              f"{m['partial']['cost_usd_one_item'][0]}-{m['partial']['cost_usd_one_item'][1]} for one item |",
              f"| full | everything | {m['full']['runs']} (about {m['full']['days']} days) | "
              f"{m['full']['cost_usd'][0]}-{m['full']['cost_usd'][1]} |"]
    if m["full"]["p9_members_max"]:
        lines += ["", f"{res['factors_before_grouping']} testable items are grouped into {res['factors']} factors, for the "
                  f"screen and for the {m['full']['p9_items']} confirmations alike. A kept group's members are then confirmed "
                  f"one by one, at {m['partial']['runs_per_item']} runs each: up to {m['full']['p9_members_max']} runs more "
                  "in the worst case, not in the table."]
    plan = m["partial"]["plan"]
    if plan:
        lines += ["", f"## A partial audit {'that fits your ceiling' if plan['fits_ceiling'] else '(over your ceiling; an example)'}", "",
                  f"{len(plan['items'])} item(s) and {len(plan['flows'])} flow(s): {plan['runs']} runs ({plan['runs_fixed']} of them "
                  f"fixed), {plan['cost_usd'][0]}-{plan['cost_usd'][1]} USD, about {plan['days']} days. Items are ranked by "
                  "always-on tokens, uses and contradictions (only possible ones before P2); change the list as you like.", "",
                  "| Item | Always-on tokens | Uses | Contradictions | Runs |", "|---|---|---|---|---|"]
        lines += [f"| {c['item'].replace('|', '/')} | {c['always_on_tokens']} | {'-' if c['uses'] is None else c['uses']} | "
                  f"{c['contradictions']} | {c['runs']} |" for c in plan["items"]]
        lines += [f"| {x} (flow) | - | - | - | {m['partial']['runs_per_flow']} |" for x in plan["flows"]]
    sc = res["smallest_ceiling_usd"]
    lines += ["", f"Smallest ceiling for each mode (low estimate): triage-only 0; partial "
              f"{'not possible' if sc['partial'] is None else str(sc['partial']) + ' (' + str(m['partial']['smallest_is']) + ')'}; "
              f"full {sc['full']}. "
              f"Your ceiling: {f['ceiling_usd']}. The recommended mode fits it; the high end of a range may "
              "not, and the run stops at 80% of the ceiling to ask."]
    if res["verdict"] == "impossible":
        lines += ["", "Partial and full are not possible on this setup; triage-only is."]
    return "\n".join(lines) + "\n"


def table(prereg: dict, ceiling=None) -> str:
    lo, hi = float(_v(prereg, "feasibility.run_usd_low")), float(_v(prereg, "feasibility.run_usd_high"))
    lines = [f"Rough full-audit size by number of testable factors (planning assumption {lo}-{hi} USD per run):",
             "| Factors (skills and agents + prose groups) | Headless runs | Cost range (USD) | Days |", "|---|---|---|---|"]
    for sa, prose in ((2, 2), (4, 4), (10, 6), (20, 11)):
        e = estimate(prereg, sa, prose, 0)
        c = cost_range(prereg, e["full"]["runs"])
        over = " (over ceiling)" if ceiling is not None and c[0] > ceiling else ""
        lines.append(f"| {sa} + {prose} | {e['full']['runs']} | {c[0]}-{c[1]}{over} | {days(prereg, e['full']['runs'])} |")
    lines.append("Each delegation flow in scope adds "
                 f"{run_parts(prereg)['pf_per_flow']} runs. Triage-only (P0-P3) makes no audit runs.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("run")
    t = sub.add_parser("table")
    t.add_argument("prereg")
    t.add_argument("--ceiling", type=float)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "table":
            sys.stdout.write(table(analyze.load_yaml(a.prereg), a.ceiling))
            return 0
        res = check(a.run)
    except (OSError, ValueError, KeyError) as e:
        print(f"feasibility: {e}", file=sys.stderr)
        return 2
    inv = os.path.join(a.run, "inventory")
    os.makedirs(inv, exist_ok=True)
    with open(os.path.join(inv, "feasibility.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
        fh.write("\n")
    with open(os.path.join(inv, "feasibility.md"), "w", encoding="utf-8") as fh:
        fh.write(to_markdown(res))
    print(f"feasibility: {res['verdict']}; recommended {res['recommended_mode']}; "
          f"full {res['modes']['full']['runs']} runs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
