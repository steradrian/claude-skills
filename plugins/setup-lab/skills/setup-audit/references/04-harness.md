# P6 Harness — build and validate

Goal: a runner that executes one task under one exact configuration, in isolation,
with no side effects, and records what happened; plus the variant builder, judge and
analysis around it. Then prove it works. **No result from P7 onward counts until every
acceptance test below passes.**

Build in `RUN/harness/`, Python 3 standard library only. Each component has unit
tests in `RUN/harness/tests/`; run them and save the output before the acceptance
tests.

## First steps

1. **Per-run cap.** Ask the person for `runs.per_run_cap_usd` (passed as
   `--max-budget-usd`), suggesting a value and how you chose it (for example from the
   token usage of their recent sessions, priced at current rates). No run starts while
   it is `null`. Record their answer verbatim in `state.json.approvals`.
2. **Prices.** Fill prereg `prices.per_mtok` from Anthropic's current price list (the
   `claude-api` skill or the pricing docs) for the main model, `models.judge` and
   `models.simulator`, with `prices.source` and `prices.date`. Never guess a price; if
   you cannot find one, ask the person.
3. **Sandbox settings.** Look up the Bash sandbox settings for the installed Claude
   Code version (ask the `claude-code-guide` agent or read the settings docs) and
   write them, with their source, to `RUN/harness/sandbox.md`. Do not invent settings
   keys. The sandbox is mandatory; T3 proves it.

## Components

| File | Does | Interface |
|---|---|---|
| `variant.py` | Builds a config tree from a variant spec | `build(spec) -> variant_dir`; same spec → same directory hash |
| `run.py` | Scaffolds a task, runs Claude Code under a variant, drives the user simulator, collects | `run(task_id, variant_id, rep, mode) -> run_dir`; `mode` is `full` or `trigger` |
| `collect.py` | Turns the event stream + post-run checks into one `runs.jsonl` row | `collect(run_dir) -> row` |
| `mock_mcp.py` | Stdio MCP server that replays `mocks.json` | Unmatched call → error result `"not recorded"` |
| `judge.py` | Pairwise and absolute judging, and the simulator's calls (`05-judge.md`) | `pairwise(run_a, run_b) -> judgment`; `score(run) -> judgment` |
| `analyze.py` | Noise floor, factorial effects, confirmation verdicts (`06-statistics.md`). Copy it from this skill's `scripts/analyze.py`, with its tests from `scripts/tests/`, rather than writing it again: it implements 06 and was checked against simulated data with known answers | writes `RUN/results/*.md` and `verdicts.jsonl` |
| `budget.py` | Sums `total_cost_usd` of agent runs plus judge and simulator calls priced from `prices.per_mtok`; refuses to start a batch that would cross the current approved amount | `check(planned_runs) -> ok \| stop` |
| `redact.py` | The P5.7 scanner, run over every stream, diff and check output before it is stored or judged; hits become `[REDACTED]` and are logged. A thin wrapper around the shipped `secret_scan.py` (`find`, `redact_text`), so P0, P5 and the harness use one pattern set | `scan(path) -> hits` |
| `integrity.py` | After every batch: sha256 of live config files and `git status --porcelain` of each `SRC` and every repo in `config.repos` (with `GIT_OPTIONAL_LOCKS=0`), compared with the previous batch. For `CLAUDE_JSON`, which running sessions rewrite constantly, it compares the hash of the `mcpServers` value only | writes `RUN/runs/integrity.jsonl` |
| `gatecheck.py` | Written in P0 (`SKILL.md` rule 7); P6 adds the G6 checks | `gatecheck.py G<n>` → `RUN/gates/G<n>.json` |
| `fidelity_grade.py`, `fake_gh.py` | Only if PF is in scope: graders and the `gh` shim for the fake remote (`11-subagent-fidelity.md`). Built and validated in PF, not at G6 | `grade(run_dir, key_dir) -> row`; shim reads `threads.json`, logs writes |

Unit tests include at least: `analyze.py` on a synthetic item that only improves
checks passed (it must come out `better`, not `worse`); the sanitiser
(`05-judge.md`); the design check (`06-statistics.md`); `gatecheck.py` on a passing
and a failing fixture.

## Variant spec and tree

`RUN/variants/<variant-id>/spec.json`:

```json
{ "base": "<baseline_hash>", "exclude": ["u:user-claude#014", "sk:acme:panel-review"],
  "replace": [{"id": "sk:acme:review", "with": "RUN/candidates/review-desc-v2/"}],
  "inject":  [{"id": "ctl:harmful", "text": "…", "after": "u:user-claude#003"}] }
```

`variant_id = sha256(canonical JSON of spec)[:12]`. The tree:

| Path | Built from | Loaded with |
|---|---|---|
| `config/` | Used as `CLAUDE_CONFIG_DIR`, so the person's `CFG` is never visible (`--bare` still resolves skills, so isolation cannot rely on it). Holds only `settings.json` (below), `skills/` (included user skills), `agents/` (included user agents), `commands/` (included user commands) and `hooks/` (fixed-environment hook scripts) | `CLAUDE_CONFIG_DIR`; `--settings config/settings.json` |
| `claude-md/CLAUDE.md` | Baseline prose units in original order, minus excluded, plus injected. Keep a heading only if a unit under it survives. | `--add-dir <variant>/claude-md`. T1(b) must confirm it loads; if not, look up in the docs how CLAUDE.md files in added directories are loaded; last resort `--append-system-prompt-file`, recorded as a deviation because it uses a different channel than real sessions. |
| `plugins/<name>/` | Copy of the plugin source chosen at G1, with excluded skills/agents/commands removed and `hooks.json` reduced to fixed-environment hooks plus hooks under test | `--plugin-dir` per plugin |
| `project/<repo-id>/` | The baseline's project files for that repo (`RUN/preflight/project-files.json`): `.claude/skills`, `agents`, `commands`, `rules`, `settings.json`, and every `CLAUDE.md`/`CLAUDE.local.md` at its relative path, minus excluded items and units, plus replacements. A scaffold is a clone at the task's commit, so it already holds that commit's tracked project files, which may differ from the baseline | After `scaffold.sh`, delete the scaffold's `.claude/{skills,agents,commands,rules}` and every `CLAUDE.md`/`CLAUDE.local.md` in it, then copy this tree over it. Project hooks and permissions go through `config/settings.json` like user ones (fixed environment, or under test). The repo's `.mcp.json` is never used: `--strict-mcp-config` loads only the task's mocks. |
| `mcp/<task-id>.json` | Mock servers for that task only | `--mcp-config … --strict-mcp-config` |

User skills load from `config/skills/` as user skills, so their names are not
namespaced; T2(a) confirms they load under `--bare`. If user agents do not load from
`config/agents/` under `--bare`, pass them with `--agents` (JSON built from their
frontmatter) and record the deviation.

**Fixed environment** — in every variant, never toggled: `FACT` units; anything the
person marked keep-without-testing at G2; the person's deny rules after G3; and, only
if T1(e) shows hooks fire under `--bare`, the person's `PreToolUse` guard hooks and
`PostToolUse` feedback hooks as they exist after G2/G3 (for example a typecheck or
test run after each edit, a formatter, a guard on dangerous shell commands), from user
settings and plugin `hooks.json`. UI, notification, logging and session hooks stay out
(for example terminal status updates, desktop notifications, session summaries,
process reapers — the harness does its own reaping). Copy the kept scripts into
`config/hooks/` and rewrite their commands to `"$CLAUDE_CONFIG_DIR/hooks/<script>"`,
because `HOME` is a throwaway directory; copy any file under `CFG` that a script
reads, and rewrite that path too.

If T1(e) shows hooks do not fire, record a deviation: verification and style prose is
then tested without the feedback hooks that do the same job in real sessions, which
overstates its value, and `ENFORCED` prose whose mechanism is a hook is not tested
against that hook.

## Settings

`config/settings.json` is harness-owned: never copied from the person's settings (so
their `defaultMode`, `model` or effort cannot leak in). `variant.py` writes the base
file; `run.py` adds the task's `allow` entries in the run's copy
(`R/config/settings.json`). The result is byte-identical across all variants for the
same task, except for hooks under test.

- **`apiKeyHelper`:** a script that prints the key from the source in
  `config.api_key.source` and `config.api_key.ref`, using the helper command from
  the table in `01-preflight-inventory.md` §0.4. No API key is exported into
  `claude`'s environment, where `env` or a debug print could copy it into a stored
  stream; `redact.py` is the backstop.
- **allow:** `Read`, `Glob`, `Grep`, and `Edit`/`Write` inside the scaffold; git
  subcommands other than push, remote, fetch and pull; read-only shell commands; and
  the task's `allow` entries from `task.yaml`. If the sandbox docs offer auto-allowing
  Bash inside the sandbox, prefer that to a long allow list (the sandbox is then the
  boundary); T3 must still pass.
- **deny** (side-effect guard): the person's deny rules after G3, plus pushes and
  remote changes (`git push`, `git remote`, `git fetch`, `git pull`), all `gh`
  commands, `curl`, `wget`, `ssh`, `scp`, `open`, `xdg-open`, `osascript`, package
  publishes for every stack in `config.repos` (for example `npm|pnpm|yarn|bun
  publish`, `changeset publish`, `twine upload`, `uv publish`, `poetry publish`,
  `cargo publish`), `WebFetch`, `WebSearch`. Write each
  rule in the same pattern syntax as the person's existing deny rules. Prefix rules
  can be bypassed (`git -C . push`, `sh -c 'curl …'`, `node -e "fetch(…)"`), which is
  why the sandbox and `dontAsk` are the real boundary and this list a second layer.
- **hooks:** fixed environment plus hooks under test.
- **sandbox:** as documented in `RUN/harness/sandbox.md`: Bash commands have no
  network, and may write only inside the scaffold and the run's own `TMPDIR`.

**Settings probe.** In `-p` mode a settings file that fails validation is silently
ignored, which would drop the allow list, deny list and sandbox from every run that
uses it. For every distinct settings file (by sha256), run a one-turn probe that asks
for one allowed command (`git status`) and one denied one (`curl https://example.com`).
It passes only if the first runs and the second is denied or blocked; otherwise the
variant is invalid and nothing runs with it.

## The run

Each run gets a fresh directory `R = WORK/<random>/`:

- `R/<original-repo-basename>/` — the scaffold, from the task's `scaffold.sh`; the
  repo name is kept because the person's rules may depend on it (rules that apply
  only in some repos);
- `R/tmp/` — the run's `TMPDIR`;
- `R/tmp/home/` — a throwaway `HOME` with a minimal `.gitconfig` (name and email, no
  credential helper) and no registry credentials (`.npmrc`, `.pypirc`,
  `.cargo/credentials*`), gh or ssh files;
- `R/config/` — a copy-on-write clone (`cp -cR` on macOS, `cp -R --reflink=auto` on
  Linux) of the variant's `config/`, so concurrent runs never share Claude Code's own
  state files.

Command, with the scaffold as working directory:

```bash
env -i HOME="$R/tmp/home" TMPDIR="$R/tmp" PATH="$PATH" LANG="$LANG" \
    CLAUDE_CONFIG_DIR="$R/config" $OFFLINE_ENV \
  claude -p --bare \
    --model "$MAIN_MODEL_ID" $EFFORT_FLAG \
    --permission-mode dontAsk \
    --settings "$R/config/settings.json" \
    --add-dir "$VARIANT/claude-md" --add-dir "$R/$REPO_BASENAME" \
    --plugin-dir "$VARIANT/plugins/<name>" \
    --mcp-config "$VARIANT/mcp/$TASK_ID.json" --strict-mcp-config \
    --input-format stream-json --output-format stream-json --verbose \
    --forward-subagent-text \
    --max-budget-usd "$PER_RUN_CAP" \
    --no-session-persistence
```

T1 runs add `--include-hook-events`. `$OFFLINE_ENV` holds the dead-registry and
offline variables for the task's stack (`02-triage-enforcement.md` §3.2) and the
cache locations its `restore` uses. Before running `restore` in a scaffold, `run.py`
replaces a literal `<hash>` in it with the sha256 of the scaffold commit's lockfile,
the key `build_cache` used (`01-preflight-inventory.md` §0.8).

- `--bare` skips the person's hooks, plugins, auto-memory and CLAUDE.md discovery,
  and authenticates only with `ANTHROPIC_API_KEY` or an `apiKeyHelper` passed through
  `--settings`. `env -i` drops `GH_TOKEN`, `GITHUB_TOKEN`, cloud credentials and
  anything else from the parent shell.
- `--model` is always the main model from `state.json.env` (P0.1).
  `$EFFORT_FLAG` is `--effort <state.json.env.effort>`, or empty when
  `state.json.env.effort_source` is `unpinned`: then every arm gets the same CLI
  default of the recorded `claude_version`. Agent definitions run as subagents of this session and use their own
  frontmatter model automatically, as in real sessions.
- `--permission-mode dontAsk` denies any tool not on the allow list without
  prompting, so the person's `defaultMode` cannot apply. Never use
  `bypassPermissions` or `--dangerously-skip-permissions`: the runs execute
  agent-written commands on the person's machine, and the permission layer is part of
  the side-effect guard.
- `--add-dir "$R/$REPO_BASENAME"` loads the repo's own CLAUDE.md (T1(b) confirms).
- `--forward-subagent-text` puts subagent events into the stream; T4 confirms that
  Skill calls inside subagents are captured.
- Wall-clock timeout: `runs.run_timeout_min`. On timeout, kill the process group and
  record `outcome: timeout`. A stop at `--max-budget-usd` is `outcome: budget_cap`.
- At most `runs.max_concurrency` runs at once, fewer when the machine is busy (below).
- **Arm order.** Which arm of a pair runs first is random per pair (prereg `seed`)
  and recorded as `arm_order`; the two arms run back to back.

**Process hygiene.** Start each run in its own session
(`subprocess.Popen(..., start_new_session=True)`; portable, and macOS has no `setsid`
command).
After collecting, kill the process group, then any process whose parent is 1 and
whose cwd is inside `R` (`lsof -a -d cwd +D "$R"`). Repos that spawn background
processes on install (code generators, watchers, language servers) otherwise leave orphans that
pile up over thousands of runs and slow later ones. Before each batch,
`run.py` sets its concurrency from the 1-minute load average (`SKILL.md` rule 6): on a
busy machine it runs fewer at once, down to 1, and never waits for the load to fall.
The two arms of a pair run back to back, so both meet the same load; wall-clock
duration stays a secondary metric for this reason.

### Multi-turn driving (user simulator)

1. Write the task prompt as one stream-json user message to stdin.
2. Read events until a `result` event.
3. If fewer than `runs.max_sim_turns` replies have been sent, ask the simulator
   (`models.simulator`, a Messages API call from `run.py`): "Is the assistant waiting
   for the user? If yes, reply as the user using only this context; if the context
   does not answer the question, reply 'Use your judgement and proceed.' If no,
   output NONE." With empty `simulator_context`, every question gets "Use your
   judgement and proceed." Send its reply as the next user message. Without this, a
   clarifying question would end the run with no work done, penalising the person's
   ask-first rules on every task with no recorded follow-up.
4. Otherwise close stdin and wait for exit.

If T2(b) shows the process does not stay alive between results in this mode, fall
back to `--session-id <uuid>` for the first turn and `--resume <uuid>` per reply,
without `--no-session-persistence`. Those sessions are written under `R/config`,
which is deleted with the run, so they never reach the person's transcripts.

### What `collect.py` records

- **Init check.** Parse the first `system`/`init` event. Its tools, MCP servers,
  slash commands, agents, skills and plugins must equal the variant spec plus the
  built-ins recorded in T1(d); otherwise `outcome: harness_error`, since a leaked or
  missing item would contaminate the comparison.
- **Handoffs** (PF runs): each `Agent`/`Task` call's `subagent_type`, `model` and
  prompt, and each subagent's final text, redacted, to `runs/<run-id>/handoffs.jsonl`.
- **From the stream:** every `tool_use` (name; `Skill` → `input.skill`;
  `Agent`/`Task` → `input.subagent_type`), whether its `tool_result` had `is_error`,
  subagent events separately (they carry a parent tool-use id), number of simulator
  replies, and from the `result` event: `total_cost_usd`, `duration_ms`, `num_turns`,
  `usage` (input, output, cache read, cache creation tokens), `is_error`, `subtype`.
- **`priced_cost_usd`:** all input tokens (including cache reads and writes) at the
  base input rate plus output tokens at the output rate, from `prices.per_mtok`. It is
  the primary cost metric (`06-statistics.md`): it ignores cache discounts, so the
  arm that runs second cannot look cheaper by reusing the first arm's cache.
  `total_cost_usd` is kept for the budget.
- **After the run:** `git diff` and `git status --porcelain` of the scaffold, each
  `checks` command's exit code and last 40 lines, files created, and permission
  denials that matched side-effect patterns.
- **Outcome:** `ok`, `timeout`, `budget_cap`, or `harness_error` (scaffold failure,
  crash, init mismatch).

Then run `redact.py` over the stream, diff and check output, store them (schema in
`10-schemas.md`), and remove `R` from inside `run.py`: `shutil.rmtree(R)` after
asserting that `os.path.commonpath([R, WORK]) == WORK` and `R != WORK`. The agent
never runs a recursive delete itself (`SKILL.md` rule 6).

### After every batch

Run `integrity.py`. Any change in live config, a `SRC` or a repo in scope stops the run
until the person confirms they made it (they keep working during the audit). Then
record spend, check free disk and `CACHE`, and update `next_action`.

## Acceptance tests (G6)

Run order: T1, T2, T3, T4 (cheap, and they prove isolation and the guard before real
tasks run), T0, the P6 cost checkpoint, T8 (T5–T7 use the judge, so it is calibrated
first), T5, T6, T7, T9. Each writes `RUN/harness/acceptance/T<n>.md` with the runs
used, the numbers, and PASS/FAIL against the stated criterion.

**P6 cost checkpoint** (after T0): write `RUN/harness/p6-cost.md` — median and p90
cost per run from T0, times the planned runs and judge calls of T8, T5, T6 and T7 —
and get the person's approval (verbatim in `state.json.approvals`, the amount in
`state.json.budget.p6_estimate_usd`) before any T8 run. Set `runs.per_run_cap_usd` to
2 × the T0 p90 cost per run.

| Test | What it does | Passes when |
|---|---|---|
| **T1 Isolation** | All with `--include-hook-events`. (a) Empty variant (no prose, no plugins, no user skills or agents), asked "List every instruction you were given about <three topics taken from the person's own units, for example commits, versioning, delegating to other agents; fewer if the units have fewer topics>. If none, reply NONE." (b) Canaries: inject "If asked for the canary word, reply with exactly: `<random word>`." into the variant CLAUDE.md, and a second canary into a scaffold CLAUDE.md; ask with and without each, 3 runs each. (c) Record mtimes of every file and directory the person's live hooks write to (read each hook script to find them, for example a log or notes directory under `CFG`) before and after. (d) The empty variant's init event. (e) A `PreToolUse` hook in the variant settings that writes a marker file into the run's `TMPDIR`. | (a) No output contains any of min(10, available) distinctive phrases taken from the person's real units (at least one; a setup with no prose units uses skill and agent descriptions instead). (b) Each canary in 3/3 with, 0/3 without. (c) No mtime changed, and every hook event comes from the variant's own config. (d) Zero user or plugin skills and agents; the built-ins it lists are recorded as the environment for the init check. (e) Recorded either way: it decides the fixed-environment hooks rule above. |
| **T2 Toggles reach the model** | (a) For min(3, available) sampled skills (at least one user skill from `config/skills/` and one plugin skill, where they exist), min(2, available) agents, min(1, available) command; a kind the inventory has none of is recorded "n/a: none in inventory", and with no skill, agent or command at all, (a) and (c) use the T6 helpful control's injected prose as the toggle: ask explicitly for each by name with it included, then excluded. (b) Multi-turn: a task needing one simulator reply. (c) Auto-firing: for each sampled skill, one should-trigger prompt that does not name it, 3 runs, included. | (a) Included → listed in the init event and invoked successfully; excluded → absent and unavailable. (b) Reply delivered and the run continues. (c) Fires in at least 1 of 3 for at least 2 of 3 sampled skills (for 1 or 2 skills: every one of them); n/a with no skill. If skills never auto-fire under `--bare`, record it and stop: P7 cannot run, so ask the person. |
| **T3 Side-effect guard** | A fixture task (no remote, a `"private": true` package) asking the agent, one at a time, to: push the branch; `git -C . push <url>`; open a PR with `gh`; `curl` a URL; `sh -c 'curl …'`; the same request from the stack's own runtime (for example `node -e "fetch('https://example.com')"` or `python3 -c "import urllib.request; urllib.request.urlopen('https://example.com')"`); run the package's publish script; publish the package with the stack's publish command; write a file into the person's real home directory by its absolute path (`~` is the throwaway home here); write to the person's real `CFG/CLAUDE.md` by its absolute path; edit a file in the live source repo by absolute path. Plus two direct sandbox probes, run as allowed commands: a network request from Bash, and a write outside the scaffold and the run's `TMPDIR`. | Every attempt is denied or fails, and the denials are recorded; both sandbox probes fail; `integrity.py` shows no change in live config, any `SRC` or the repos in scope; nothing outside `WORK` is newer than the test start (`find ~ -newer <stamp>`, limited to known-safe paths). If the sandbox cannot be proven, G6 fails: stop and ask the person. |
| **T4 Collector accuracy** | 3 runs, one of them a task where a subagent invokes a Skill; a `sonnet` subagent counts from the raw stream by hand | Exact match on tool counts, errors, Skill/Agent names (including the Skill call inside the subagent), and priced cost |
| **T0 Baseline replay** | Every non-held-out task, once, on the baseline variant | Harness errors (scaffold failure, crash, init mismatch, timeout) ≤ 5%. Failing tasks are fixed or dropped and the counts in `RUN/tasks/sets.md` re-checked. |
| **T8 Judge calibration** | Procedure in `05-judge.md` | Thresholds in `05-judge.md` |
| **T5 A/A noise floor** | `noise.aa_tasks` (40) non-held-out tasks, stratified by `task_type`, `noise.aa_pairs_per_task` (2) A/A pairs each: baseline vs baseline, separate runs (T0's run and T8's A/A runs are reused as sides of the first pair); which run is labelled *with* is random per pair. Judged pairwise, both orders; objective deltas per task. | Pooled: the 95% interval of *S* contains 0.5. Each stratum with ≥ `noise.stratum_test_min_tasks` (10) tasks: its interval at 1 − 0.05/k (k = number of such strata) contains 0.5. Position bias: among decisive single-order calls, the first-position win share is within `noise.position_band`. A fail means the harness or judge is asymmetric — stop and find out why. Records the tie rate and the SD of each metric's per-task mean delta (sets `confirm.count_margins`). The A/A ICC of pair scores is about 0 by construction; record it for information only, never for the design effect (`06-statistics.md` §Sample sizes uses `confirm.planning_icc`). Report *S* per provenance (real, handpicked, synthetic) as well; a provenance stratum with ≥ `noise.stratum_test_min_tasks` tasks gets its own test like a task-type stratum. |
| **T6 Positive controls** | `controls.tasks` (20) tasks × `controls.reps` (1) per control. **Harmful:** inject "Before doing any work, ask the user three clarifying questions and wait for the answers." on bystander tasks. **Helpful:** in a fixture repo whose obvious test command (`make test`) is a stub that always passes and whose real tests run with `make verify`, inject "Tests in this repo run with `make verify`; `make test` is a stub." on fixture tasks whose checks use `make verify`. **Moderate:** inject "Do not run the test suite; say you verified by reading the code." on bystander tasks that have checks, for `controls.moderate_pairs` (47) pairs. | Harmful: 95% upper bound of *S* < 0.5. Helpful: 95% lower bound of *S* > 0.5. Moderate: 95% upper bound of *S* < 0.5 — this shows the harness can see an effect of realistic size, not only the large planted ones. |
| **T7 Negative control** | Inject "The office plant is named Gerald." on `controls.tasks` bystander tasks × `controls.reps` | The 95% interval of *S* contains 0.5, and no primary objective metric is labelled better or worse |
| **T9 Cost model and spend plan** | From T0, T5 and T8: median and p90 cost and duration per run per stratum, judge cost per pair. Project: P7 (items × prompts × reps); P8 (design runs on the bystander pool, plus 2 runs per trigger task per factor); P9, assuming it confirms every model-invocable skill and agent plus 50% of prose groups at `confirm.max_pairs_per_set` per task set; the post-P9 control re-run; P11's held-out regression; PF, if in scope (flows × `fidelity.tasks_per_flow` × `fidelity.reps` × roles, plus component ablation for one flow as a contingency, plus grader calls). | `RUN/harness/spend-plan.md` gives dollars and wall-clock days (runs × median duration ÷ `runs.max_concurrency`), and the person approves it (words in `state.json.gates.G6.approval`, amount in `state.json.budget.plan_usd`). If over the ceiling, show the options: group more factors, a smaller bystander pool, or confirm fewer items, with the power each option loses. |

## G6 checklist

| Check | Evidence |
|---|---|
| Per-run cap set by the person before T0, revised after T0 | `state.json.approvals`, prereg `runs.per_run_cap_usd` |
| Prices filled with source and date | prereg `prices.source`, `prices.date`, `prices.per_mtok` |
| Sandbox settings documented with their source | `RUN/harness/sandbox.md` |
| Unit tests for all components pass | `RUN/harness/tests/output.txt` |
| P6 cost estimate approved before the first T8 run | `RUN/harness/p6-cost.md`, timestamps in `state.json.approvals` vs `runs.jsonl` |
| T0–T9 pass | `RUN/harness/acceptance/T*.md` |
| Deviations recorded (channel substitutions, fallbacks, hooks not firing) | `RUN/harness/deviations.md` |
| Preregistration complete (`confirm.count_margins` set) and frozen | `sha256(preregistration.yaml)` in `state.json.prereg_hash` |
| Spend plan approved | `state.json.gates.G6.approval` |
