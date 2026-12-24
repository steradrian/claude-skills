# setup-lab

Find out which parts of your Claude Code setup actually help.

Your setup — `CLAUDE.md`, rules, skills, agents, commands, hooks, MCP servers, memory —
grows one correction at a time. Some of it still helps; some of it the model now does
anyway; some of it makes things worse, because newer models follow absolute rules into
places they don't belong. Reading the files cannot tell these apart. Turning each piece
off and measuring can.

setup-lab is a Claude Code plugin with one skill, `setup-audit`, that runs that
experiment on your own machine, on your own kind of work. For each item it replays real
tasks with and without it, has a blind judge pick the better result, and keeps the item
only if it wins by more than noise. It also measures how faithfully subagents follow a
brief in your design, review and fix flows. It is built for any teammate's setup: it
detects what you have instead of assuming it, and asks you for what it cannot detect.

## What you get

- A report with a verdict per item — `KEEP`, `ABSORBED` (the model does it anyway),
  `HARMFUL`, `TRADEOFF`, `NOT_FIRING`, `INCONCLUSIVE`, `ENFORCED` — each with its sample
  size and interval, and why the item existed in the first place.
- A tested change set (deletions, narrower rewrites, rules moved into hooks or skills)
  that you approve item by item. Nothing is applied without your approval.
- For your delegation flows: how often subagents meet the spec exactly, and whether a
  stricter handoff or a cheaper subagent model changes that.
- A **shareable summary**: counts and verdicts by item class only, checked by a
  scrubber, so the team can compare setups without sharing anyone's prompts or code.

## Before you start

| You need | Why |
|---|---|
| Claude Code with `--bare` (checked at the start) | Test runs are headless and isolated from your live setup. |
| Your own Anthropic API key, from an organization approved for your code and prompts | `--bare` runs never use a subscription login; they bill to an API key. The key stays in your OS keychain (macOS Keychain or Linux `secret-tool`) or a password manager command, read through an `apiKeyHelper`; it is never pasted into chat or written to a file. Do not use a shared key or a colleague's. The first phases (inventory and triage: what you have, what is duplicated or stale) make no calls billed to your API key — only a few subagent calls on your own plan, which count toward its usage limits — so you can defer the key until the enforcement tests. A triage-only audit (below) can run without a key at all, with a spend ceiling of 0. |
| macOS or Linux; `python3` 3.10+, `jq`, `git` | The harness is Python standard library only. Nothing else is installed or downloaded without your say-so: you are asked before any dependency download. |
| Free disk: 20 GB plus 4 × your largest repo checkout | Test runs work in disposable clones of your repos. Checked at the start and before every batch. |
| One or more git repos you work in, in any language | Tasks are replayed from their commits. A folder that is not a git repo can still be audited from a snapshot copy that the audit makes and initialises under its own directory; it never runs `git init` in your folder. A path that does not exist stops the first gate with a clear message. With no repo at all, only the triage-only audit runs. Node, Python, Go, Rust and Make-based repos are detected; anything else, you name the commands. |

## Is a full audit worth it for you?

Ablation needs enough to measure. After the inventory, and before anything is
spent, the audit computes a feasibility verdict from your setup and history, shows
the estimated number of headless runs and a cost range for each mode, and lets you
choose:

| Mode | What it does | Cost on your API key |
|---|---|---|
| Triage only | Inventory with costs and usage, hygiene fixes (duplicates, stale references, broken hooks, contradictions), and enforcement of rules about irreversible actions. No ablation, no verdicts | Nothing, apart from about 2 test runs per deny rule it proposes |
| Partial | Verdicts for only the items and delegation flows you name | The fixed harness checks plus a few hundred runs per item |
| Full | Verdicts for everything | Thousands of runs |

The verdict says a full audit is **not worthwhile** with fewer than
`feasibility.min_factors` (4) testable factors (skills, agents and groups of
rules), fewer than `feasibility.min_typed_sessions` (20) sessions you typed in the
transcript window, or fewer than `feasibility.min_window_days` (14) days of
transcripts; **impossible** with no git repo (or snapshot) in scope; and **over
your ceiling** when the full audit's low estimate is above the spend ceiling you
set. The recommended mode never costs more than your ceiling: when even the smallest
partial audit does not fit, it recommends triage-only and says what partial would
need. For partial it proposes a concrete list: the items with the highest token cost,
use and signs of contradiction that fit your ceiling, with the exact number of runs. Cost ranges assume `feasibility.run_usd_low` (0.25) to
`feasibility.run_usd_high` (1.50) USD per run, judge included, and days assume
`feasibility.run_minutes` (4) per run — planning assumptions, not prices; the real
cost is measured before the big spend. A new or small setup gets a clear "triage
only, re-run later" recommendation, with the numbers. The thresholds live in
`skills/setup-audit/templates/preregistration.yaml`.

A run that stops early, by choice or not, still produces its report and a shareable
summary that says which phase it reached and why it stopped.

## Cost and time

Be ready for a full audit to be a real experiment, not a lint pass.

- **Money.** A full audit is thousands of headless runs plus judge calls, billed to
  your API key. The real per-run cost depends on your model and tasks, so the workflow
  measures it (phase P6) before the big spend, and asks you to approve a spend plan in
  dollars. You set a hard ceiling at the start; it stops and asks at 80% of whatever you
  approved. You can cut scope (fewer items, smaller samples) at the plan step and see
  what each cut costs in confidence.
- **Your time.** About 30 minutes to pick 10–20 tasks from your recent work, about an
  hour to label ~40 pairs of results so the judge can be checked against you, a short
  realism review of generated tasks, and a few approvals at gates. Every decision comes
  as one question with a recommendation.
- **Wall-clock.** Several days of background runs for a full audit. It is resumable at
  any point, across sessions.

## How to start

Load the plugin for the auditing session only. Do not install it into your setup: an
installed plugin becomes part of the setup being audited, and stays in every session
afterwards.

1. Clone or pull the team plugin repo. The plugin is its `plugins/setup-lab`
   directory (the one that holds `.claude-plugin/plugin.json`).
2. Start Claude Code with the plugin loaded for this one session, from a folder under
   your home directory:

   ```bash
   claude --plugin-dir /absolute/path/to/setup-lab
   ```

3. In that session, type:

   ```
   /setup-lab:setup-audit start
   ```

Every later session that continues the audit is started the same way, then:

```
/setup-lab:setup-audit resume <run-id>
/setup-lab:setup-audit status
/setup-lab:setup-audit loop weekly
```

The audit's read-only `mined-reader` agent exists only in a session started with
`--plugin-dir`. If you start a session without it, the audit stops at its first check
and tells you how to restart.

`start` begins with detection: your config directory (`CLAUDE_CONFIG_DIR` or
`~/.claude`), instruction files, skills, agents and commands (user-level and in each
repo's `.claude/`), plugins and marketplaces (and any local plugin source
repo you edit), instruction files another tool may also read (such as `AGENTS.md`; the
audit reads from your own transcripts whether your Claude Code version loads it — you
are asked about every one found, whether Claude Code loads it or not: shared, a copy,
or Claude-only), files your instruction files import with `@path`, hooks, MCP servers, which model and effort
you actually use, and used lately, how long your transcripts are kept, and your repos with their build and
test commands. It writes a draft `audit-config.yaml` with what it found and what it
needs from you — repos in scope, spend ceiling, flows to test, where your API key is,
whether downloads are allowed — and asks you to confirm it before anything runs. It
also scans your transcripts, prompt history and instruction files for secrets you may
have pasted, and tells you which kinds to rotate (counts and file locations only; it
never shows or copies a value).

## What it will and won't touch

- **Reads** your Claude Code config, transcripts and prompt history, and your repos
  (read-only git, without taking repo locks).
- **Writes** only under its own directory (`<config dir>/setup-lab/` by default, never
  inside a git repo; if you choose another directory, one `pointer.txt` file in
  `<config dir>/setup-lab/` records where it is), a per-run temp directory, and a
  dependency cache shared by your runs — all on your machine, all deleted or kept as
  you choose.
- **Covers project-level setup too**: each repo's `.claude/` skills, agents, commands,
  hooks and permissions, its `.mcp.json`, and nested `CLAUDE.md` files are inventoried,
  backed up and tested like your user-level ones. A change to a file your repo tracks
  in git is handed to you as a patch for your own PR, because it affects everyone who
  uses the repo.
- **Changes to your live setup** happen only at three approval gates (hygiene fixes,
  enforcement hooks, the final change set), each after a verified backup and a check
  that the file has not changed since. Plugin source changes go in a separate git
  worktree, left uncommitted; you open the PR. Versions are never bumped.
- **Never** pushes, opens PRs, posts to any service, publishes packages, or makes
  network calls from test runs beyond the model API. A sandbox, a deny list and a
  throwaway home directory enforce this, and the harness proves it before real runs.
  To decide whether something your setup mentions still exists, it checks your disk
  and git only, and asks you about hosts, services and people; it never looks them up
  on the network.
- **Never edits** an instruction file another tool shares, or organization-managed
  settings.
- **Downloads** only what you allow in the config: dependency installs for the cache
  (from the registries your repos already use) and, for design-flow grading,
  Playwright browsers.

## Privacy and sharing results

All raw data — transcripts, the task bank built from your prompts, code, run outputs,
the full report — stays on your machine under the setup-lab directory. Secrets and
personal data are redacted before anything is stored.

To compare with teammates, share only `report/shareable-summary.md` from your run
directory. It holds counts, verdicts by item class, token totals and the shape of your
setup, and nothing else: no item names, prompts, code, paths, repo names or secrets.
`scripts/scrub_summary.py` checks it against a fixed vocabulary before it is written.
Read it once before you share it; sharing is your call.

## Phases

| Phase | Output | You are asked |
|---|---|---|
| P0 Preflight | Detected setup, draft audit config, model to test, verified backup, tooling and disk check | Confirm the audit config: repos and their commands, shared instruction files, plugin source repos, which model if usage is split, the key's source and organization, spend ceiling, flows to test, downloads; optionally, whether to keep transcripts longer |
| P1 Inventory | Every item with cost, usage over the retained transcript window, installed-vs-source drift; the feasibility verdict, with runs and cost per mode | Yes — pick a mode (triage only, partial or full); and drift, if any |
| P2 Triage | Prose split into units, classified; duplicates, stale references, contradictions | Approve hygiene fixes, resolve contradictions |
| P3 Enforcement | Irreversible-action rules become deny rules/hooks, each tested | Approve install |
| P4 Fences | Why each item exists, and the prompt that caused it | — |
| P5 Task bank | Replayable tasks, each labelled real (from your sessions), hand-picked (by you) or synthetic (written in your style against snapshots of your repos); redacted; held-out set frozen | Pick 10–20 tasks from recent work; review 12 synthetic tasks for realism; decide if the bank is still short |
| P6 Harness | Isolated, sandboxed runner, judge, analysis — validated with planted controls | Per-run cap; P6 cost; label ~40 pairs; approve spend plan |
| P7 Trigger screen | Which skills/agents fire when they should | — |
| P8 Factorial screen | Cheap ranking of all factors | — |
| P9 Confirmation | Per-item verdict with adequate sample size | Only to skip an item |
| PF Subagent fidelity | For your design, review and fix flows that hand work to subagents: spec-adherence rate under your current flow, a contract-style flow and a cheaper subagent tier, from graders validated on planted mistakes | Read the contract text and a sample of planted tasks |
| P10 Recommendations | Tested change set, report, scrubbed shareable summary | Approve per item |
| P11 Apply and verify | Changes applied, held-out regression, cut-and-watch list | Only to approve a revert |

Part B is an optional improvement loop: weekly, on your machine, it turns repeated
corrections into tested proposals and leaves each accepted one on a local branch. It
never pushes, never opens a pull request, and never applies changes itself.

Start reading at `skills/setup-audit/SKILL.md`.
