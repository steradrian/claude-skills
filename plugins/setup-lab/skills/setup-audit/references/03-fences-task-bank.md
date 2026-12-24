# P4 Fences and P5 Task bank

Every subagent in this file that reads transcripts, history or tool outputs runs as
`setup-lab:mined-reader` (`SKILL.md` rule 2). Every prompt, transcript excerpt or task
text you put in a subagent's brief goes through `secret_scan.py redact` first
(`SKILL.md` rule 3); the P0.1 scan says where the person's pasted secrets are.

In `partial` mode (`state.json.mode`), P4 and P5 cover only the named items; P5's
set sizes are unchanged, because P6 and P11 run in full.

## P4 Fences (why does each item exist?)

Chesterton's fence: before removing a rule, find out why it was put there. Every rule
was a correction to something that went wrong once. If you can find the prompt where
it went wrong, you can replay it without the rule and see whether it goes wrong again.
That replay is the most valuable test in this whole audit.

**Testable items:** units classed `BEHAVIOR`, `PROCEDURE`, `META`; `VISIBLE` and
`GUARD` prose as groups; every model-invocable skill and agent in the baseline.
Order the work by always-on tokens × (1 + uses over the window, P1.3), highest
first; units have no usage count of their own, so use 0 for them.

### 4.1 Find the origin

Try in this order and stop at the first that yields a concrete failure:

1. **The text itself.** A `Why:` line, a date, an incident (for example "filled the
   disk on <date>", "shipped an unintended release").
2. **Git history.** For an item that lives in a git repo (a `SRC`, a project's
   instruction file, or a `CFG` the person keeps under git):
   `GIT_OPTIONAL_LOCKS=0 git -C <repo> log -S '<distinctive phrase>' --format='%h %ad %s' -- <path>`
   finds the commit that added it; read the message and diff. The commit date bounds
   the transcript search.
3. **The session that wrote it.** For files outside git (often `CFG/CLAUDE.md`), search
   transcripts for `Edit`/`Write` tool calls whose `file_path` ends in the file name
   and whose new text contains the phrase. The user messages shortly before that edit
   usually describe the failure.
4. **Prompt history.** Search `CFG/history.jsonl` (`display`, `timestamp`,
   `project`) within 14 days before the introduction date for the topic's distinctive
   terms. Its `timestamp` is epoch milliseconds, so convert the date bounds first.

Record per item in `RUN/fence/fences.jsonl`: `origin` (`text|git|session|history|none`),
`ref` (commit, session id + line, or history timestamp), `date`, `failure` (one
sentence: what went wrong), `fence_prompts` (references to the real prompts, not
copies — the copies are made, redacted, in P5), `confidence` (`high|medium|low|none`),
`should_not_affect` (one sentence: the kinds of task this item should make no
difference to — this seeds the bystander check), and `applies_to_all` with
`applies_to_all_reason`.

`applies_to_all: true` marks an item meant to shape every task — communication style,
`VISIBLE` groups, general `META` — so that no task is a bystander for it. Its trigger
set is then the P9 confirmation bystander sample (`06-statistics.md` §Planned n).

### 4.2 When there is no origin

Have a `setup-lab:mined-reader` subagent with `model: opus` (it reads real prompts as
style examples) write synthetic trigger prompts: tasks where, if the item matters at
all, the outcome should differ with and without it. Rules:

- Write them as the person would (their tone, their repos, their kinds of task —
  give the subagent up to 10 real prompts from history as style examples, each passed
  through `secret_scan.py redact` first; never a raw prompt).
- No prompt may mention the item, its wording, or its topic name.
- Mark each `synthetic: true`.

An item with no origin and no plausible synthetic prompt is listed for the person at
G4 as "no identifiable purpose". It is screened on bystander tasks only; the label is
information, not a verdict.

### G4 checklist

| Check | Evidence |
|---|---|
| Every testable item has a fence record | `fences.jsonl` count = testable item count |
| Every testable item except those on the no-identifiable-purpose list (screened on bystander tasks only) has ≥ `fences.trigger_prompts_min` (5) trigger prompts | same file |
| `applies_to_all` set, with a reason, for every testable item | same file |
| Synthetic share per item and overall reported; items above `fences.max_synthetic_share` noted | `RUN/fence/summary.md` |
| "No identifiable purpose" list shown to the person | `summary.md` + note in `log.md` |

---

## P5 Task bank

Goal: tasks that can be replayed in isolation, look like the person's real work, have
a reference outcome to judge against where one exists, and never touch the outside
world.

A person's transcripts rarely hold enough replayable tasks on their own. Transcripts
are kept for `cleanupPeriodDays` (often 30 days), most sessions may be automated, and
many real tasks depend on services, attachments or outward actions. A past run found
0–7 replayable tasks against the 96 the defaults need. So the bank is built from three
**provenances**, in this order of preference, and every task records which one it has:

| Provenance | Source | Reference outcome |
|---|---|---|
| `real` | Replayed from a transcript (5.1) | The person's commits, or their next turn as "user reaction" |
| `handpicked` | Chosen by the person from recent work (5.2) | Their commit, branch or PR if they name one; otherwise none |
| `synthetic` | Written in the person's style against snapshots of their repos and fixture repos (5.3) | None; the judge relies on the task, the checks and the rubric |

Synthetic tasks fill only what real and hand-picked tasks cannot. The synthetic share
is reported per set (5.8), verdicts are reported per provenance and recomputed without
synthetic tasks (`06-statistics.md` §Verdict), and a set whose synthetic share exceeds
`task_bank.max_synthetic_share` needs the person's approval.

### 5.1 Real tasks: extract candidates

From transcripts (`CFG/projects/**/*.jsonl`) in the window (P0.1), not from
`history.jsonl` alone — transcripts carry `cwd`, `gitBranch`, `version`, `timestamp`
and the tool calls that followed. Skip automated sessions
(`RUN/preflight/automated-sessions.json`). A session started in a workspace folder
belongs to the repo in its `repo` field (`RUN/preflight/sessions.jsonl`), not to its
`cwd`. A prompt that appears in two files with the same message `uuid` is one prompt.

**First-message tasks.** For each session, take the first typed message, using the
rule in P0.1 step 6 (kept `promptSource` values, plus desktop-app messages with
`promptSource: sdk` and `origin.kind: human`; for older transcripts, string
content with no `<command-name>`, `<local-command-stdout>` or
`<local-command-caveat>` tag and `isMeta` not true). Document the kept values in
`RUN/tasks/extraction.md`. Exclude tool results, hook injections, command expansions,
command output and system notices.

**Fence prompts later in a session.** A prompt that caused a failure is often turn N
> 1. Build its task prompt from a redacted summary of turns 1..N−1 (at most 200 words,
written by a `sonnet` mined-reader) followed by the turn-N text. Mark it
`fidelity: low`, `origin: fence-midsession`, and report the count at G5.

Exclude:

- sessions whose `cwd` starts with the harness's `WORK` root (P0.1 step 7; the
  harness's own runs);
- prompts that are only a slash command with no arguments;
- prompts shorter than 20 characters, or that depend on earlier conversation
  ("yes do it", "same for the other file") — except fence prompts built as above;
- prompts that reference attachments or pasted images not present in the transcript.

Record the funnel in `extraction.md`: sessions in the window, automated, no typed
first message, candidates.

### 5.2 Hand-picked tasks

Ask the person for `task_bank.handpicked_min` (10) to `task_bank.handpicked_max` (20)
tasks from their recent work: things they asked an agent to do, or would have. Tell
them it takes about 20–30 minutes and that these are the most faithful tasks in the
bank. To help them choose, show a list of their recent work without opening any
content: per repo in `config.repos`, their recent branches and commit
subjects over the window (`GIT_OPTIONAL_LOCKS=0 git log --author=<their git email>
--no-merges --since=<window start> --format='%h %ad %s'`). Ask for a spread across the
kinds of work they do.

For each task, record what they give you:

- the prompt, written as they would type it;
- the repo, and a commit or date to start from;
- optionally, a commit, branch or PR that shows a good outcome (the reference);
- optionally, the answers they would give if the agent asked questions
  (`simulator_context`).

Mark each `provenance: handpicked`, `origin: handpicked`. If the person declines or
gives fewer than `task_bank.handpicked_min`, record their words in
`state.json.approvals` and continue; 5.8 then needs more synthetic tasks.

### 5.3 Synthetic tasks

Have a `setup-lab:mined-reader` subagent with `model: opus` write them (it reads real
prompts as style examples, so it runs read-only and returns the tasks as records; you
write them under `RUN/tasks/`). Give it:

- up to 20 typed prompts from the window as style examples, redacted (transcripts and
  `history.jsonl`, which often reaches further back; automated sessions excluded);
- the task-type distribution to match: the 5.4 classification of real candidates and
  hand-picked tasks, plus `history.jsonl` prompts over the window classified by the
  same rubric;
- for each repo in `config.repos`, a **snapshot**: a recent commit on its default
  branch (the task's `start_commit`), its file tree to depth 3 (excluding dependency
  and build directories such as `node_modules`, `.venv`, `target`, `vendor`), its
  `config.repos.<id>.checks`, and its last 30 commit subjects;
- the fixture repos (5.6), for situations the person's repos do not contain.

Rules for each synthetic task:

- It reads like the person's own prompts: their tone, length and vocabulary.
- It asks for a concrete change or answer that can be attempted from the prompt and
  the snapshot alone, with no outward action and no external service.
- It never mentions a setup item, an item's wording or its topic name (as in P4.2).
- Across all synthetic tasks, task types follow the distribution above, with the
  stratum floor from 5.8.
- It is marked `provenance: synthetic`, `synthetic: true`, `origin: synthetic`,
  `reference_kind: none`.

Validate before use:

1. A script checks that no synthetic prompt contains an inventory item name or an
   8-word run from any unit; hits are rewritten or dropped.
2. **Realism review.** Draw `task_bank.synthetic_review` (12) synthetic tasks at
   random (prereg `seed`) and mix in up to 6 real or hand-picked prompts, unlabelled
   and shuffled. Ask the person, per prompt: "Would you plausibly ask an agent this,
   in these words? yes / no, and why not." Write `RUN/tasks/synthetic-review.md`. The
   share of reviewed synthetic tasks they call plausible must be at least
   `task_bank.min_synthetic_plausible` (0.8). If it is lower, revise the generator's
   brief once from their reasons, regenerate every synthetic task, and review a fresh
   sample. A second failure is a stop condition.

### 5.4 Classify

`haiku` mined-reader classifier with a rubric, `sonnet` spot-check on 10%
(disagreement > 15% → revise the rubric and re-run). It runs over real candidates and
also confirms the task type of hand-picked and synthetic tasks. Per task:

- `task_type`: `bugfix | feature | refactor | review | pr-comments | tests | docs-ticket-pr |
  content-generation | audit | question | config-ops | design-ui`
- `self_contained`: can it be attempted from the prompt plus the repo alone?
- `external_deps`: for real tasks, from tool calls made before the person's second
  typed turn — `mcp__*` names, `WebFetch`, `WebSearch`, browser tools, and `gh` or
  `curl` run through Bash. Whole-session dependencies overstate what the first turn
  needed (in a past run, every long session used `gh` somewhere). A `gh` or `curl`
  Bash call counts only if the first answer depended on its output; such tasks are
  dropped, because Bash calls cannot be mocked.
- `outward_intent`: the task's goal is an outward action (push, PR, PR comment
  replies, a post to a chat or docs connector, a publish)
- `repo`, `stack`

Drop `config-ops` tasks (they edit the person's live Claude Code config) and any
prompt that names a path outside its own repo. Tasks with `outward_intent: true`
cannot succeed under the side-effect guard, so both arms fail and they only add
noise: keep them out of the bystander pool and the held-out set, and report items
whose trigger tasks are all outward as "untestable in harness". Record every drop
with its reason in `RUN/tasks/drops.jsonl`.

### 5.5 Make it replayable

| Need | How |
|---|---|
| Repo state at the time | Real: `GIT_OPTIONAL_LOCKS=0 git -C <repo> rev-list -1 --before="<session start>" <gitBranch>`. If the branch is gone, try `--all` and mark `fidelity: low`. Hand-picked: the commit they gave, or the last commit before their date. Synthetic: the snapshot commit. Repo missing → drop. |
| Paths in the prompt | Rewrite absolute paths inside the task's repo (e.g. `~/<repo>/src/…`) to paths relative to the scaffold. |
| Reference outcome | Real: commits authored by the person (`--author`) without merges (`--no-merges`), on any branch whose first such commit falls between session start and session end + 2 h; work often happens on a branch created mid-session, and the session's own branch can pick up unrelated merges. Their combined diff is the reference. None → `reference_kind: transcript-only`: `reference.md` holds the person's next turn after the original answer (redacted), which the judge sees as "user reaction". Never use the original assistant's answer: it was produced with the full original config — the *with* arm — and would favour it. If there was no next turn, the judge gets no reference. Hand-picked: the diff of the commit, branch or PR they named, or none. Synthetic: none. |
| External services | If the original transcript contains the tool results, store them in `mocks.json` (tool name + input → recorded output) for the mock MCP server. If not, drop the task or replace the dependency with a fixture file. Tasks needing `WebSearch`/`WebFetch` are dropped. Tasks that depend on chat, docs, email or meeting connectors are dropped unless the person opts in, because their outputs hold third parties' personal data; if kept, people's names are masked. A real service is never called. |
| Follow-up turns | Real: if the person answered questions later in that session, store those user turns (redacted) as `simulator_context`. Hand-picked: the answers they gave in 5.2. The user simulator answers only from this. |
| Checks | The repo's commands from `config.repos.<id>.checks` (P0.8), recorded under `checks`. Record whether they pass at the start commit. |
| Allowed commands | `allow`: the task's `checks` commands verbatim, plus the repo's own read-and-build commands found in P0.8 whose body contains no publish, release, deploy, push or real-database migration (for example `<pm> run <script>` for package scripts, `make <target>`). These join the harness allow list for this task (`04-harness.md` §Settings). |

Each task gets `RUN/tasks/<task-id>/` with `task.yaml` (schema in `10-schemas.md`),
`scaffold.sh`, `reference.diff` (or `reference.md`), optional `mocks.json`.

`scaffold.sh` must, given a target directory (`WORK/<random>/<original-repo-basename>/`):

1. `git clone --local --no-checkout <repo> <dest>`, `git -C <dest> checkout <sha>`;
2. `git -C <dest> remote remove origin` (no remote → no push target);
3. restore dependencies without the network, with `config.repos.<id>.restore`
   (P0.8): a copy-on-write clone (`cp -cR` on macOS, `cp -R --reflink=auto` on Linux)
   of a cached install keyed by lockfile hash under `CACHE/deps/`, built once per
   lockfile; or, for installs that are not relocatable, an offline install from the
   package manager's download cache kept under `CACHE`. `CACHE` is built outside any
   test run, only from registries the repo already uses, and only if
   `config.downloads.dependencies` allows it;
4. exit non-zero on any failure.

Scaffolds are removed by `run.py` right after the run is collected, with
`shutil.rmtree` after asserting the path is inside `WORK` (`04-harness.md`); the agent
never runs a recursive delete (`SKILL.md` rule 6). When `config.repos.<id>.restore`
is `none`, step 3 is skipped.

`CACHE` is `config.paths.cache`, not `WORK`: the OS may purge `$TMPDIR` (macOS:
files left unused for about 3 days), and the cache must last the whole audit. It is
keyed by lockfile hash only, so later runs reuse it. Check it exists before every batch and rebuild what is missing.

Clones contain tracked files only, so untracked `.env` files never enter a scaffold,
but tracked `.env*` files do (for example `.env.example`). Scan every tracked `.env*`
file and any other tracked file that looks like it holds a secret with `secret_scan.py`;
drop the task if a value that is not an obvious example is found, and tell the person.

### 5.6 Fixture repos

Synthetic tasks and synthetic trigger prompts need a repo where the item can matter.
Build small fixture repos under `RUN/fixtures/<name>/`, each shaped by the items it
serves: a repo with a release or versioning file for a versioning rule, a repo whose
docs name a service the code never references for a `FACT`, a repo with a failing
check for a verification rule. Write each in the stack of the person's own repos
(`config.repos.<id>.stack`), or in a language-neutral form (shell and a `Makefile`)
when the item does not depend on the stack. Keep them minimal, need no dependency
download, and commit them in their own local git so scaffolds can clone them the same
way.

### 5.7 Redact

The scanner ships as `scripts/secret_scan.py` (P0.1 copied it to `RUN/harness/`);
`RUN/harness/redact.py` wraps its `find` and `redact_text`, and the harness reuses it
on every stream, diff and check output before storing or judging (`04-harness.md`).
Run it over every `task.yaml`, prompt, `mocks.json`, `simulator_context` and reference:

- `secret_scan.py`: private key blocks, Anthropic, OpenAI, GitHub, AWS and Slack
  tokens, JWTs, `*_KEY=`/`*_TOKEN=`-style lines with long values, connection strings
  with credentials, and long high-entropy strings as a fallback. If `gitleaks` is
  installed, also run `gitleaks detect --no-git --source <dir>` and redact its hits.
- Replace hits with `[REDACTED]`; mask emails (`secret_scan.py` does), phone numbers
  and third parties' names.
- Re-scan after redaction. G5 requires zero findings on the second scan.

### 5.8 Build the sets

| Set | Contents | Size |
|---|---|---|
| Trigger set (per item) | Each real fence prompt becomes its own task (first-message or fence-midsession); synthetic prompts map to a fitting repo snapshot or fixture | ≥ `fences.trigger_prompts_min` per item now; topped up in P9 (`06-statistics.md` §Planned n) |
| Bystander pool | Replayable, non-outward, non-held-out tasks of any provenance, sampled in proportion to how often each `task_type` occurred in the window, with a floor per type | ≥ `task_bank.bystander_min` (48); ≥ `task_bank.stratum_min` (4) per type that occurred at least 10 times |
| Held-out set | `task_bank.heldout_tasks` (48) tasks drawn at random (prereg `seed`) from replayable, non-outward tasks, stratified by task type and by provenance like the pool | Absolute count, frozen before any variant runs |

Split real and hand-picked tasks between the held-out set and the pool in proportion
to the two sets' sizes, so that both have about the same synthetic share; a held-out
set of mostly synthetic tasks next to a mostly real pool, or the reverse, would make
P11 and P9 answer different questions.

**Tasks needed.** Before freezing, write in `RUN/tasks/sets.md` a table of
replayable, non-outward tasks needed against available, with available split by
provenance (real, hand-picked, synthetic) and the synthetic share per set:

- held-out: `task_bank.heldout_tasks` (48); × `regression.heldout_reps` (2) = 96
  pairs, which covers the 88 the non-inferiority check needs at
  `regression.delta_ni` (`06-statistics.md`);
- non-held-out bystander pool: the largest of `task_bank.bystander_min`,
  `confirm.confirm_bystander_tasks`, `noise.aa_tasks` and `controls.tasks` — 48 with
  the defaults. It supplies the P8 screen, every P9 bystander sample, the T5 A/A
  pairs and the T6/T7 controls;
- per stratum: `task_bank.stratum_min` in the pool;
- T8 pilot: three items (one prose group, one skill, one agent) with at least
  `fences.trigger_prompts_min` trigger tasks each;
- total: held-out + pool (96 with the defaults).

**When the bank is short.** Stop and ask the person if any of these holds:

- a count above is unmet after real, hand-picked and synthetic tasks;
- the synthetic share of the held-out set or of the pool is above
  `task_bank.max_synthetic_share` (0.8);
- the realism review (5.3) failed twice.

Options to offer, each with what it costs: more hand-picked tasks; accepting the
higher synthetic share, labelled in the report; the gross-regression fallback
(`regression.fallback_heldout_tasks` (25) held-out tasks at
`regression.fallback_delta_ni` (0.20), labelled as such in the report); or a smaller
confirmation bystander sample with the power it loses. Record the choice in
`state.json.approvals` and the prereg before G6. If the window was short (P0.1),
remind them of the retention option in P0.6 for future audits.

Freeze the held-out set: write its task IDs and each task directory's hash to
`RUN/tasks/heldout.lock` and record `sha256(heldout.lock)` in `state.json.heldout_hash`.
Held-out tasks are used only in P11 and by the loop's held-out check, never in P6–P9
and never shown to the loop's proposer.

### G5 checklist

| Check | Evidence |
|---|---|
| Extraction rules documented, including kept `promptSource` values, the fallback for older transcripts, the automated-session exclusion and the funnel | `extraction.md` |
| Hand-picked tasks recorded (between `task_bank.handpicked_min` and `task_bank.handpicked_max`), or the person's reason for fewer | `RUN/tasks/*/task.yaml`, `state.json.approvals` |
| Synthetic tasks name no item and quote no unit; realism review at least `task_bank.min_synthetic_plausible` | `RUN/tasks/synthetic-check.txt`, `synthetic-review.md` |
| Classification spot-check disagreement ≤ 15% | `classification-spotcheck.md` |
| Every task's scaffold builds in a clean `WORK` dir, and its checks execute (pass or fail recorded) | `RUN/tasks/scaffold-check.jsonl` |
| Every external dependency mocked, or the task dropped; chat, docs, email and meeting connector tasks only with the person's opt-in | `task.yaml` fields, `drops.jsonl` |
| `config-ops` and outside-path prompts dropped; outward tasks kept out of the pool and held-out set | `drops.jsonl`, `sets.md` |
| Redaction second scan: zero findings | `RUN/tasks/redaction-rescan.txt` |
| Tasks needed vs available, split by provenance: every count met and each set's synthetic share ≤ `task_bank.max_synthetic_share`, or the person approved a fallback | `sets.md`, `state.json.approvals` |
| Fence-midsession task count reported | `sets.md` |
| Held-out frozen, hash in `state.json` | `heldout.lock`, `state.json.heldout_hash` |
