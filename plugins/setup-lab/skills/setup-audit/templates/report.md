# Setup audit — <run-id>

This report stays on your machine. Only the section between the `shareable` markers
is meant to be shared, after `scripts/scrub_summary.py` passes on it
(`references/08-apply-verify.md` §10.4).

<!-- shareable:start -->
## Shareable summary

Counts and verdicts only. No item names, prompts, code, paths, repo names or secrets.

### Run status

| Measure | Value |
|---|---|
| Run mode | <full, partial or triage only> |
| Phase reached | <P0 to P11, or PF> |
| Stopped because | <completed, triage only chosen, partial run chosen, setup too small, no git history, no API key, budget reached, stop condition, person stopped> |

### Setup shape

| Measure | Value |
|---|---|
| Operating system | <os> |
| Model tested | <model> |
| Effort | <effort> |
| Transcript window days | <n> |
| Automated session share | <share> |
| Always-on tokens before | <n> |
| Always-on tokens after, projected | <n> |
| Instruction documents: user / parent / project / managed | <n> / <n> / <n> / <n> |
| Instruction files shared with other tools / copies | <n> / <n> |
| Skills: user / project / plugin | <n> / <n> / <n> |
| Agents: user / project / plugin | <n> / <n> / <n> |
| Commands: user / project / plugin | <n> / <n> / <n> |
| Hooks: user / project / plugin | <n> / <n> / <n> |
| Permission rules: user / project | <n> / <n> |
| MCP servers: user / project; connectors | <n> / <n>; <n> |
| Memory files | <n> |
| Plugins enabled / marketplaces / local plugin sources | <n> / <n> / <n> |
| Repos in scope | <n> |
| Stacks | <stack>: <n> |
| Delegation flows: design / review / fix | <n> / <n> / <n> |
| Flow types not found | <n> |

### Verdicts by item class

| Class | Items | KEEP | ABSORBED | HARMFUL | TRADEOFF | NOT_FIRING | INCONCLUSIVE | ENFORCED |
|---|---|---|---|---|---|---|---|---|
| FACT | <n> | <n> | <n> | <n> | <n> | <n> | <n> | <n> |
| VISIBLE | <n> | <n> | <n> | <n> | <n> | <n> | <n> | <n> |
| GUARD | <n> | <n> | <n> | <n> | <n> | <n> | <n> | <n> |
| BEHAVIOR | <n> | <n> | <n> | <n> | <n> | <n> | <n> | <n> |
| PROCEDURE | <n> | <n> | <n> | <n> | <n> | <n> | <n> | <n> |
| META | <n> | <n> | <n> | <n> | <n> | <n> | <n> | <n> |
| SKILL | <n> | <n> | <n> | <n> | <n> | <n> | <n> | <n> |
| AGENT | <n> | <n> | <n> | <n> | <n> | <n> | <n> | <n> |
| COMMAND | <n> | <n> | <n> | <n> | <n> | <n> | <n> | <n> |
| DUPLICATE or STALE, removed in hygiene | <n> | | | | | | | |

### Subagent fidelity by flow type

| Flow type | Role | Adherence | 95% interval | Runs / tasks | Outcome |
|---|---|---|---|---|---|
| <design, review or fix> | <current, contract or tier> | <rate> | <low> to <high> | <n> / <n> | <ADOPT, TRADEOFF, NO_GAIN, REJECT or INCONCLUSIVE> |

### Harness checks

| Check | Result |
|---|---|
| Isolation and side-effect guard | <pass or fail> |
| Noise floor centred | <pass or fail> |
| Planted controls detected, inert control not detected | <pass or fail> |
| Judge agreement with the person | <rate>, <n> pairs |
| Grader validation | <pass or fail> |
| Held-out regression | <pass, fail or not run> |

### Volume

| Measure | Value |
|---|---|
| Test runs | <n> |
| Judge calls | <n> |
| Input tokens | <n> |
| Output tokens | <n> |
| Tasks: real / hand-picked / synthetic | <n> / <n> / <n> |
<!-- shareable:end -->

## Summary

- Always-on context: **<before> → <after> tokens** (projected, if all recommendations are approved)
- Verdicts: KEEP <n> · ABSORBED <n> (of which leans helpful <n>) · HARMFUL <n> · TRADEOFF <n> · NOT_FIRING <n> · INCONCLUSIVE <n> · ENFORCED <n>
- Already applied: <n> hygiene fixes (G2), <n> guards enforced (G3)
- Spend: $<spent> of $<ceiling> ceiling ($<plan> plan)
- Not covered: <items out of scope, items not confirmed for budget (with the person's approval), items untestable in the harness (outward tasks only), strata below minimum>

## How much to trust this

| Check | Result |
|---|---|
| Isolation (T1), side-effect guard and sandbox (T3) | |
| A/A noise: pooled *S* centred on 0.5, per-stratum tests, judge position bias (T5) | |
| Planted harmful / helpful / moderate rule detected (T6) | |
| Planted inert rule not detected (T7) | |
| Judge vs your labels: agreement / κ / position consistency / score concordance (T8) | |
| Transcript window (days kept by `cleanupPeriodDays`) and automated sessions excluded | |
| Task provenance per set: real / hand-picked / synthetic; realism review result | |
| Verdicts that change without synthetic tasks | |
| Synthetic share of trigger prompts; fence-midsession tasks | |
| Tasks with transcript-only references; verdicts that change without them | |
| Dropped pairs per arm; verdicts made INCONCLUSIVE by unequal drops | |
| Deviations from real-session conditions (e.g. hooks not firing under `--bare`) | |
| Model and effort these results hold for | |
| Subagent fidelity: every grader family validated (GF1); flows skipped | |

## Decisions needed

<!-- Each TRADEOFF, INCONCLUSIVE, cut-and-watch candidate, collision. One line each:
     item, the numbers, the choice. Each "ABSORBED — leans helpful" item is its own
     decision, never part of an approve-all: item, S with its 90% interval, the
     largest S not excluded, and the question "delete this item?". If the transcript window was short and the person
     has not answered the P0.6 retention question, ask it here. -->

## Recommended changes

| Item | Verdict | Trigger S (95% CI, n) | Bystander S (95% CI, n) | Cost / checks passed | Largest S not excluded (ABSORBED) | Leans helpful (ABSORBED) | Why it existed | Action | Tokens saved |
|---|---|---|---|---|---|---|---|---|---|

## Applied during the audit

### Hygiene (G2)

### Enforcement (G3)

## Items kept, with evidence

| Item | Verdict | Evidence |
|---|---|---|

## Subagent fidelity (PF)

<!-- Per flow in scope. Skipped flow types and why. Headline: spec-adherence rate per
     role with its 95% interval, runs and tasks. Never a rate without n. -->

| Flow (type) | Role | Adherence (95% CI) | Full adherence | Runs / tasks | vs current: adherence Δ (CI), cost | Outcome |
|---|---|---|---|---|---|---|

- Grader validation (GF1): families, detection and false-flag bounds
- Cause diagnostics: handoff loss, conflict outcomes, soft wording, independent check
- Component ablation (contract `ADOPT` only)
- Smallest delta the run could detect, against `fidelity.min_delta`
- Proposed change per flow, or "no change" with the reason

## Regression on held-out tasks (P11)

<!-- Say which check ran: non-inferiority at regression.delta_ni, or the
     gross-regression fallback at regression.fallback_delta_ni. n, S, interval,
     primary objective metrics, and any reverts. -->

## Watch list
