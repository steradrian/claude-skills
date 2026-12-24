# Run layout and artifact schemas

All JSONL files: one JSON object per line, UTF-8, append-only unless stated.
Every script that writes an artifact validates required fields before writing.

## Run directory

```
RUN/                          LAB/runs/<run-id>/ (LAB defaults to CFG/setup-lab/)
  state.json                  phase/gate status, spend, approvals, next action (template)
  audit-config.yaml           snapshot of LAB/audit-config.yaml confirmed at G0; hash in state.json
  preregistration.yaml        thresholds and sizes; frozen at G6 (template)
  log.md                      append-only decisions and deviations, dated
  baseline.json               post-hygiene config: items, units, hashes, each SRC worktree branch/HEAD
  gates/G<n>.json             gatecheck.py output per gate (schema below); G0.draft.json is a
                              dry run on the unconfirmed config, never a pass
  backup/                     P0: files.txt, links.txt, manifest.sha256, config.tar.gz (mode 600),
                              claude-json-mcp.sha256, verify.txt, per SRC: src-<sid>-head.txt,
                              src-<sid>-uncommitted.patch, src-<sid>-untracked.tar.gz
                              (or src-none.txt)
  backup-g2/, backup-g3/, backup-p11/  backups before live changes, same layout
  preflight/                  tools.txt, model-mix.json, sessions.jsonl,
                              automated-sessions.json, prompt-sources-pending.json,
                              project-files.json, instruction-files.json, agent-names.txt,
                              repo-candidates.json, loaded-instructions.json,
                              flows.json, flow-credit.json, setup-shape.json,
                              secret-scan.json (counts and locations only, never values;
                              high-entropy hits per file in high_entropy_files, emails per
                              file in personal_locations; instruction_files_read true once
                              re-run after 0.2), secret-scan.json.cache.jsonl (finished
                              shards, so a scan can resume)
  inventory/                  items.jsonl, usage.json, usage-events.jsonl, usage-raw.txt,
                              usage-commands-raw.txt,
                              usage-spotcheck.md, token-costs.md, plugin-costs-*.jsonl,
                              plugin-details-*.txt (only with downloads.plugin_details),
                              version-mismatch-*.txt, drift-*.txt (P1.4, SRC only),
                              oddities.json, collisions.md, reconcile.txt,
                              feasibility.json, feasibility.md (1.6)
  triage/                     prompt-audit.md, units.jsonl, reassembly.txt,
                              classification-{a,b}.jsonl, adjudication.jsonl, kappa.txt,
                              groups.json, hygiene.md, contradiction-extra.jsonl,
                              contradiction-candidates.jsonl, contradiction-review.jsonl,
                              contradictions.jsonl,
                              hygiene-applied.md, summary.md
  enforcement/<unit-id>/      mechanism files, test.sh, test-output-{pre,post}.txt
  enforcement/index.md
  fence/                      fences.jsonl, summary.md
  fixtures/<name>/            small git repos for synthetic tasks
  tasks/<task-id>/            task.yaml, scaffold.sh, reference.diff|reference.md, mocks.json
  tasks/                      index.jsonl, extraction.md, classification-spotcheck.md,
                              synthetic-check.txt, synthetic-review.md,
                              scaffold-check.jsonl, drops.jsonl, redaction-rescan.txt,
                              sets.md, heldout.lock
  harness/                    *.py (the shipped scripts/*.py: gatecheck, analyze, sessions,
                              transcript_facts, secret_scan, instruction_files,
                              backup_files, backup_verify, plugin_costs,
                              feasibility, contradiction_pairs, scrub_summary; then redact.py,
                              integrity.py, …), tests/,
                              acceptance/T*.md, deviations.md, sandbox.md, p6-cost.md,
                              spend-plan.md
  variants/<variant-id>/      spec.json + config tree (04-harness.md)
  candidates/<slug>/          rewritten descriptions/units under test, eval.md
  runs/runs.jsonl             one row per run
  runs/integrity.jsonl        after-batch integrity checks
  runs/<run-id>/              stream.jsonl, diff.patch, checks.txt (redacted; kept after the
                              run directory is deleted)
  judge/                      split.json, labels.md, labels-human.jsonl, judgments.jsonl,
                              calibration.md
  results/                    trigger.md, p8-factors.json, design-check.txt, screen.md,
                              shortlist.json, confirm-plan.json, verdicts.jsonl,
                              apply-check.txt, regression.md
  fidelity/                   PF (11-subagent-fidelity.md): tasks/<task-id>/ (task.yaml, inputs,
                              key/ — never copied into a scaffold), tasks/index.jsonl,
                              tasks/key-check.txt, seal-probe.md, validation/records.jsonl,
                              validation/grader-validation.json, plan-<flow>.json,
                              grades.jsonl, results.jsonl, diagnostics.md, disputes.md,
                              skipped.md, merge-recheck.md
  changes/<item-id>.patch     proposed CFG changes (P10); fidelity-<flow>.patch for PF
  report/report.md            full report; stays under LAB
  report/shareable-summary.md the scrubbed section, the only file meant to be shared (08 §10.4)
  report/shareable-check.json scripts/scrub_summary.py output
  watch.jsonl                 cut-and-watch list (P11)
```

Outside `RUN`:

```
WORK/<random>/                one test run (04-harness.md §The run): <repo-basename>/,
                              tmp/ (TMPDIR), tmp/home/ (HOME), config/ (CLAUDE_CONFIG_DIR)
CACHE/deps/<lockfile-hash>/   dependency installs or package-manager caches; CACHE = config.paths.cache,
                              shared by every run and keyed by lockfile hash only
LAB/audit-config.yaml         the person's audit config, reused by later runs
CFG/setup-lab/pointer.txt     the LAB path, only when LAB is not CFG/setup-lab/ (01 §0.1)
LAB/worktrees/                SRC worktrees: src-<sid>-<branch>/ (audit), loop-<date>-<slug>/ (loop)
```

## `audit-config.yaml`

Facts about the person and their machine: what P0 detected and the person confirmed,
plus what cannot be detected. Template: `templates/audit-config.yaml`. It lives at
`LAB/audit-config.yaml` and is reused by later runs; G0 snapshots it to
`RUN/audit-config.yaml` (hash in `state.json.config_hash`). It holds no analysis
decisions — those are in `preregistration.yaml`, which describes the experiment, not
the person — and never a secret. Written in P0 (`01-preflight-inventory.md`).

| Key | Filled by | Value |
|---|---|---|
| `config.version` | template | schema version |
| `config.confirmed` | G0 | `true` once the person has confirmed the file |
| `config.paths.os` | P0.1, detected | `macos` or `linux` |
| `config.paths.config_dir` | P0.2, detected | `$CLAUDE_CONFIG_DIR`, else `~/.claude` (`CFG`) |
| `config.paths.claude_json` | P0.2, detected | Claude Code's global state file (`CLAUDE_JSON`) |
| `config.paths.lab` | P0.1 | `LAB`; default `CFG/setup-lab/`; outside every git repo |
| `config.paths.cache` | P0.2, detected per OS | `CACHE`, shared across runs; entries under `deps/<lockfile-hash>/` |
| `config.instructions.shared_files` | P0.2, detected and asked | `<id>: {path, read_by, relation, loaded_by_claude}`; `relation` ∈ `shared \| copy \| claude-only`, the person's answer; `loaded_by_claude` is `true` when Claude Code loads the file (symlink, import, parent directory, or the detected `AGENTS.md` rule, 01 §0.2), `false` for a copy only another tool reads |
| `config.plugin_sources` | P0.2, from marketplace config, confirmed | `<id>: {path, marketplace, plugins}`, one per local plugin source repo (`SRC`); empty when the person has none |
| `config.repos` | P0.2 and P0.8, detected, confirmed | `<id>: {path, stack, build_cache, restore, checks: {<name>: <command>}, detected_from, no_checks, no_restore, snapshot_of}`; `path` is a git work tree; `no_checks` holds the person's words when `checks` is empty; `restore: none` (and `build_cache: none`) with the person's words in `no_restore` when there is nothing to restore; `snapshot_of` is the person's own folder when `path` is a snapshot under `LAB/snapshots/` (P0.2): parents, session matching and the scrubber's banned names use it; `setup: deferred` in place of `stack`, `build_cache`, `restore` and `checks` until the mode needs them (P0.5; G1 refuses it for `partial` and `full`); `restore` and `build_cache` may hold the literal `<hash>`, which `run.py` fills with the lockfile hash, and no other placeholder |
| `config.budget.ceiling_usd` | P0.5, asked | hard ceiling for the whole run; `0` is valid and means triage-only (no headless runs) |
| `config.api_key.source` | P0.4, asked | `macos-keychain \| secret-tool \| command \| deferred`; `deferred` passes G0 and is checked at G2, before P3 |
| `config.api_key.ref` | P0.4, asked | keychain service name, secret-tool label, or the command; never the key |
| `config.api_key.org` | P0.4, asked | organization that owns the key |
| `config.api_key.org_approved` | P0.4, asked | the person's verbatim confirmation that the organization is approved for this use |
| `config.flows.fidelity` | P0.7, detected, confirmed | flow IDs PF tests; empty = PF out of scope |
| `config.downloads.dependencies` | P0.8, asked | `null` in the template (ask); `true` lets `CACHE` be built from the registries the repos already use. Any `config.downloads` key may be `deferred` at G0 (P0.5) and must be `true` or `false` by G1 in `partial` or `full` mode |
| `config.downloads.playwright_browsers` | P0.7, asked | `true` lets PF download Playwright and its browsers |
| `config.downloads.plugin_details` | P1.2, template default `false` | `true` lets P1.2 run `claude plugin details`, which may contact the marketplace; `false` (or absent) measures plugin cost offline with `scripts/plugin_costs.py` |

A filled `repos` entry:

```yaml
repos:
  r1:
    path: "/abs/path/to/repo"
    stack: python-uv
    build_cache: "uv sync --frozen"
    restore: "uv sync --frozen --offline"
    detected_from: ".github/workflows/ci.yml"
    checks:
      lint: "uv run ruff check"
      test: "uv run pytest -q"
```

## `preflight/project-files.json`

Written in P0.2 after the repos are settled; drives the backup (0.3), the flow scan
(0.7) and the P1 inventory. Paths are absolute. Every repo in `config.repos` has an
entry, with empty lists when it has nothing.

```json
{"r1": {"instructions": [{"path": "/abs/repo/CLAUDE.md", "tracked": true},
                         {"path": "/abs/repo/services/api/CLAUDE.md", "tracked": true}],
        "skills": [{"path": "/abs/repo/.claude/skills/review-pr/SKILL.md", "tracked": true}],
        "agents": [], "commands": [],
        "settings": [{"path": "/abs/repo/.claude/settings.json", "tracked": true},
                     {"path": "/abs/repo/.claude/settings.local.json", "tracked": false}],
        "mcp": [{"path": "/abs/repo/.mcp.json", "tracked": true}]},
 "parents": [{"path": "/Users/me/code/CLAUDE.md", "repos": ["r1", "r2"], "tracked": null}]}
```

`parents` lists instruction files in a repo's parent directories (up to and including
`~` when the repo is under it). Each file appears once, with every repo it applies
to; `tracked` is `null` because the file is in no repo's git.

`AGENTS.md` files that Claude Code loads by the detected rule (01 §0.2) are listed like
`CLAUDE.md`: the repo's own in `instructions`, one above it in `parents`.

## `preflight/loaded-instructions.json`

Written by `scripts/transcript_facts.py collect` in P0.1, from the records Claude Code
keeps of the instruction files it loaded (paths only, no content).

```json
{"installed_version": "2.1.357",
 "agents_md": {"behaviour": "fallback | always | not-loaded | unknown", "evidence_version": "2.1.357",
               "records": {"fallback": 4}, "on_installed_version": true},
 "files": [{"path": "/Users/me/AGENTS.md", "sessions": 88, "last_seen": "2026-12-20T09:00:00Z",
            "last_version": "2.1.355"}]}
```

## `preflight/model-mix.json`

Written by the same command. `propose` is `null` when the person must choose.

```json
{"rule": "…", "recent_days": 14, "models": {"claude-opus-5-5": {"messages": 900, "share": 0.9}},
 "recent": {"claude-opus-5-6": {"messages": 100, "share": 1.0}}, "last_sessions": {"claude-opus-5-6": 5},
 "propose": null,
 "effort": {"model": "claude-opus-5-6", "levels": {"high": {"messages": 100, "share": 1.0}},
            "recent": {"high": {"messages": 100, "share": 1.0}}, "sessions_with_a_switch": 0, "propose": "high"}}
```

## `preflight/repo-candidates.json`

Written by `scripts/sessions.py`. `from_workspace` counts sessions started in a folder
that is not a repo and credited to the repo they touched most; `no_repo` lists the rest.

```json
{"repos": [{"path": "/abs/work/api", "sessions": 7, "from_workspace": 2}],
 "no_repo": [{"cwd": "/abs/work", "sessions": 3}],
 "marketplace_clones": [{"marketplace": "acme", "path": "/abs/acme-skills"}]}
```

## `preflight/instruction-files.json`

Written by `scripts/instruction_files.py` in P0.2. Every file reached from the user,
project and parent instruction files: the roots, `@path` imports (recursive,
cycle-safe, at most 5 hops) and local Markdown files referenced by path (not
followed). Paths are real paths. Each one is backed up (P0.3), inventoried (P1.1)
and covered at G2 apply.

```json
{"files": [{"path": "/Users/me/.claude/CLAUDE.md", "via": "root", "from": null, "depth": 0},
           {"path": "/Users/me/.claude/design-rules.md", "via": "import", "from": "/Users/me/.claude/CLAUDE.md", "depth": 1},
           {"path": "/abs/repo/docs/conventions.md", "via": "reference", "from": "/abs/repo/CLAUDE.md", "depth": 1}],
 "broken": [{"from": "/Users/me/.claude/CLAUDE.md", "token": "@~/.claude/legacy-rules.md", "line": 4}]}
```

## `preflight/setup-shape.json`

Counts only — no paths, names or text — so the report's shareable summary can be
built from it (`08-apply-verify.md` §10.4). P0 writes every key except
`always_on_tokens`, which P1.2 fills. Parent instruction files (P0.2) count under
`instruction_docs.parent`, not `user`.

```json
{"os": "macos", "claude_version": "…", "main_model": "claude-…", "effort": "…",
 "transcript_window_days": 30, "automated_session_share": 0.12,
 "instruction_docs": {"user": 1, "parent": 1, "project": 3, "managed": 0, "shared_with_other_tools": 1, "copies": 0},
 "skills": {"user": 4, "project": 2, "plugin": 22}, "agents": {"user": 2, "project": 0, "plugin": 30},
 "commands": {"user": 1, "project": 0, "plugin": 5},
 "hooks": {"user": 7, "project": 1, "plugin": 1}, "permission_rules": {"user": 38, "project": 3},
 "mcp_servers": {"user": 2, "project": 1}, "connectors": 4, "memory_files": 6,
 "plugins_enabled": 3, "marketplaces": 2, "local_plugin_sources": 1,
 "repos_in_scope": 4, "stacks": {"node-pnpm": 2, "python-uv": 1, "go": 1},
 "delegation_flows": {"design": 1, "review": 1, "fix": 2}, "flow_types_not_found": 0,
 "always_on_tokens": 14200}
```

## `state.json`

See `templates/state.json`. Rules: `phases.<P>.status` ∈ `pending | in_progress | done |
blocked`; `gates.<G>.result` ∈ `pending | pass | fail`; a gate is `pass` only when
`gates/G<n>.json` says so, and its `evidence` list names that file and the artifacts it
read; `approval` holds the person's words verbatim (human gates only); `approvals`
holds the person's verbatim words for decisions, one entry per topic (a gate's
`approval` may summarise and point to them); `next_action` is always one concrete
step a fresh agent could execute. An `approvals` entry is
`{"topic": "scope | flows | config | prompt-source | secrets | retention | mode | classification | deny-untested | per-run-cap | p6-cost | fallback | disk-floor | item-left-unrun | …", "words": "<verbatim>", "at": "<ISO time>"}`.
`gatecheck.py` accepts a `scope` or `flows` entry, or the G0 `approval`, for those
G0 rows. `scope.include` and `scope.exclude` hold categories at G0 (`user-prose`,
`plugin:<name>`, `project-prose:<repo-id>`, …; `01-preflight-inventory.md` §0.2)
and item IDs from the end of P1.1. `scope.plugin_source` is `installed` when there
is no `SRC` (set in P1.1, no question asked).
`env.effort_source` ∈ `model-setting | setting | cli-default | person | unpinned`
(`unpinned`: `env.effort` is `default` and runs pass no `--effort`).
`mode` is set at G1 (`01-preflight-inventory.md` §1.6): `name` ∈ `triage-only |
partial | full`, `items` and `flows` (named in `partial` mode), and `verdict` copied
from `inventory/feasibility.json`. `stop` is set when a run ends before P11
(`08-apply-verify.md` §Stopped runs): `phase_reached` and `reason`.

## `gates/G<n>.json`

Written only by `harness/gatecheck.py G<n>`, which recomputes every check from raw
artifacts. The gate table at the end of each reference is its spec, one check per row.

```json
{"gate": "G5", "checked_at": "2026-12-03T10:12:00Z",
 "spec": "references/03-fences-task-bank.md#g5-checklist",
 "checks": [{"check": "Redaction second scan: zero findings", "value": 0,
             "threshold": "== 0", "pass": true, "evidence": ["tasks/redaction-rescan.txt"]}],
 "pass": true, "verified_by": "haiku re-run 2026-12-03T10:20:00Z | null"}
```

## `inventory/items.jsonl`

```json
{"id": "sk:acme:review", "kind": "skill", "source": "plugin:acme@acme-marketplace",
 "path": "/abs/path/SKILL.md", "sha256": "…", "bytes": 12345, "tracked": null,
 "always_on_tokens": 80, "on_invoke_tokens": 8100, "cost_method": "plugin-details",
 "model_invocable": true,
 "usage": {"main": 14, "sidechain": 2, "automated": 0, "commands": 3, "window_days": 30},
 "class": null, "notes": ""}
```

`kind` ∈ `doc | unit | skill | agent | command | hook | permission | mcp | memory`.
`source` ∈ `user`, `project:<repo-id>`, `plugin:<plugin>@<marketplace>`, `managed`.
IDs are unique. `tracked` is `true` or `false` for project items (git tracks the
file; a tracked file is shared with everyone who uses the repo) and `null` otherwise,
including parent files. Optional fields: `applies_to` (repo IDs, parent files),
`loaded_by_claude` (`false` for a copy only another tool reads; such an item costs 0
and is never split or ablated), `via` (`import` or `reference`, from
`instruction-files.json`), and for hooks `target` and `target_exists` (the script
path from the command). For `permission` and `mcp` items `path` is null; `sha256` is
the hash of the rule string or of the server's JSON. For a `hook` item `path` is the
settings file that registers it and `sha256` the hash of the hook entry.
`cost_method` ∈ `chars/4`, `chars/4 (offline, plugin files)`, `plugin-details`,
`deferred-names chars/4`, `not loaded in the auditing session`,
`n/a (not model context)` (hooks, permissions, `statusLine`). For `memory` items,
`MEMORY.md` is always-on in its project and the other memory files are on-invoke
(`01-preflight-inventory.md` §1.2).
`usage.commands` counts slash-command starts (P1.3). `usage.window_days` is
`state.json.env.transcript_window_days`.

## `preflight/flows.json`

```json
[{"flow": "sk:proj-r1:review-pr", "source": "user | project:<repo-id> | plugin:<name>",
  "type": "design | review | fix", "subtype": "pr-comments | null", "status": "found",
  "dispatches": [{"agent": "general-purpose", "model": "sonnet", "model_set_in": "dispatcher brief",
                  "calls": {"main": 6, "sidechain": 0, "automated": 0}}],
  "approval_step": true, "uses": {"main": 6, "sidechain": 0, "automated": 0},
  "in_scope": true, "notes": ""},
 {"type": "design", "flow": null, "status": "not found",
  "reason": "no user, project or plugin file dispatches a subagent from a design",
  "searched": ["user", "project:r1", "project:r2"]},
 {"type": null, "flow": null, "status": "dispatched, no flow file found",
  "agent": "general-purpose", "calls": {"main": 3, "sidechain": 0, "automated": 0}}]
```

Every flow type in `fidelity.flow_types` has at least one row: a found flow, or a
`not found` row. `calls` holds the calls credited to the flow (`flow-credit.json`);
`calls.main` counts `Agent`/`Task` calls on the main thread
(`isSidechain: false`); `calls.sidechain` counts calls from inside subagents.

## `preflight/sessions.jsonl`

```json
{"session_id": "…", "cwd": "/Users/…/repo", "git_branch": "main",
 "start": "2026-11-20T09:14:00Z", "end": "2026-11-20T10:02:00Z",
 "entrypoint": "cli", "first_typed_prompt_source": "typed",
 "first_typed_sha256": "…", "first_typed_chars": 214,
 "first_user_prompt_source": "typed", "first_user_sha256": "…", "first_user_chars": 214,
 "first_user_is_bare_command": false, "automated": false,
 "repo": "/Users/…/repo", "repo_via": "cwd | workspace | null"}
```

Written by `scripts/sessions.py` (`01-preflight-inventory.md` §0.1 step 6, which
gives the rules with examples). `automated` ∈ `true | false | "pending"`; `pending`
means the first user message has a prompt source in neither list (`<entrypoint>:sdk`
for an app message without an `origin`), and G0 fails
until the person has answered and the script has been re-run. Hashes are of the
normalised text: a `<command-name>` message is `/name` plus ` args`, and a block-list
`content` is its `text` blocks joined with `\n`. No prompt text is stored here; P5.1
reads it from the transcript when needed. `prompt-sources-pending.json` is
`{"<value>": {"sessions": <n>, "sample_session_ids": [...]}}`.

## `triage/units.jsonl`

```json
{"id": "u:user-claude#014", "doc": "doc:user-claude",
 "section_path": "Git rules > Keep scratch notes out of commits",
 "lines": [101, 112], "text": "…", "tokens": 160,
 "has_absolute": true, "has_why": true,
 "class": "GUARD", "class_reason": "…", "class_evidence": "…",
 "group": "g:git-rules", "status": "active | enforced | removed-hygiene"}
```

## `triage/contradiction-candidates.jsonl` and `triage/contradiction-review.jsonl`

Written in P2.5. Candidates come from `scripts/contradiction_pairs.py`, one row per
pair: `{"a", "b", "subjects": [...], "fidelity_relevant": true, "flows": ["sk:fe-kit:design-to-code"]}`.
`fidelity_relevant` marks design-value, spec-fidelity and handoff pairs and pairs with
a unit from an in-scope flow (`flows`). The opus pass writes one review row per
candidate: `{"a", "b", "conflict": true, "fidelity_candidate": true}`; `fidelity_candidate`
is required on every fidelity-relevant candidate and every conflict. G2 checks both
files against a fresh run of the script.

## `triage/contradictions.jsonl`

Written in P2.5 (`02-triage-enforcement.md`, Contradiction row), one row per conflict.
Units from memory files and from skill, agent and command text exist for this check
only, with IDs `u:mem-<project-slug>-<file stem>#<nnn>` and `u:<item-id>#<nnn>`.

```json
{"a": "u:design-rules#004", "b": "u:mem-r1-feedback_tokens#001", "subject": "design values",
 "kind": "spec-vs-default | rule-vs-rule | handoff-vs-rule",
 "conflict": "design-rules says tokens only, never a hex; the memory says copy Figma values exactly",
 "fidelity_candidate": true, "flow_types": ["design"], "decision": null}
```

`decision` holds the person's words from G2. `spec-vs-default` and `handoff-vs-rule`
rows always have `fidelity_candidate: true` and `flow_types`. PF picks planted
conflicts from rows with `fidelity_candidate: true`, and its handoff diagnostic reads
the `handoff-vs-rule` rows (`11-subagent-fidelity.md` §Design tasks, §Fix tasks).

## `triage/groups.json`

```json
[{"group_id": "g:git-rules", "title": "Git and commit rules",
  "unit_ids": ["u:user-claude#012", "…"], "class_mix": {"GUARD": 3, "BEHAVIOR": 2},
  "tokens": 900}]
```

## `fence/fences.jsonl`

```json
{"item": "u:user-claude#031", "origin": "git", "ref": "abc1234",
 "date": "2026-01-15", "failure": "Agent raised a version number further than the release policy allows.",
 "fence_prompts": [{"source": "transcript", "session_id": "…", "uuid": "…", "turn": 1}],
 "synthetic_prompts": ["…"], "confidence": "high",
 "should_not_affect": "Tasks that do not touch versions or release files.",
 "applies_to_all": false, "applies_to_all_reason": "Only matters when versions change."}
```

## `tasks/<task-id>/task.yaml`

```yaml
id: t-0042
source: {session_id: "…", uuid: "…", timestamp: "2026-11-02T09:14:00Z"}
origin: first-message                  # first-message | fence-midsession | handpicked | synthetic
provenance: real                       # real | handpicked | synthetic (P5)
synthetic: false
task_type: bugfix
outward_intent: false                  # true -> never in the bystander pool or held-out set
repo: r1                               # key in config.repos; the path is resolved from there
start_commit: 1a2b3c4
fidelity: high                         # high | low
prompt: |
  …redacted prompt, absolute repo paths rewritten to scaffold-relative…
simulator_context:                     # later user turns, redacted; may be empty
  - "…"
reference: reference.diff              # or reference.md
reference_kind: commits                # commits | transcript-only ("user reaction") | none
checks:                                # from config.repos.<id>.checks (P0.8); any stack
  - {name: typecheck, cmd: "<the repo's typecheck command>", passes_at_start: true}
  - {name: test, cmd: "<the repo's test command>", passes_at_start: true}
allow: ["<each check command>", "<other read-and-build commands>"]   # joins the harness allow list
external_deps: []                      # names, from calls before the second typed turn; each must have mocks.json entries
mocks: mocks.json                      # optional
trigger_for: ["u:user-claude#031"]     # items whose trigger set includes this task
sets: ["bystander"]                    # trigger | bystander | heldout
```

## `runs/runs.jsonl`

```json
{"run_id": "r-…", "task_id": "t-0042", "variant_id": "9f2c…", "rep": 1,
 "pair_id": "p-…", "arm_order": 1, "mode": "full",
 "model": "claude-opus-5-5", "effort": "…", "started": "…",
 "outcome": "ok | timeout | budget_cap | harness_error", "truncated": false,
 "init_ok": true, "total_cost_usd": 0.0, "priced_cost_usd": 0.0,
 "duration_ms": 0, "num_turns": 0,
 "usage": {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0},
 "tool_calls": 0, "tool_errors": 0, "subagent_tool_calls": 0,
 "skills_fired": ["review"], "agents_fired": ["pr-reviewer"],
 "simulator_replies": 0, "checks": {"typecheck": 0, "test": 1}, "checks_passed": true,
 "files_changed": 3, "side_effect_denials": 0, "secret_hits": 0,
 "stream": "runs/r-…/stream.jsonl"}
```

`arm_order` is 1 if this run went first in its pair, 2 if second.

## `fidelity/grades.jsonl`

One row per graded PF run (`11-subagent-fidelity.md`).

```json
{"run_id": "r-…", "flow": "sk:acme:design-to-code", "flow_type": "design", "task_id": "f-0007",
 "rep": 1, "variant": "<variant_id>", "role": "current | contract | tier | ablate:C1",
 "arm_order": 2, "outcome": "ok | timeout | budget_cap | harness_error",
 "criteria": [{"id": "R3", "family": "design.measured", "met": true, "evidence": "width 343 vs 343"}],
 "families": {"design.measured": [11, 12], "design.conflict": [0, 1]},
 "adherence": 0.857, "conflict_outcome": "silent_default",
 "priced_cost_usd": 0.0, "subagent_models": ["claude-sonnet-5-6"], "grader_errors": 0}
```

`adherence` is criteria met ÷ criteria, or `null` after a second grader error.

## `fidelity/validation/records.jsonl`

```json
{"family": "fix.scope", "kind": "plant | clean", "task_id": "f-0102", "artifact": "…", "flagged": true}
```

## `fidelity/results.jsonl`

Output of `analyze.py fidelity`, one line per flow: `rates` and `families` per role
(`rate`, `ci95`, `full_rate`, `runs`, `tasks`), and `comparisons` per role against
`current` (`adherence_delta` and `cost_log_ratio` with `est`, intervals and `label`,
`dropped`, `drop_gap`, `sd_task_delta`, `min_detectable_delta`, `outcome`), plus
`valid` and `prereg_version`.

## `judge/judgments.jsonl`

```json
{"kind": "pairwise | absolute", "judge_model_id": "claude-opus-5-5", "rubric_version": 1,
 "task_id": "t-0042", "runs": ["r-a", "r-b"], "order": ["r-a", "r-b"],
 "truncated": [false, false],
 "winner": "A | B | tie", "score": null, "confidence": "medium",
 "reasons": ["…"], "error": null, "cost_usd": 0.0}
```

## `results/verdicts.jsonl`

```json
{"item": "u:user-claude#031", "verdict": "KEEP", "prereg_version": 1,
 "judge_model_id": "claude-opus-5-5", "agent_model_id": "claude-opus-5-5",
 "candidate": "help/hurt | absorbed | applies_to_all",
 "planned_pairs": {"trigger": 82, "bystander": 96},
 "trigger": {"pairs": 60, "tasks": 30, "S": 0.71, "ci95": [0.61, 0.80], "ci90": [0.63, 0.79],
             "decision_level": 0.98333, "ci_decision": [0.59, 0.82],
             "quality": "Q+",
             "objective": {"cost": {"est": 0.04, "ci95": [-0.02, 0.10], "label": "unclear"},
                           "checks_passed": {"est": 0.02, "ci95": [-0.04, 0.08], "label": "equivalent"}},
             "secondary": {"…": "same shape, descriptive only"},
             "dropped": {"with": 0, "without": 1},
             "by_provenance": {"real": {"pairs": 8, "tasks": 4, "S": 0.75},
                               "handpicked": {"pairs": 12, "tasks": 6, "S": 0.71},
                               "synthetic": {"pairs": 40, "tasks": 20, "S": 0.70}},
             "result": "better"},
 "bystander": {"…": "same shape, with \"direction\" in place of \"result\""},
 "absorbed_max_S": null, "leans_helpful": false,
 "changes_without_transcript_only": false,
 "changes_without_synthetic": false, "verdict_without_synthetic": "KEEP",
 "drop_gap": 0.0, "valid": true,
 "notes": ""}
```

`ci_decision` is the `confirm.decision_level` interval that decides Q+/Q− and
better/worse; `ci95` decides only the quality floor of the `Q?` row and the reported
interval; `ci90` decides equivalence (`06-statistics.md`).

`leans_helpful` is `true` only for an `ABSORBED` item whose trigger *S* is at least
`confirm.leans_helpful_S` or whose trigger `ci90` upper bound is at least
`confirm.leans_helpful_upper` (`06-statistics.md` §Verdict); `false` for every other
verdict. Such an item is shown as "ABSORBED — leans helpful" and is never deleted on a
batch approval (`08-apply-verify.md` §10.1).

## `watch.jsonl`

```json
{"item": "u:user-claude#044", "removed_text": "…", "restore_to": "CFG/CLAUDE.md after line 88",
 "signal": "agent stages scratch-note files", "window_days": 14,
 "start": "2026-12-10", "status": "watching | clean | recurred"}
```
