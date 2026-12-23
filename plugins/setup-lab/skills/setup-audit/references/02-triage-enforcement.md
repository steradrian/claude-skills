# P2 Triage and P3 Enforcement

## P2 Triage

Goal: split prose into testable units, classify every unit, fix what needs no
experiment (duplicates, stale references, double-firing hooks) with the person's
approval, and freeze the post-hygiene **baseline** that every later experiment is
measured against.

### 2.1 Built-in audits (input, not verdicts)

- Ask the person to run `/doctor` in an interactive session started in a folder
  under `~` (so user-level files and any instruction file loaded from the home
  directory load) and tell you whether it lists a `prompt-audit` option. You cannot
  tell from the version number. If it does, ask them to run `/doctor prompt-audit`
  there and save its output to `RUN/triage/prompt-audit.md`; it flags lines written
  for older models, and contradictions. If it does not, skip it and note that in
  `log.md`.
- Optional: the Stats tab's skill usage and context cost view (formerly
  `/skill-doctor`). P1 already computed usage from transcripts; use this only to
  cross-check. If it is unavailable, skip it and note that in `log.md`.

Treat these findings as leads. A line they flag still goes through classification
and, if testable, through the experiment.

### 2.2 Split prose into units

A **unit** is the smallest span with one intent that could be deleted without breaking
the sentences around it: usually one bullet, one table row, or one short paragraph.
Split a bullet or paragraph at a sentence boundary when its sentences have different
intents ("I write Python and Go. Keep answers short." is two units: a `VISIBLE` or
`FACT` sentence and a `BEHAVIOR` sentence).
A numbered or bulleted list under one heading whose items form ordered steps is one
unit, because it can only be deleted as a whole; otherwise no single step could ever
meet the `PROCEDURE` rubric. Headings, table header rows, table separator rows and
horizontal rules are structure, not units. A `Why:` paragraph belongs to the unit it
explains. An `@path` import line is structure too: the imported file is its own
document with its own units (P1.1), so two consecutive import lines are not merged
into a unit. A fenced code block joins the paragraph just before it only when that
paragraph introduces it: it ends in `:`, or it is a plain paragraph (no list marker)
directly above the fence with no blank line between. Otherwise the fence is a unit of
its own; a fence after a bullet such as `- Run pnpm test before every commit.` does
not join that bullet, so ablating the bullet does not also remove an unrelated
example. A lead-in sentence that ends in a colon and introduces a list ("When
working in these domains, reference the skill:") is structure, like a heading: it
stays in every variant, and the items under it are units. Attaching it to the first
item would delete the sentence that gives the other items their meaning whenever that
item is ablated. When the whole list is one unit (ordered steps, above), the lead-in
belongs to that unit.

Split every prose document in the inventory: user files and the files they import or
reference, shared or copied files that Claude Code loads, parent files, and project
files of the repos in scope, nested and imported files included (their `doc:…` IDs
come from P1.1). A copy Claude Code does not load (`loaded_by_claude: false`) is not
split; it only takes part in the duplicate-document check. For each unit record (`RUN/triage/units.jsonl`): `id` (`u:<doc-slug>#<nnn>`),
`doc`, `section_path` (e.g. `Git rules > Keep scratch notes out of commits`),
`lines`, `text`, `tokens` (chars ÷ 4), `has_absolute`, `has_why` (the unit states a
reason). `has_absolute` is true when the unit matches
`\b(NEVER|ALWAYS|MUST|MANDATORY|CRITICAL|IMPORTANT)\b`, or has another all-caps
word of 4+ letters that is outside backticks and not an acronym or identifier
(`HTTP`, `HTTPS`, `JSON`, `YAML`, `HTML`, `UUID`, `TODO`, `README`, `CHANGELOG`,
`SKILL`, `AGENTS`, `CLAUDE`, an environment variable name, or any word that also
appears in the repo or settings as a name).

**Validation (blocking):** a script reassembles the document from headings + units
in order and diffs it against the original, ignoring whitespace. Any non-whitespace
difference means text was dropped or duplicated; fix the split before continuing.

### 2.3 Classify

Classes are defined in `SKILL.md`. Only prose units are classified. Skills, agents
and commands (user, project and plugin) already have their class (`SKILL`, `AGENT`, `COMMAND`); they go only
through the duplicate and stale checks in 2.5.

With fewer than 10 units, run one `sonnet` classifier and show the person its whole
table at G2 to confirm or correct (their words go in `state.json.approvals`, topic
`classification`); κ, the second classifier and the adjudicator add nothing at that
size. Otherwise run two independent `sonnet` classifier subagents over all units. Units come from the
person's own instruction files, not mined content, so these are ordinary subagents:
each writes its records to `RUN/triage/classification-{a,b}.jsonl` itself and hands
back counts only (an exception to the hand-back rule in `SKILL.md` rule 10). Each
gets:

- the class table and the rubric below,
- the unit text and its section path,
- a short **repo facts** sheet you prepare: for each repo in `config.repos`
  (P0.2; for user-level documents these are the person's most-used repos), the
  stack from `config.repos.<id>.stack` and the conventions that are visible in code
  (from manifests such as `package.json`, `pyproject.toml`, `go.mod` or
  `Cargo.toml`, lockfiles, configs, directory layout).

Rubric:

| Class | Decide it when | Required evidence |
|---|---|---|
| `VISIBLE` | Claude would learn this from the repo in normal work | A file path that shows it. No path → not `VISIBLE`. |
| `FACT` | True, useful, and not discoverable from any repo file | What it refers to (service, person-role, location) |
| `GUARD` | Prevents an action that cannot be undone or leaves the machine | The action and why it cannot be taken back. A local, reversible action is not a `GUARD`: "don't commit anything for me", "don't create branches" and "don't stage files" are `BEHAVIOR` unless the person says otherwise (a push, publish, deletion or version bump is a `GUARD`) |
| `BEHAVIOR` | Changes how the agent works on any task | — |
| `PROCEDURE` | Three or more ordered steps for a specific kind of task | The task kind |
| `META` | About instructions, routing, delegation, or what to do when unsure | — |
| `DUPLICATE` / `STALE` | Same intent as another unit/item, or refers to something that no longer exists | The other unit ID, or the missing thing |

Each classifier records `{id, class, reason, evidence}`. With fewer than 20 units in
the documents that are not ≥ 90% duplicates, κ is too unstable to use (one
disagreement moves it by about 0.25 at 5 units): skip it, write
`kappa: n/a (n<20)` to `kappa.txt`, and send every disagreement to the adjudicator.
Otherwise compute agreement (Cohen's κ over classes) twice: over all units, and over
units of documents that are not
≥ 90% duplicates of another in-scope document. A duplicated document's units are
trivially `DUPLICATE` and inflate κ (in a past run, 0.956 overall against 0.923
without them). Report both; the thresholds below apply to the second. Then:

- κ ≥ 0.7: send only disagreements to an `opus` adjudicator with both reasons.
- κ < 0.7: the rubric is ambiguous for this setup. Revise the rubric once with
  examples from the disagreements, re-run both classifiers, recompute. If κ is now
  ≥ 0.6, adjudicate the disagreements; if it is still below 0.6, every disagreement
  goes to the person at G2.
- Anything the adjudicator marks uncertain goes to the person at G2.

### 2.4 Group units into factors

Experiments toggle **factors**, not single lines, at the screening stage. Group units
so that:

- each group has one topic (e.g. "git and commit rules", "review routing",
  "verification habits", "communication style");
- units with the same intent in different places are in the same group (otherwise
  each hides the other: removing one alone shows no effect);
- all `VISIBLE` units form one group per document;
- `GUARD` prose forms its own group (tested in P8 only after enforcement exists);
- a group has at most 8 units or at most 600 tokens, whichever allows more units;
- the number of groups fits the P8 design: prose groups plus the skill and agent
  factors (model-invocable skills and agents, grouped by domain as P8 would) must
  stay within H32 (31 factors; `screen.design`, `06-statistics.md`). Aim for at most
  15 prose groups. If more remain, merge groups by topic until the total fits, and say
  at G2 which merges you made and why. Splitting a topic only to meet the unit limit
  breaks the same-intent rule above; prefer a larger group.

Write `RUN/triage/groups.json`: `{group_id, title, unit_ids, class_mix, tokens}`.

### 2.5 Hygiene findings (no experiment needed)

Produce `RUN/triage/hygiene.md`, one row per finding with the **exact** proposed
change (a diff or a precise instruction):

| Finding type | How to detect |
|---|---|
| Duplicate document | Normalise both files: strip whitespace, compare lowercased, and map tool names case-insensitively (for a `CLAUDE.md` and a copy kept for another tool, that tool's name ↔ `claude` and its config directory ↔ `.claude`, whole words only, so that substitution cannot mangle a name that merely contains it). Then diff. Report the share of identical lines and every differing line. If one file is `shared` with another tool (`config.instructions.shared_files`, P0.2), report the overlap but propose no edit or deletion of it; offer only the P0.2 option. If it is a `copy`, propose changes to both files together. |
| Duplicate skill/agent across sources | From `collisions.md`. Recommend which copy survives, with the diff. |
| Double-firing hooks | Same script name or same purpose registered in user settings and a plugin. Show both registrations. |
| Orphaned hook | Hook registered in one place but deliberately removed elsewhere (check `SRC` git log for the removal commit) |
| Broken hook | Local check only; never run the hook. For every hook item and `statusLine.command`: take the command's first token that is a path (contains `/`, or starts with `~`, `$HOME`, `${HOME}`, `$CLAUDE_PROJECT_DIR`, `${CLAUDE_PROJECT_DIR}` or `${CLAUDE_PLUGIN_ROOT}`), after the interpreter if there is one (`python3 ~/.claude/hooks/guard.py` → `~/.claude/hooks/guard.py`). Expand `~` and `$HOME` to the person's home, `${CLAUDE_PLUGIN_ROOT}` to the plugin's `installPath`, and, for a project hook, `$CLAUDE_PROJECT_DIR` to the repo root. Resolve a relative path (`./scripts/block-migrations.sh`) against the repo root for a project hook and against the person's home for a user hook — never against your own working directory. If that file does not exist, the hook is broken: it fails on every event it is registered for. Propose removing the registration, or ask where the script went. A command with no path token (`ruff`, `npx prettier`) is not checked. |
| Stale reference | Checked by a script over every unit, skill, agent and command (user, project and plugin). Classify each token by the first rule that matches, in this order: (0) an MCP tool name `mcp__<server>__<tool>`: resolve `<server>` against the `mcp:` items and connectors in the inventory (a hyphen and an underscore count as the same); a match is not a miss, and the tool part is not checked; (1) an `@path` import: the `broken` list in `instruction-files.json` (0.2) — each is a miss; (2) `/name` at the start of a token with no second `/` (a slash command, not a path): check against skills and commands, and never against the filesystem; (3) a path starting with `~/` or `/` that contains a second `/`: check on disk; (4) a backticked token matching `^[a-z0-9][a-z0-9:_-]*$` (no spaces, dots or slashes) with the shape of an agent or skill name, with or without a plugin prefix: check against the inventory, then against the built-in agents in `RUN/preflight/agent-names.txt` (`general-purpose`, `Explore`, `Plan`, …) and the built-in slash commands (P1.3); a built-in is not a miss. Ignore `<placeholders>`, glob patterns, date patterns such as `YYYY`, and tokens ending in `:` (Tailwind variants such as `dark:` or `md:`). A backticked token that matches nothing in the inventory may be a command or a word, not a name: list it as "unresolved", separate from misses that look like names (they contain `-` or `:`). Also flag a **scope mismatch**: a reference in a user-level file that resolves only to a project item (an agent that exists in one repo only), because it fails in every other repo. |
| Contradiction | Across **all** instruction text, not only within a topic group: every prose unit (user, imported, parent, project, nested), the auto-memory files (split into units for this check only), and the text of skills, agents and **commands** (user, project and plugin; a command such as `/fix-bugs` holds a fix flow's brief), split into paragraphs. Build the candidate pairs with the shipped script, not by hand: write the memory, skill, agent and command paragraphs to `RUN/triage/contradiction-extra.jsonl` (`{id, text}`; IDs `u:<item-id>#<nnn>`, such as `u:cmd:user:fix-bugs#002`, and `u:mem-<project-slug>-<file stem>#<nnn>`), then run `python3 -I "$RUN/harness/contradiction_pairs.py" --units "$RUN/triage/units.jsonl" --extra "$RUN/triage/contradiction-extra.jsonl" --flows "$RUN/preflight/flows.json" --out "$RUN/triage/contradiction-candidates.jsonl"`. It is a recall-first prefilter. It normalises text before matching (strips Markdown, backticks and quotes, splits camelCase and `4px`, case-folds, stems words), so `` `style` ``, "styles" and "Styling" are one term. It pairs units that share a subject group — package managers, styling, design values, spec fidelity, handoff (summarise, paraphrase, verbatim), components, commits and pushes, versions, tests, change scope, comments, types, delegation, communication — and crosses groups that commonly conflict when both units read as rules: delegation and handoff with design values and spec fidelity, styling and components with design values and spec fidelity, commits with versions. So "treat the design spec as a guideline" meets "match the Figma frame exactly", and an inline `style` with the exact Figma value meets "NEVER use inline styles". Its regression corpus (`scripts/tests/contradiction_corpus.json`) holds every pair the dry runs found; add any pair a run misses there, never patch a single word. It prints the pair count and the number of batches (40 pairs each): tell the person both before the opus pass, which runs on their plan. Send the pairs in batches to an `opus` subagent. For **every** candidate it writes one row to `RUN/triage/contradiction-review.jsonl`: `{a, b, conflict: true or false, fidelity_candidate: true or false}` (`fidelity_candidate` is required on every row the script marked `fidelity_relevant` and on every conflict). Each conflict also goes to `RUN/triage/contradictions.jsonl` (schema in `10-schemas.md`): both unit IDs, the subject, the conflict in one line, and `kind`: `rule-vs-rule` (two rules that cannot both be followed, such as "use pnpm" against "use bun" in one repo), `spec-vs-default` (a rule to follow a given spec exactly against a written default that a spec value can break, such as "copy Figma spacing exactly" against "tokens only, never a hex"; or "treat the spec as a guideline" against "implement designs exactly"), or `handoff-vs-rule` (a step of an in-scope flow's dispatcher that loses or bends the spec, against a rule: "summarise the important values" against "subagents must receive the exact values, not a summary" is the lossy handoff, cause C1 in `11-subagent-fidelity.md`). Set `fidelity_candidate: true` and `flow_types` on every `spec-vs-default` and `handoff-vs-rule` row, on any rule-vs-rule row a delegated subagent would see, and on any row with a unit from an in-scope flow (the script lists those flows in `flows`); PF uses them as planted conflicts and in its cause diagnostics (`11-subagent-fidelity.md` §Design tasks, §Fix tasks, §Cause diagnostics). G2 fails while any fidelity-relevant candidate lacks a `fidelity_candidate` decision. Contradictions need a decision from the person; do not resolve them yourself. |
| Duplicate MCP server | Two servers or connectors for the same service |
| Stale `FACT` | Each `FACT` unit's referent checked from local evidence only. Repos, paths and file names: check on disk and in git. Hosts, services, URLs and people: never resolve or contact them (no DNS lookup, ping or HTTP request); list them at G2 and ask the person whether each still exists. |
| Skill body over 500 lines | Note only; handled in P10 |

### G2 — present to the person, then apply

Write `RUN/triage/summary.md`: class counts, the groups, the hygiene table, the
contradictions (with the PF candidates marked), broken hooks, stale facts, uncertain
classifications. Ask for approval of the
hygiene list (item by item, or all with named exceptions) and a decision on each
contradiction. Record replies verbatim in `state.json.gates.G2.approval`, and each
contradiction's decision in its `decision` field.

Then apply only what was approved:

1. Confirm the P0 backup is intact (hash check).
2. For each file you will change, its live sha256 must equal the one in
   `RUN/backup/manifest.sha256` (for `CLAUDE_JSON`, which Claude Code rewrites
   constantly, compare the hash of its `mcpServers` value with
   `RUN/backup/claude-json-mcp.sha256`). Otherwise rebuild the change against the
   current file and ask again. The manifest covers every file the inventory holds:
   imports, references, parent files and memory files included (P0.3), and G1
   checks that every `doc` item is in it. If a file you are about to change is
   missing from it anyway, do not change it: back it up into `RUN/backup-g2/` with
   the P0.3 procedure, tell the person P0.3 missed it, and ask again.
3. Apply changes to `CFG`, to the files `CFG/CLAUDE.md` imports or references, to
   parent files, to memory files, and to instruction files from
   `config.instructions.shared_files` only if they are not `shared`, directly. A
   change to a file that has a `copy` (P0.2) is applied to the copy too, in the same
   step, when the person said the copy should follow.
   A project file that git tracks (`tracked` in `project-files.json`) is shared with
   everyone who uses that repo: write its change as a patch in
   `RUN/changes/<item-id>.patch` for the person to apply through their own PR, and do
   not edit the file. An untracked project file (such as `.claude/settings.local.json`)
   is applied directly, like `CFG`. Apply
   changes to a `SRC` in a worktree, never in the person's checkout, where switching
   branches would disturb their uncommitted work:
   `GIT_OPTIONAL_LOCKS=0 git -C "$SRC" worktree add "$LAB/worktrees/src-<sid>-<branch>" -b <branch>`,
   with the branch name the person gives you. Leave the changes uncommitted unless
   the person asks you to commit. Record the path and branch per source in
   `state.json.src_worktrees.<sid>`.
4. Re-run P1.1–1.2 for the touched items and update `items.jsonl`.
5. Write `RUN/baseline.json`: every item and unit in the post-hygiene config with its
   hash, and each `SRC` worktree's branch and HEAD. Record `sha256(baseline.json)` in
   `state.json.baseline_hash`. Every later variant is "baseline plus or minus
   something".

### G2 checklist

`scripts/gatecheck.py` implements these rows in order, one check each.

| Check | Evidence |
|---|---|
| Units reassemble to the source documents, recomputed: every non-structure line of each split document is in exactly one unit's line range, and the units on a range join to its text (whitespace ignored) | `units.jsonl`, the documents; `RUN/triage/reassembly.txt` is your own record |
| Classification complete: below 10 units, `classification-a.jsonl` covers every unit and the person confirmed the table (approvals topic `classification`, or the G2 approval); otherwise both classifiers cover every unit, `kappa.txt` is written (or `kappa: n/a (n<20)`), and every disagreement is adjudicated or, with κ < 0.6 after the revision, decided by the person; uncertain ones decided by the person | `classification-a.jsonl`; from 10 units also `classification-b.jsonl`, `adjudication.jsonl`, `kappa.txt` |
| Every `VISIBLE` cites an existing file path | the classification records |
| Groups written; each within 8 units or 600 tokens; prose groups plus skill and agent factors ≤ 31, with any merges explained | `groups.json`, `summary.md` |
| Contradictions searched across all instruction files, memory and skill, agent and command text: the stored candidates equal a fresh `contradiction_pairs.py` run; every candidate has a review row; every fidelity-relevant candidate and every conflict has a `fidelity_candidate` decision (true or false); `spec-vs-default` and `handoff-vs-rule` rows are PF candidates with `flow_types`; each conflict has the person's decision | `contradiction-extra.jsonl`, `contradiction-candidates.jsonl`, `contradiction-review.jsonl`, `contradictions.jsonl` |
| Hygiene approved, hashes matched before applying, applied, re-inventoried | approval in `state.json`, `hygiene.md`, `hygiene-applied.md` |
| Baseline frozen | `baseline.json`, hash in `state.json` |
| Before P3 (its tests are the first headless runs): API key present at its recorded source, and its organization named and approved in the person's words. Needed here when `config.api_key.source` was `deferred` at G0; otherwise re-checked. In `triage-only` mode with no key, the person's words that deny rules go untested instead (approvals topic `deny-untested`; hooks are still tested offline) | `RUN/preflight/tools.txt` (`api_key: present`), `config.api_key.source`, `config.api_key.ref`, `config.api_key.org`, `config.api_key.org_approved` |

---

## P3 Enforcement

Goal: anything that prevents an irreversible action is enforced by Claude Code
itself, not by a sentence the model may or may not follow. A deny rule or hook
is checked before the action runs; a sentence is not.

### 3.1 Choose a mechanism per `GUARD` unit

Prefer the first that can express the rule:

| Mechanism | Fits | Example |
|---|---|---|
| Permission deny rule (`settings.json.permissions.deny`) | A specific command or tool pattern | Force push is already enforced this way |
| `PreToolUse` hook that exits with code 2 and a reason on stderr | A pattern that needs inspecting arguments or file content | Block `git add` of a directory the person keeps for scratch notes; block a version bump above what the person allows in a release file |
| Global gitignore (`core.excludesFile`) | Files that should never be staged in any repo | Scratch notes — but note it also hides them from `git status` and does not affect files already tracked; state this tradeoff to the person |
| Repo pre-commit hook or CI check | A rule that belongs to one repo, and should hold for humans too | A versioning policy for one repo |
| Lint rule | A code convention | — |

Existing enforcement (current hooks and deny rules) is inventoried as items; map each
`GUARD` unit to existing enforcement where it already exists.

Hook design rules: fast (well under a second); matches narrowly; on its own parse
errors it allows the action and writes a warning to stderr (a buggy guard that blocks
everything stops all work), except where the person explicitly wants fail-closed.

### 3.2 Test every mechanism

For each, write `RUN/enforcement/<unit-id>/test.sh` that, in a scratch git repo made
with `mktemp -d "$WORK/enforce-<unit-id>.XXXXXX"` (left for the end-of-run cleanup;
`SKILL.md` rule 6), runs:

- **block tests** — the forbidden action is blocked, with a message that says why;
- **allow tests** — the closest legitimate action still works (for example, staging
  a file next to the blocked directory, or the version bump the rule allows).

Hooks are tested by invoking them with the JSON payload Claude Code sends
(`tool_name`, `tool_input`) on stdin and checking the exit code and stderr.

Deny rules are tested with a real `claude -p --bare --permission-mode dontAsk
--settings <file>` run that attempts the action (it needs the API key; in
`triage-only` mode without a key, list each deny rule as "proposed, untested" and let
the person decide whether to install it), so a rule that fails to match must
not be able to publish or push anywhere real. The test environment:

- a throwaway `HOME` under `WORK` with a minimal `.gitconfig` (name and email, no
  credential helper) and no `.npmrc`, gh or ssh files;
- a scratch package with `"private": true`;
- package registries pointed at a dead local port or switched off, for every stack in
  `config.repos` (`npm_config_registry=http://127.0.0.1:9`,
  `PIP_INDEX_URL=http://127.0.0.1:9`, `UV_INDEX_URL=http://127.0.0.1:9`,
  `GOPROXY=off`, `CARGO_NET_OFFLINE=true`);
- a local bare repo as the only remote;
- authentication through the `apiKeyHelper` from P0.4;
- test settings that allow the action's broader command, so that only the deny rule
  under test can block it (under `dontAsk`, anything not allowed is denied anyway,
  which would make the test pass for the wrong reason).

### 3.3 Prose after enforcement

Keep the `GUARD` prose units in the baseline for now and mark them `ENFORCED`. Whether
the prose still adds anything once the mechanism exists (e.g. fewer blocked attempts,
fewer tool errors) is a question for the P8 screen.

### G3 — install

Show the person each mechanism, its test output, and the tradeoffs noted. On approval
(verbatim in `state.json`): back up the files you will touch into `RUN/backup-g3/`
(P0.3 procedure with its `COPYFILE_DISABLE=1` tar line, verified), check their live sha256 against `baseline.json` (rule 1
in `SKILL.md`), install, then re-run every block and allow test against the live
install.

### G3 checklist

| Check | Evidence |
|---|---|
| Every `GUARD` unit has a mechanism or a recorded reason it cannot have one | `RUN/enforcement/index.md` |
| Block and allow tests pass before install, in the throwaway environment | `test-output-pre.txt` per unit |
| Person approved install | `state.json.gates.G3.approval` |
| Backup and hash check before install; tests pass after install | `backup-g3/`, `test-output-post.txt` |
| Units updated to `ENFORCED` and baseline re-hashed | `units.jsonl`, `baseline.json`, `state.json.baseline_hash` |
