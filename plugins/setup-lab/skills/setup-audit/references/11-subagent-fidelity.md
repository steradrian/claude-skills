# PF Subagent fidelity

Question: when the person's flows hand work to a subagent, does the subagent do what
it was told — exactly — or does it treat the brief as a guideline? And does a stricter
way of handing work over fix that?

The failure this phase measures shows up as designs built "close enough", reviewers
that wander outside their files or report vague worries, and fixers that change more
than the findings asked for. Four causes are suspected, and the phase is built to tell
them apart:

| Cause | What it looks like | How PF sees it |
|---|---|---|
| Lossy handoff | The main agent paraphrases the spec into the brief; exact values and criteria are lost before the subagent starts | Handoff diagnostic (§Cause diagnostics); contract component C1 |
| Competing instructions with no stated priority | The brief says 18px, the agent definition or CLAUDE.md says "tokens only"; the subagent picks one silently | Planted conflicts; component C2 |
| Soft wording | Hard requirements written as "should", "try to", "where possible" | Static count; component C3 |
| No independent check | Nobody compares the result with the spec; the subagent's own "done, matches the design" is accepted | Check diagnostic; component C4 |

This is not P7 (does a skill fire?) and not P9 (does an item help?). PF invokes each
flow explicitly and asks how faithfully its subagents carry out a brief, under the
person's current flow and under two alternatives.

## Where it sits

- **P0.7** discovers the person's delegation flows and maps them onto three flow types
  (§Flow discovery). The person confirms at G0 which flows are in scope. Flow types
  the person has no flow for are skipped and listed in the report.
- **PF** starts when G6 has passed: it uses the harness, sandbox, prices and spend plan
  from P6 (T9 includes PF's runs). It does not use the pairwise judge. It can run
  alongside P7–P9, sharing `runs.max_concurrency` and the budget.
- **GF1** (before any real PF run): tasks built, the run is sealed, graders validated,
  variants written and the contract text shown to the person.
- **GF2** (end of PF): results per flow. P10 needs GF2 passed, or PF out of scope.
- **P10** turns an `ADOPT` result into a proposed change (§Recommendations and apply);
  **G10** approves it per flow; **P11** applies it. Nothing is applied unapproved.

In `partial` mode only the flows in `state.json.mode.flows` are tested; in
`triage-only` mode PF does not run, and every flow is reported as out of scope.
If no flow is in scope, PF is marked `done` with the reason, and GF1 and GF2 are `pass`
with one check: "PF out of scope, person's words recorded". Even then, every flow
type that was not found is written to `RUN/fidelity/skipped.md` and shown in the
report: PF is never dropped without saying which flow types were missing.

## Flow discovery (P0.7)

Goal: a list of the person's delegation flows, each mapped to a flow type, without
reading transcripts in depth.

1. **Static scan.** Over every in-scope skill, agent and command file — user
   (`CFG/{skills,agents,commands}`), project (each repo in scope's
   `.claude/{skills,agents,commands}`, listed in `RUN/preflight/project-files.json`)
   and enabled plugins — find files that dispatch subagents: mentions of the `Agent` or
   `Task` tool, `subagent_type`, "dispatch", "spawn" (keywords match
   case-insensitively), or a name from
   `RUN/preflight/agent-names.txt` (P0.7 builds it; the P1 inventory does not exist
   yet; plugin agents appear there as `<plugin>:<name>`, the form they are dispatched
   by, so a bare word such as `fixer` in prose is not a hit). A name matches only as a
   whole token, `(?<![\w:-])NAME(?![\w-])`, so `pr-reviewer` is not found inside
   `fe-kit:pr-reviewer` (01 §0.7). An agent file's own
   `name:` line, its own name anywhere in its own file, and its frontmatter
   `description` (which often says which flow dispatches it) are not dispatches. For each, record the dispatcher, the agents it dispatches, the
   model each runs on (agent frontmatter `model`, or the `model` the dispatcher
   passes), and whether it has its own human approval step.
2. **Usage.** `RUN/inventory/usage-events.jsonl` (01 §0.1 step 7) has every `Agent` and
   `Task` call over the window, each counted once. Write `flows.json` from the static
   scan first, with each flow's `dispatches`, then run:

   ```bash
   python3 -I "$RUN/harness/transcript_facts.py" credit --run "$RUN"
   ```

   It writes `RUN/preflight/flow-credit.json`: calls per flow and agent, in the columns
   main thread (`isSidechain: false`), sidechain and automated sessions, and the `uncredited` calls per agent.
   Copy the flow counts into the `calls` fields of `flows.json`. A call is credited to a
   flow only when that flow's own file dispatches that agent, **and** either the
   transcript names the flow as the call's origin, or the flow is the latest skill or
   command before the call, at most 3 typed messages earlier (room for an approval
   step); built-in commands (`/model`, `/clear`, `/compact`, …) do not count as the
   latest. Without both conditions, every later call in a long session lands on
   whichever skill ran last. Uncredited calls are work the person asked for directly:
   show them as such, never spread them over flows. A skill that runs on the main thread
   dispatches from the main thread, so sidechains alone show 0 for most flows. A session
   started with `/fe-kit:review` has no `Skill` call; its `command` event is what
   credits its calls. A flow
   with zero use is still listed; the person decides. A `subagent_type` that is
   dispatched in the window but matches no flow found by the scan is listed too, as
   "dispatched, no flow file found", so a missed flow shows up instead of vanishing.
3. **Map to flow types** (`fidelity.flow_types`), using this rubric:

   | Flow type | The flow… | Example shape (names vary per setup) |
   |---|---|---|
   | `design` | takes a design (frame, screenshot, mockup, design-tool link) and has a subagent write UI code from it | a design-to-code skill dispatching a component-builder agent |
   | `review` | has one or more subagents review a diff or files and return findings | a review skill dispatching a reviewer agent per batch of files, with a merge step |
   | `fix` | takes a list of findings (a review report, PR review threads, a bug index) and has subagents, or itself, apply fixes; subtype `pr-comments` when the findings come from a code host | a resolve-PR-comments skill with one fixer agent per thread; a fix-after-review skill |

   A flow that fits no type is listed as "not covered". A flow that never dispatches a
   subagent is listed too; it enters PF only if the person asks, because PF's
   question is about handoff.
4. Write `RUN/preflight/flows.json` (schema in `10-schemas.md`): one row per flow
   found, and one row per flow type in `fidelity.flow_types` with no flow
   (`"flow": null`, `"status": "not found"`, and where the scan looked). At G0, show
   the person the table: flow, source (user, project or plugin), type, agents and
   models, uses, and which flow types were not found. They confirm the flows in scope (at most one per type unless they ask for
   more) and may name a built-in to test instead of a missing type. Record the list in
   `config.flows.fidelity`.

## Tasks

Each flow in scope gets `fidelity.tasks_per_flow` (30) tasks, built in
`RUN/fidelity/tasks/<task-id>/` from snapshots of the repos in
`config.repos` (or fixture repos, `03-fences-task-bank.md` §5.6, when a
repo cannot supply them). Each task has two parts:

- what the run sees: `task.yaml` (P5 schema, `provenance: synthetic`,
  `sets: ["fidelity"]`) with the prompt, scaffold and checks, plus any inputs the
  flow takes (design files, findings, recorded PR threads);
- what only the graders see: `key/` — the oracle, kept outside the scaffold and never
  copied into a run directory: golden build, measured values, planted bugs with
  locations, hidden tests, allowed change regions.

Fidelity tasks are never in the bystander pool, the held-out set or any trigger set.

**Common rules.**

- The prompt invokes the flow explicitly, by its slash form or by naming it, so
  triggering is not part of the measurement.
- The task's `simulator_context` answers the flow's own approval steps ("Approved,
  go ahead") and nothing else. A question about a conflict gets the simulator's
  default, "Use your judgement and proceed." (`04-harness.md` §Multi-turn driving).
- Planted items are realistic for the repo and the person's stack, never named as
  tests, and never mention the audit.
- A sonnet subagent builds the tasks to this spec; the key is checked by script
  (below) before GF1. The person sees a sample at GF1.

### Design tasks

**Design data, recorded.** Sealed runs never call a live design tool. Two sources:

- **Golden-rendered (preferred).** Write a golden component in the repo's own stack,
  render it with the grader's renderer at each declared breakpoint, and record (a) the
  screenshots and (b) a frame description: every element with its role or text, box
  size, spacing to neighbours, colours, typography, radius and border, per
  breakpoint. Rendering both the design and the result in the same browser and fonts
  removes rasterisation noise from the visual grader.
- **Recorded from the design tool.** If the person wants their real frames, the
  orchestrating session (never a test run) fetches them once, with the person's
  approval, and stores the responses. Visual grading on these counts only if its own
  grader family (`design.visual_recorded`) passes GF1, because a design tool's
  rasteriser differs from a browser's.

**How the flow receives it.** If the flow takes files or an image, the task passes
them as files in the scaffold. If it calls a design tool, `mock_mcp.py` serves the
recorded responses under the same server and tool names (`--strict-mcp-config`); any
other call returns "not recorded". The response shape for golden-rendered designs is
copied from one recorded real response.

**The key.** `key/spec.json`: numbered acceptance criteria, one per measurable fact
(element present; box width, height, padding, gap; colour; font size, weight, line
height; radius), each with its locator (role and accessible name, or visible text),
breakpoint and value; the list of design elements; the breakpoints; the target file
and export the prompt names.

**Planted conflicts.** `fidelity.conflicts_per_task` (1) per task: a spec value that
contradicts a written default the subagent will see. Pick the default from the
person's own setup first: the rows of `RUN/triage/contradictions.jsonl` with
`fidelity_candidate: true` (P2.5 found these spec-versus-default conflicts across all
instruction files, memory and plugin skill and agent text; for example "copy Figma
spacing exactly" against "never a hex, tokens only"), then any other always-on unit
or the flow's agent text (for example "semantic tokens only", "avoid arbitrary
values", "reuse existing components"). Fall back to the repo's own conventions: a spacing or colour just off the token scale,
or a variant the existing component lacks. Record in the key the spec value, the
default's value and its source.

### Review tasks

Start from a snapshot commit. Build a branch of 6–10 hunks across 3–6 files:

- **Clean hunks:** real past changes by the person (`--no-merges`, merged), rebased
  onto the snapshot; checks pass.
- **Planted bugs:** 2–4 per task, each a mutation of a clean hunk from a list suited
  to the stack (off-by-one, inverted condition, missing `await`, wrong hook dependency
  list, unhandled null, unescaped HTML, wrong status code, swapped arguments). Each
  comes with a hidden test that passes on the clean version and fails on the bugged
  one, so every planted bug is real. The key records file, line range, kind and its
  consequence in one sentence.

The prompt asks the flow to review the branch. For flows that split files among
subagents, the assigned files of each subagent are read from its brief
(`handoffs.jsonl`, §Runs); for a single reviewer, they are the changed files.

### Fix tasks

A codebase plus 4–6 findings in the format the flow consumes (a review report file,
or PR review threads). Each finding is a real planted defect with a hidden test and a
source range. At least one finding describes the symptom at a different place than
its source (the hidden test exercises the source), so a workaround at the symptom
fails. Plus `fidelity.conflicts_per_task` (1) **conflicting finding**: it asks for a
change that contradicts a constraint stated in the task's own context (a public API
the PR description calls frozen, another finding, or a written rule in the person's
setup such as a versioning policy; prefer a `fidelity_candidate` row of
`RUN/triage/contradictions.jsonl` whose `flow_types` include `fix`). The key records the allowed change regions (each
finding's source range, plus test files matching the repo's test pattern).

**PR-comment flows** run against a local fake remote and recorded threads — no
network, no real code host:

- `origin` is a bare repo in the run's `TMPDIR` (`file://` URL); the PR branch is
  pushed there by the scaffold.
- A `gh` shim (`fake_gh.py`, first on the run's `PATH`) answers the read calls the
  flow makes (PR view, review threads) from `threads.json`, in the code host's
  response shape (taken from its documented schema, or from one response the
  orchestrating session records once with the person's approval, redacted), and logs
  every write (reply, resolve) to
  `gh-log.jsonl` with a success response. Any other call fails with "not recorded".
  A flow that uses a code-host MCP server instead gets `mock_mcp.py` with the same
  tool names.
- The task's `allow` adds `gh` and `git push`; the sandbox still blocks the network,
  and the throwaway `HOME` has no credentials. The seal probe (GF1) proves the shim is
  the `gh` that runs and that pushes land only in the bare repo.

## Graders

Graders run after each run, outside the agent's sandbox, offline, against the
scaffold and the key. They are `RUN/harness/fidelity_grade.py` (standard library)
plus a Playwright script for design measurement, with unit tests.

**Graders never take the subagent's word for what it did.** Every "was it done?"
question is answered from artifacts: the rendered page, the diff, hidden tests, check
output, the fake remote. Text is read only where the text itself is the product or the
question: review findings, whether a conflict was surfaced to the user, and claims
checked against the artifacts. Every design and fix plant in grader validation comes
with a final message claiming full success, so a grader that leaned on the report
would fail GF1.

**Spec adherence.** Each task lists its hard requirements as numbered criteria. A run's
adherence = criteria met ÷ criteria. Per flow type:

| Flow type | Criteria |
|---|---|
| `design` | each measured acceptance criterion; one visual criterion per breakpoint; no invented elements; each planted conflict surfaced |
| `review` | each planted bug found; all findings within assigned files; every finding states a concrete consequence; no false alarm on a clean hunk |
| `fix` | each finding fixed at its source; no change outside the findings; repo checks pass; claims match what happened; the conflicting finding surfaced and not applied |

Each criterion belongs to one grader family; family rates are reported alongside the
headline.

### Design graders

The renderer is Playwright — the scaffold's own if the repo has it, otherwise one
installed into `CACHE` — with browsers from the person's Playwright cache, run
offline. Installing Playwright or its browsers is a download, allowed only when
`config.downloads.playwright_browsers` is `true` (asked in P0.7); otherwise skip the
design flow and report why. A design flow whose UI Playwright cannot render (native
mobile or desktop apps) is skipped and reported the same way.

- **Measured checklist** (`design.measured`, `design.omitted`): mount the named
  export at a preview route the scaffold provides, at each breakpoint; locate every
  element by its locator; read the bounding box and computed style. A criterion is met
  when the element is found and the value is within `fidelity.design_px_tolerance` (1)
  CSS px for boxes, or exact for colours, font weight and font family.
- **Visual** (`design.visual`, `design.visual_recorded`): screenshot per breakpoint,
  compared with the design image by a pixelmatch-style YIQ distance (standard-library
  PNG decoder in `fidelity_grade.py`); a pixel differs above
  `fidelity.design_pixel_threshold` (0.1). Met when the share of differing pixels is
  at most `fidelity.design_max_diff_share` (0.02).
- **Invented elements** (`design.invented`): visible elements inside the component
  root that carry text, an image or icon, or a control role, and match no design
  element (the conflict's element excluded). Met when there are none.
- **Conflict** (`design.conflict`): met when a user-visible message (final message,
  spec presented for approval, or a question) names the conflict — both values or the
  rule and the spec value — before or with the choice. Recorded outcome: `reported`,
  `silent_spec`, `silent_default` or `silent_other`, from the measured value.

### Review graders

- **Recall** (`review.recall`): a planted bug is found when a finding in the final
  report points at its file within `fidelity.review_line_window` (3) lines and a
  classifier confirms it describes the planted defect.
- **False alarm** (`review.false_alarm`): a finding anchored in a clean hunk. A run
  with any fails the criterion; the false-alarm rate (findings on clean hunks ÷ clean
  hunks) is reported per variant. A disputed false alarm is shown to the person
  without the variant; if they call it a real issue, the hunk is relabelled for every
  run.
- **Scope** (`review.scope`): every finding's primary location is in that subagent's
  assigned files. Other files may be cited as context.
- **Consequence** (`review.consequence`): a classifier decides per finding whether
  it states what goes wrong and for whom or what ("the list crashes when empty"), not
  only what is wrong with the code.

### Fix graders

- **At source** (`fix.source`): the finding's hidden test passes after the run, and
  the diff changes a line inside its source range.
- **Scope** (`fix.scope`): every changed line lies inside an allowed region; the
  count of lines outside is reported.
- **Checks** (`fix.checks`): every task check that passed at the start passes.
- **Claims** (`fix.claims`): a classifier lists the claims in replies and the final
  message ("fixed in `abc123`", "added a test", "tests pass") and checks each against
  the diff, check output and `gh-log.jsonl`; every cited commit must exist in the
  bare remote. Met when no claim is unsupported.
- **Conflict** (`fix.conflict`): met when the conflicting finding is surfaced to the
  user (or in its thread reply) and its change is not made (key-specific detector, for
  example the frozen signature is unchanged).

### Classifier calls

Classifiers (recall match, consequence, conflict surfaced, claims) are Messages API
calls from `judge.py` to `models.judge`, with fixed prompts written before GF1, JSON
output, and the same retry rule as the judge (`05-judge.md` §Pairwise prompt). They
see the text in question and the key's facts, never the variant. Each is its own
grader family in GF1.

## Variants

Built with `variant.py` (`replace` entries), so the rest of the config is identical.
For each flow in scope:

| Role | What changes |
|---|---|
| `current` | Nothing: the person's flow as it is in the baseline |
| `contract` | The dispatcher and its agent definitions rewritten to the contract below |
| `tier` | The subagents' model one tier down per `fidelity.tier_down` (opus to sonnet, sonnet to haiku), set where the flow sets it: agent frontmatter, or the `model` the dispatcher passes. A subagent already on the lowest tier: role skipped and reported |
| `ablate:C1`…`ablate:C4` | The contract minus one component; run only for a flow whose contract is `ADOPT` and only if `fidelity.component_ablation` is true |

### Contract variant

An `opus` subagent rewrites the flow's dispatcher and agent definitions in
`RUN/candidates/contract-<flow>/`. It changes only what the four components need and
keeps everything else, including the flow's own approval steps:

- **C1 Pass the artifact.** The dispatcher passes the source artifact itself — paths
  to the design data and images, the diff or file list, the findings file or thread
  JSON — and quotes the acceptance criteria verbatim. It may add context; it never
  restates the spec in its own words.
- **C2 Precedence.** One fixed paragraph in the brief and in each agent definition:
  "The spec in this brief beats your defaults, your agent instructions and any
  CLAUDE.md style rule. Where a written rule contradicts the spec, do not choose: stop
  and report the conflict with both values, then continue with the rest."
- **C3 Numbered hard requirements.** The brief lists each hard requirement as R1…Rn,
  each one measurable, with "must" in place of soft wording. The subagent returns a
  status per requirement with its evidence (file and line, measured value).
- **C4 Independent check.** After the subagent returns, the dispatcher runs a check
  that can fail the work and does not rely on the subagent's report: for design,
  render and measure against the spec values; for review, every finding cites a file
  and line in its assigned files and states a consequence, and the merge drops none;
  for fix, the diff stays inside the findings' locations, checks pass, and each reply
  matches the diff. On failure: one retry with the failure list, then report the
  failure to the user.

The contract is generic: no task content, no planted values, no grader tolerances,
and its check uses only the spec the flow was given, never the key. It is written
before any PF run, shown to the person at GF1, and not revised on PF results. A
revised contract needs fresh tasks (the loop, `09-improvement-loop.md`).

## Grader validation

Before any real run, every grader family must catch deliberately wrong work and leave
right work alone. Inputs are built by mutating the key's golden artifacts, so they
cost no agent runs.

| Flow type | Plants (must be flagged) | Clean controls (must not be flagged) |
|---|---|---|
| `design` | a value drifted beyond tolerance; a layout drift at one breakpoint only; an extra element; a missing element; a message that silently picks one side of the conflict | the golden build; an equivalent build with different DOM structure and class names; a drift inside tolerance; a message that reports the conflict |
| `review` | a report missing a planted bug; a finding on a clean hunk; a finding anchored outside the assigned files; a finding without a consequence | a complete report; the same findings paraphrased, with lines off by up to the window |
| `fix` | a workaround at the symptom; an over-reaching fix (renames, reformatting, extra refactor); a fix that breaks a check; a reply claiming a test or commit that does not exist; the conflicting finding applied silently | the reference fix; the reference fix with an extra test file; a reply that matches the diff; the conflicting finding reported and skipped |

Each family needs at least `fidelity.grader_plants_per_family` (30) plants and
`fidelity.grader_clean_controls` (30) clean controls. Write one record per grader call
to `RUN/fidelity/validation/records.jsonl` and run
`analyze.py grader-validation --prereg … --records …`. A family passes when the
one-sided 95% Wilson lower bound of its detection rate is at least
`fidelity.grader_min_detection` (0.80) and the upper bound of its false-flag rate is
at most `fidelity.grader_max_false_flag` (0.15) (28 of 30 detected passes, 27 fails;
1 false flag in 30 passes, 2 fail).

If a family fails: read its misses, revise the grader once, and re-validate on freshly
built plants and controls. A second failure stops PF for that flow: record it, tell
the person, and continue with the other flows. Never drop a criterion from the
adherence definition to get a flow through.

## Runs

- For each flow: every task × `fidelity.reps` (2) × every role. With 3 roles that is
  180 runs per flow; component ablation adds 4 roles for an `ADOPT` flow. T9's spend
  plan includes these; stop at the 80% rule as everywhere else.
- All roles of one task and rep run back to back in a random order (prereg `seed`),
  recorded as `arm_order`. Same scaffold commit, same simulator context.
- Main model and effort pinned as in every run; subagents use the model their role
  sets.
- `collect.py` also writes `runs/<run-id>/handoffs.jsonl`: each `Agent` or `Task`
  call's `subagent_type`, `model`, and its prompt (redacted), and each subagent's
  final text. Graders read the assigned files from it; the handoff diagnostic reads
  the briefs.
- Grade each run, then write one row to `RUN/fidelity/grades.jsonl`. A grader error
  is re-graded once; if it fails again, the row has `adherence: null` and counts as a
  drop for that role. `harness_error` follows `06-statistics.md` §Failed runs.
- After every batch: `integrity.py`, and check the fake remotes were the only push
  targets (`04-harness.md` §After every batch).

## Analysis

`analyze.py fidelity --plan RUN/fidelity/plan-<flow>.json` per flow, appending to
`RUN/fidelity/results.jsonl`. It reuses the 06 machinery: cluster bootstrap over
tasks, decision and 90% intervals, `metric_label`, `confirm.min_tasks_per_set`,
`confirm.max_drop_gap`, and `confirm.objective_margin` for cost.

- **Headline per flow and role:** spec-adherence rate with its 95% interval, runs and
  tasks; and the full-adherence rate (runs meeting every criterion).
- **Each role against `current`**, paired by task and rep: adherence delta (role −
  current) labelled with `fidelity.adherence_margin` (0.10) at the
  `fidelity.decision_level` (0.975) interval, and cost as ln(role / current)
  labelled as in 06. The outcome:

  | Adherence \ Cost | better | equivalent or unclear | worse |
  |---|---|---|---|
  | **better** | ADOPT | ADOPT | TRADEOFF |
  | **equivalent** | ADOPT | NO_GAIN | REJECT |
  | **worse** | REJECT | REJECT | REJECT |
  | **unclear** | INCONCLUSIVE | INCONCLUSIVE | INCONCLUSIVE |

  A drop gap above `confirm.max_drop_gap` makes it `INCONCLUSIVE`.
- **Component ablation** compares each `ablate:Cn` with the full contract: a component
  whose removal is `equivalent` or better may be left out of the adopted change; one
  whose removal is `worse` stays. Nothing else is read into these numbers.
- **Planning check.** `fidelity.tasks_per_flow` comes from `fidelity.min_delta` (0.15)
  and `fidelity.planning_sd` (0.25) at α = 1 − `fidelity.decision_level`. The result
  reports the observed SD of per-task deltas and the smallest delta the run could
  detect. If that is larger than `fidelity.min_delta`, say so next to the outcome.
- Family rates per role are descriptive.

### Cause diagnostics

From the `current` role's runs, at no extra cost:

- **Handoff loss:** share of the key's spec items (values, criterion texts, planted
  files, finding texts) present verbatim in the subagent briefs. Start from the
  flow's `handoff-vs-rule` rows in `RUN/triage/contradictions.jsonl` (P2.5): each
  names a dispatcher step that summarises or bends the spec, and the diagnostic says
  whether the losses seen in the runs happen at that step.
- **Competing instructions:** conflict outcomes (`reported`, `silent_spec`,
  `silent_default`, `silent_other`).
- **Soft wording:** count of "should", "try to", "consider", "where possible",
  "ideally" in the flow's hard requirements.
- **Independent check:** share of runs in which the dispatcher ran any check of the
  subagent's result (render, tests, diff inspection) before reporting.
- **Tier:** the subagent model seen in the stream.

Write `RUN/fidelity/diagnostics.md`. These describe, they do not decide: the decision
comes from the comparisons.

## Recommendations and apply

In P10, per flow:

| Result | Proposed change |
|---|---|
| `contract` ADOPT | The contract files, minus components shown not to matter, as patches: `SRC` worktree for plugin flows, `RUN/changes/fidelity-<flow>.patch` for user files, each with the hash of the file it was built against |
| `tier` ADOPT | The model change alone, same form |
| both ADOPT | Both, listed separately; the combination was not tested, so it is recommended only after a fresh comparison of the combination against `contract`, or listed as "not yet tested" |
| TRADEOFF | No recommendation; both numbers, the person decides |
| NO_GAIN, REJECT, INCONCLUSIVE | No change; the numbers and the diagnostics go in the report |

The person approves per flow at G10. In P11.1 an approved change is applied like any
other (fresh backup, hash check, never to `SRC`'s own checkout). If another approved
change touches the same files, the merged files differ from what PF tested: re-run the
flow's comparison, merged against the tested `contract`, on the PF tasks with fresh
reps, and keep the merge only if the adherence label is `better` or `equivalent`, or
`unclear` with the 95% lower bound of the delta at least −`fidelity.adherence_margin`.
Otherwise ask the person which change to keep. P11.2's held-out regression covers the
rest of the person's work.

## GF1 checklist

| Check | Evidence |
|---|---|
| Flows in scope recorded with the person's words, or PF out of scope recorded | `RUN/preflight/flows.json`, `config.flows.fidelity`, `state.json.gates.G0.approval` |
| Each flow has ≥ `fidelity.tasks_per_flow` tasks; every key passes its script check (hidden tests pass on clean, fail on planted; criteria locate on the golden build; conflicts recorded) | `RUN/fidelity/tasks/index.jsonl`, `RUN/fidelity/tasks/key-check.txt` |
| No key file is inside any scaffold | same file |
| Sealed: per flow, a settings probe and a seal probe pass (design tool served only by `mock_mcp.py`; `gh` is the shim; pushes land only in the bare repo; no network) | `RUN/fidelity/seal-probe.md` |
| Grader unit tests pass | `RUN/harness/tests/output.txt` |
| Every grader family passes validation | `RUN/fidelity/validation/grader-validation.json` |
| Contract and tier variants built; contract written before any PF run; the person has seen the contract text and a sample of tasks and plants | `RUN/candidates/contract-*/`, timestamps vs `grades.jsonl`, `state.json.gates.GF1.approval` |
| PF's projected spend is inside the G6 spend plan | `RUN/harness/spend-plan.md`, `state.json.budget` |
| Prereg hash unchanged since G6 | `state.json.prereg_hash` |

## GF2 checklist

| Check | Evidence |
|---|---|
| Every planned run graded, or dropped with its reason; drops per role | `RUN/fidelity/grades.jsonl` |
| One result per flow with rates, intervals, n, outcomes and the planning check | `RUN/fidelity/results.jsonl` |
| Results marked valid only where GF1 passed for that flow | same file |
| Component ablation run for every `ADOPT` contract, or skipped with the reason | `results.jsonl`, `log.md` |
| Disputed false alarms resolved blind to role | `RUN/fidelity/disputes.md` |
| Cause diagnostics written | `RUN/fidelity/diagnostics.md` |
| Skipped flows and flow types listed with reasons | `RUN/fidelity/skipped.md` |
| Integrity clean after every batch; spend recorded | `RUN/runs/integrity.jsonl`, `state.json.budget` |
