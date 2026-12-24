# P0 Preflight and P1 Inventory

## P0 Preflight

Goal: a run directory; a picture of this person's setup built by detection, not
assumption; their audit config, confirmed; the model to test; a verified backup; the
tools and API key the harness needs; and a spend ceiling — before anything is read in
depth or run.

Nothing in this workflow may assume a particular machine, plugin, repo, stack or
habit. Where this file shows a name (a plugin, a script, a path), it is an example
of what detection may find, not something to look for by name.

Run every shell snippet in this workflow with `bash` (`bash -c '…'` or a script that
starts with `#!/usr/bin/env bash`). The default macOS shell is zsh, where an unmatched
glob such as `CFG/projects/*/memory/*.md` aborts the command instead of matching
nothing; the snippets here use `find` where a glob may match nothing.

Judge whether something still exists (a path, a repo, a service, a host, a person)
from local evidence only: the filesystem, git, the inventory, and the transcripts.
Never resolve or contact a host to find out (no DNS lookup, ping, HTTP request or
web search). When local evidence cannot decide, ask the person.

### 0.1 Create the run

1. **Find `CFG` and `LAB`.** `CFG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"`. Look for an
   earlier audit in this order: `CFG/setup-lab/pointer.txt` (one line, the absolute
   path of a `LAB` elsewhere), then `CFG/setup-lab/audit-config.yaml`. If either
   exists, `LAB` is that directory and its `config.paths.lab`. Otherwise `LAB` is
   `CFG/setup-lab/`, unless the person names another local directory; in that case
   also write that path, alone, to `CFG/setup-lab/pointer.txt` (the only file this
   workflow writes in `CFG` outside an approved change, so that `resume`, `status`
   and the next `start` find it). `LAB` must not be inside a git repo. Create it
   first (`umask 077; mkdir -p "$LAB"`), then check: `git -C "$LAB" rev-parse
   --show-toplevel` must fail. Checking before it exists proves nothing, because git
   also fails when it cannot enter a missing directory. Many people keep `~/.claude`
   in a dotfiles repo, so the default `LAB` often fails this check; then propose
   `~/Library/Application Support/setup-lab` (macOS) or
   `${XDG_STATE_HOME:-$HOME/.local/state}/setup-lab` (Linux), or ask for another.
   `run_id = <YYYY-MM-DD>-<slug>`. The slug is `audit` unless the person gives one
   in their words; if `LAB/runs/<run_id>` exists, append `-2`, `-3`, … .
2. Create `RUN` with the layout in `10-schemas.md`. Copy `templates/state.json` and
   `templates/preregistration.yaml` into it. If `LAB/audit-config.yaml` does not
   exist, copy `templates/audit-config.yaml` there; it is the draft 0.9 fills in.
   Create an empty `log.md`. Use `umask 077` for everything under `LAB`.
3. Copy every `scripts/*.py` from this skill into `RUN/harness/` (`SKILL.md` rule 7):
   `gatecheck.py`, `analyze.py`, `sessions.py` (step 6), `transcript_facts.py`
   (step 7, 0.7, 1.3), `secret_scan.py` (step 8), `instruction_files.py` (0.2),
   `backup_files.py` and `backup_verify.py` (0.3), `plugin_costs.py` (1.2),
   `feasibility.py` (0.5, 1.6), `contradiction_pairs.py` (P2.5) and `scrub_summary.py`. `gatecheck.py` ships with
   the G0, G1 and G2 checks; add each later gate's checks to its `GATES` table before
   that gate runs.
   Interface: `python3 -I RUN/harness/gatecheck.py RUN G<n>`; it reads
   `RUN/audit-config.yaml`, `RUN/state.json` and `RUN/preregistration.yaml` with
   `analyze.load_yaml`, writes `RUN/gates/G<n>.json`, and exits 0 only when every
   check passes. A row that needs the person's words checks for a non-empty string
   stored verbatim; it cannot check the words themselves.
4. Record `claude --version` in `state.json.env.claude_version`, the OS and its
   version in `state.json.env.os` (`uname -s`, then `sw_vers -productVersion` or
   `/etc/os-release`), and the date in `state.json.created`. Set
   `config.paths.os` (`macos` or `linux`). On another OS, stop and tell the person
   which steps would need porting (keychain, copy-on-write clones, the scheduler).
5. **Transcript window.** Claude Code deletes transcripts older than
   `cleanupPeriodDays` (default 30), so "the last 90 days" usually means far less.
   Read the setting (`[ -f "$CFG/settings.json" ] && jq '.cleanupPeriodDays // 30' "$CFG/settings.json" || echo 30`;
   many new setups have no `settings.json`, and `jq` exits 2 on a missing file) and the
   oldest main transcript's start: the smallest `timestamp` field over the entries of
   every top-level `CFG/projects/*/*.jsonl` (subagent files excluded). Do not use file
   modification times: a file's mtime is its last write, not its first. Set
   `window_days = min(90, ceil(days since that timestamp))`; rounding down would cut
   off the oldest session's first turns. Use it wherever this
   workflow says "the window": usage counts, the model mix, task extraction, task-type
   frequencies. Compute the cutoffs once, portably (`date -v` exists only on macOS):

   ```bash
   CUTOFF=$(python3 -c 'import sys,datetime as d; print((d.datetime.now(d.timezone.utc)-d.timedelta(days=int(sys.argv[1]))).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$WINDOW_DAYS")
   CUTOFF_MS=$(python3 -c 'import sys,datetime as d; print(int((d.datetime.now(d.timezone.utc)-d.timedelta(days=int(sys.argv[1]))).timestamp()*1000))' "$WINDOW_DAYS")
   ```

   Record `state.json.env.cleanup_period_days`, `state.json.env.transcript_window_days`
   and `state.json.env.window_start` (`$CUTOFF`). If the window is under 60 days, tell
   the person at G0 that the task bank will rely mostly on hand-picked and synthetic
   tasks (P5), and offer 0.6. Whether a full audit is possible at all is decided at
   the end of P1 (1.6), before anything is spent.
6. **Session index and automated sessions.** Run the shipped script; do not write
   your own:

   ```bash
   python3 -I "$RUN/harness/sessions.py" --cfg "$CFG" --run "$RUN" --cutoff "$CUTOFF"
   ```

   It reads the main transcripts (`CFG/projects/*/*.jsonl`; subagent files excluded)
   and writes `RUN/preflight/sessions.jsonl` (one row per session, schema in
   `10-schemas.md`; hashes and lengths only, never text),
   `RUN/preflight/automated-sessions.json` (`{"<session_id>": "<reason>"}`),
   `RUN/preflight/prompt-sources-pending.json` and `RUN/preflight/repo-candidates.json`
   (0.2 uses it for repos and marketplace clones). It prints exactly two lines on stdout,
   for `RUN/preflight/tools.txt`: `entrypoints: cli=50, sdk-cli=12` and
   `prompt_sources: typed=40, sdk=12, absent=8, dictation=2` (session counts by the
   first user message's `promptSource`), so `>> tools.txt` is safe. A summary line
   (`sessions: …; automated: …; pending: …`) goes to stderr, for you. The rules it applies, which the unit tests
   in `scripts/tests/test_sessions.py` pin:

   - **In the window.** A session is in the window when any of its main-thread
     entries is at or after `CUTOFF`. Its `cwd` is the `cwd` of its first typed
     message (else of its first entry), even if the `cwd` changes later; usage
     events (1.3) carry their own `cwd`.
   - **First user message.** The first main-thread user entry that is not a
     `tool_result` and not `isMeta`. Its text is the `content` string, or the `text`
     blocks joined with `\n` when `content` is a list. A message that carries a
     `<command-name>` tag is compared as `/name`, plus a space and the
     `<command-args>` text when that is non-empty. So
     `<command-message>fe-kit:review</command-message><command-name>/fe-kit:review</command-name>`
     is `/fe-kit:review`, a bare slash command.
   - **App sessions.** The desktop app and other apps run Claude Code through the
     Agent SDK, so they record `promptSource: sdk` for text the person typed. Their
     `entrypoint` is their own (`claude-desktop`), not `sdk…`, and `origin.kind` is
     `human` on what the person wrote: the script counts those messages as `typed`. An
     app message with `promptSource: sdk` and no `origin` can be either; its source is
     recorded as `<entrypoint>:sdk` and the session is `pending`.
   - **Typed message.** A user message is typed when its `promptSource`, corrected as
     above, is in the kept list (default `typed`, `queued`, `suggestion_accepted`).
     Older transcripts lack `promptSource`. There, a message is typed when its `content` is a string
     with no `<command-name>`, `<local-command-stdout>` or `<local-command-caveat>`
     tag; otherwise slash-command output would pass for a typed prompt. Document the
     kept values in `RUN/tasks/extraction.md`; P5.1 uses this rule.

   | First user message, or session | `automated` | Example |
   |---|---|---|
   | `entrypoint` starts with `sdk` (`sdk-cli`, `sdk-py`, `sdk-ts`, …) | `true` | a Stop hook that runs `claude -p` after every session |
   | `promptSource` is a known non-typed value: `sdk`, `system`, `peer`, `scheduled` | `true` | a script built on the Agent SDK |
   | app entrypoint, `promptSource: sdk`, `origin.kind: human` | `false` | a prompt typed in the desktop app |
   | app entrypoint, `promptSource: sdk`, no `origin` | `pending` (`claude-desktop:sdk`) | an older desktop session, or a scheduled one |
   | `promptSource` is in the kept list | `false`, however often the same text repeats | the person retried the same 120-character design prompt in 4 sessions: 4 human sessions |
   | `promptSource` is in neither list | `pending` | `dictation` |
   | no `promptSource`, and the same normalised text opens ≥ 3 sessions, is ≥ 40 characters, and is not a bare slash command | `true` | a cron job running the same long prompt with entrypoint `cli` |
   | no `promptSource`, anything else | `false` | `/review-pr` or `continue` in many sessions |

   For each `pending` value, show the person up to 3 sample messages
   (`prompt-sources-pending.json` lists the session IDs; pass each through
   `secret_scan.py redact` before showing it) and
   ask whether these are their own messages. Record the answer in
   `state.json.approvals` (`topic: prompt-source`), then re-run the script with the
   value added to `--kept` (theirs) or `--not-typed` (not theirs). G0 fails while any
   session is `pending`. Show the person the `entrypoints:` line at G0 and confirm
   which entry points are their own interactive use.

   Some setups run a hook-driven `claude -p` with a fixed prompt after every session
   (in one setup, 84% of main sessions); counting them would make the model mix, the
   repo list and the task bank describe a script, not the person. Automated sessions
   are excluded from the model mix, the repo list (0.2), the repo facts sheet (P2.3)
   and the task bank (P5); usage counts (1.3) report them separately.
7. **Model to test, usage events, loaded instruction files.** One pass over the
   transcripts gives all three. Run it once no session is `pending` (again if the
   automated list changes); do not write your own:

   ```bash
   python3 -I "$RUN/harness/transcript_facts.py" collect --cfg "$CFG" --run "$RUN" \
     --cutoff "$CUTOFF" --claude-version "$(claude --version | cut -d' ' -f1)" \
     --exclude-cwd "$WORK_ROOT" --exclude-cwd "$WORK_ROOT_REAL"
   ```

   `WORK_ROOT="${TMPDIR%/}/setup-lab/"` and `WORK_ROOT_REAL` is the same directory
   through `realpath` (on macOS `$TMPDIR` is under `/var`, which resolves to
   `/private/var`): the harness's own runs live there. Excluding by that prefix, not by
   any `cwd` that contains `/setup-lab/`, keeps the person's own sessions in a folder
   of that name (a checkout of this plugin, or `LAB` itself). It writes
   `RUN/preflight/model-mix.json` (its path goes in `state.json.env.model_mix`),
   `RUN/inventory/usage-events.jsonl` (0.7, 1.3) and
   `RUN/preflight/loaded-instructions.json` (0.2).

   **Model.** Results hold only for the model tested, so measure what the person
   actually uses; `settings.json.model` is often an alias and is not enough. The counts
   are unique assistant messages on the main thread, outside automated sessions.
   `propose` in `model-mix.json` names a model only when it has at least 70% of the
   whole window **and** of the last 14 days, and most of the last 5 sessions ended on
   it. Then propose it, showing both shares. When `propose` is `null`, the person is
   split between models or moving to another one: ask which to test, showing for each
   model its share of the window, its share of the last 14 days and the last 5
   sessions. Do not assume any particular model or tier is the person's default. Record
   the full ID in `state.json.env.main_model`.

   **Effort.** Recent Claude Code versions record the effort level on every assistant
   message; `effort` in `model-mix.json` counts it for the model it names, over the
   window and the last 14 days, with the number of sessions that switched level. If the
   person chose another model, re-run `collect` with `--model <that ID>` first. Do not count
   `/effort` commands: `history.jsonl` keeps the bare command without its argument.
   Take the first row that applies:

   | Evidence | Record |
   |---|---|
   | `effort.propose` names a level (70% of the window and of the last 14 days) | that level; `effort_source` is `model-setting` or `setting` when `modelSettings["<model id>"].effortLevel` or the top-level `effortLevel` in `CFG/settings.json` says the same, else `person`, after they confirm it |
   | Levels are recorded but `effort.propose` is `null` | ask, showing both shares and the switches, **even when a default is set**: a person who switches often does not work at the default |
   | No level recorded (older transcripts), a setting exists | the setting; `effort_source` `model-setting` or `setting` |
   | No level recorded, no setting, and the `--effort` text in `claude --help` names a default | that default; `effort_source` `cli-default` |
   | None of these | ask |

   Save the help text of `--effort`, its lines joined with one space, to
   `RUN/preflight/tools.txt` (`effort_help: <the help text, verbatim>`). Ask at most
   **one** question: "Which effort level should the audit test?", with "I never chose
   one" as an answer.
   If they never chose one (common for a new user), do not guess one: record `effort`
   as `default` and `effort_source` as `unpinned`. Harness runs then pass no
   `--effort`, so both arms get the same CLI default; `state.json.env.claude_version`
   names the CLI whose default that is, and if T0's `init` event reports an effort
   level, note it in `log.md`. Record the
   level in `state.json.env.effort` and where it came from in
   `state.json.env.effort_source` (`model-setting`, `setting`, `cli-default`, `person`
   or `unpinned`). Every harness run pins the model with `--model`, and the effort with
   `--effort` unless it is `unpinned`.
8. **Secret scan.** Before anything is read in depth or shown to a subagent, scan the
   person's transcripts, prompt history and instruction files for secrets they may
   have pasted. Run it now, and run the same command again after 0.2 has written
   `instruction-files.json`:

   ```bash
   python3 -I "$RUN/harness/secret_scan.py" scan --out "$RUN/preflight/secret-scan.json" \
     --transcripts "$CFG/projects" --history "$CFG/history.jsonl" \
     --instruction-files "$RUN/preflight/instruction-files.json" --max-seconds 480
   ```

   It scans in parallel (half the cores, at low priority; `--jobs` changes that) and
   needs a few minutes for several GB. Exit code 3 means the time was up: run the same
   command again, as often as needed; it continues from `secret-scan.json.cache.jsonl`,
   which holds counts and line numbers only. Give the command a timeout above
   `--max-seconds`, or run it in the background without that option. The re-run after
   0.2 reads only files that are new or changed.

   On the first run that file does not exist yet: the script warns, scans
   transcripts and history, and writes `instruction_files_read: false`. The re-run
   after 0.2 writes `true`; G0 fails until it has.

   It looks for private keys, Anthropic, OpenAI, GitHub, AWS and Slack tokens, JWTs,
   URLs with a password, `*_KEY=`/`*_TOKEN=`-style lines, and, as a fallback,
   long high-entropy strings outside encoded media. It writes counts by kind and
   locations (file, line, kind) — never a value. High-entropy hits are counted per file
   in `high_entropy_files`, highest first, and emails, as personal data, per file in
   `personal_locations`. Lists are capped (`omitted` says by how much); the counts are
   complete. If it finds anything, tell the person at G0: how many of each kind, in
   which files (for `high-entropy`, the top files only), and which kinds to
   rotate (`rotate` in the output; for `high-entropy` hits, ask them to check whether
   the string is a secret). Never open, quote or copy a hit to show it. Record their
   answer in `state.json.approvals` (`topic: secrets`). The hits stay on their disk
   and are redacted before any use: every later step that hands prompt text,
   transcript lines or task text to a subagent, or stores it under `RUN/tasks/`, passes
   it through `secret_scan.py redact` first (`SKILL.md` rule 3).

### 0.2 Detect the setup and propose the scope

Detect each row below and write the result to `LAB/audit-config.yaml` (draft) where
the row says so, and counts only — no paths, names or text — to
`RUN/preflight/setup-shape.json` (schema in `10-schemas.md`; the report's shareable
summary is built from it). Look; never assume a file exists because it does on
another machine.

| What | How to detect | Recorded in |
|---|---|---|
| Config dir and state file | `CFG` from 0.1. The state file is `CFG/.claude.json` when `CLAUDE_CONFIG_DIR` is set and that file exists, else `~/.claude.json`; if neither exists, ask. Never print it. | `config.paths.config_dir`, `config.paths.claude_json` |
| Cache location | macOS `~/Library/Caches/setup-lab`; Linux `${XDG_CACHE_HOME:-$HOME/.cache}/setup-lab` | `config.paths.cache` |
| User instructions | `CFG/CLAUDE.md`, `CFG/rules/**/*.md` if present, and every file reached from them (below) | inventory (P1); `RUN/preflight/instruction-files.json` |
| Organization-managed settings and instructions | `managed-settings.json` and `CLAUDE.md` in the managed directory for the OS: `/Library/Application Support/ClaudeCode/` on macOS; `/etc/claude-code/` on Linux and WSL. This path is fixed by the OS: `CLAUDE_CONFIG_DIR` and `HOME` do not move it. For a dry run on a fake machine, set `SETUP_LAB_MANAGED_DIR` to a fake directory and read that instead; never set it in a real audit. Look only on disk; no network. If the directory does not exist, record "none". | inventory, read-only: listed, never changed or ablated, because the organization owns them |
| Project instructions | `CLAUDE.md`, `CLAUDE.local.md`, `.claude/rules/**` in each repo in scope, every `CLAUDE.md` or `CLAUDE.local.md` in the repo's subdirectories (Claude Code loads these when it works in that directory), the repo's own `AGENTS.md` when Claude Code loads it (below), and every file reached from them (below). Find nested ones with `find <repo> \( -name node_modules -o -name .git -o -name .venv -o -name venv -o -name vendor -o -name target -o -name dist -o -name build -o -name __pycache__ \) -prune -o \( -name CLAUDE.md -o -name CLAUDE.local.md \) -print` (the same directory list `gatecheck.py` prunes; build output such as `dist/CLAUDE.md` is generated, not instructions). | inventory; `RUN/preflight/project-files.json` |
| Parent instructions | `CLAUDE.md` and `CLAUDE.local.md`, and `AGENTS.md` when Claude Code loads it (below), in each repo's parent directories (for a snapshot, its `snapshot_of` folder's parents): up to and including `~` when the repo is under `~`, else up to `/` (not included). Never a file under `LAB`, and never `CFG/CLAUDE.md`, which is user-level. One file can apply to several repos; it is listed once. | `parents` list in `RUN/preflight/project-files.json` |
| Project skills, agents, commands | In each repo in scope: `.claude/skills/*/SKILL.md`, `.claude/agents/*.md`, `.claude/commands/**/*.md`. For each file, record whether git tracks it (`GIT_OPTIONAL_LOCKS=0 git -C <repo> ls-files --error-unmatch <file>`): a tracked file is shared with everyone who uses the repo. | inventory; `RUN/preflight/project-files.json` |
| Auto-memory | `find "$CFG/projects" -path '*/memory/*.md' -type f` | inventory |
| Plugins and marketplaces | `CFG/settings.json` `.enabledPlugins` and `.extraKnownMarketplaces`; `CFG/plugins/installed_plugins.json`; `CFG/plugins/known_marketplaces.json`. Inspect the files' shape first; it changes between versions. The setup-lab plugin itself, loaded for this session only (`SKILL.md` §Locations), is the auditor: leave it out of the inventory. | inventory |
| Local plugin source repos | From the marketplace config, not from a fixed path: each marketplace whose source is a local directory (a `directory` or `path` source), resolved to its git root (`git -C <dir> rev-parse --show-toplevel`); its plugins from that directory's `.claude-plugin/marketplace.json`. A marketplace installed from GitHub can have a local clone too: `marketplace_clones` in `repo-candidates.json` lists each repo near the person's work whose `origin` is that marketplace's repo (read from git config; never Claude Code's own copy under `CFG/plugins/`). Propose each as a source, and ask whether that is where they edit the plugin. When it lists none and at least one plugin is enabled, ask whether they edit an installed plugin from a clone elsewhere; with no plugin enabled, skip the question. None is a normal answer: plugin items are then audited from the installed copy. | `config.plugin_sources.<id>`: `path`, `marketplace`, `plugins` |
| Instruction files other tools read | At `~` and in each repo in scope: `AGENTS.md`, `GEMINI.md`, `.cursorrules`, `.cursor/rules/`, `.windsurfrules`, `.github/copilot-instructions.md`; symlinks between any of them and a `CLAUDE.md` (`ls -l`, `readlink`); `@AGENTS.md`-style imports in a `CLAUDE.md`; other tools' config directories (`~/.codex`, `~/.gemini`, `~/.cursor`, …) by presence only. Ask the person about every file found here, whether Claude Code loads it or not (below). Claude Code loads it when it is a `CLAUDE.md` symlink target, is imported, is in `instruction-files.json` as a root or import, or is an `AGENTS.md` that the detected rule loads (below). | `config.instructions.shared_files.<id>`: `path`, `read_by`, `relation`, `loaded_by_claude` |
| Hooks | `.hooks` in `CFG/settings.json`, `CFG/settings.local.json`, each repo in scope's `.claude/settings.json` and `.claude/settings.local.json`, enabled plugins' `hooks.json`, managed settings | inventory; project files in `RUN/preflight/project-files.json` |
| Permissions | `.permissions.allow/deny/ask` in the same files | inventory |
| MCP servers and connectors | `mcpServers` in `CLAUDE_JSON` (top level and under `projects`), each repo in scope's `.mcp.json`, enabled plugins' manifests, and the connectors this session lists by name. The connector list belongs to the auditing session and can differ by working directory: record the session's `cwd` next to it. For a dry run on a fake machine, `SETUP_LAB_CONNECTORS` overrides the session's list (a comma-separated list of names, or `none`), as `SETUP_LAB_MANAGED_DIR` does for managed settings; never set it in a real audit. | inventory; `.mcp.json` paths in `RUN/preflight/project-files.json` |
| Model and effort mix | 0.1 step 7 | `state.json.env` |
| Transcript retention | 0.1 step 5 | `state.json.env` |
| Repos in scope | Below | `config.repos.<id>.path` |
| Stack, dependency restore and checks per repo | 0.8 | `config.repos.<id>` |
| Delegation flows | 0.7 | `config.flows.fidelity` |

**`AGENTS.md`.** Whether Claude Code loads it is a fact about the installed version,
so read it from `RUN/preflight/loaded-instructions.json` (0.1 step 7) and assume
nothing. Claude Code records in each transcript which instruction files it loaded; the
script derives `agents_md.behaviour` from the newest version that shows it:

| `behaviour` | Which `AGENTS.md` files are loaded |
|---|---|
| `fallback` | For a session in a directory with no `CLAUDE.md` in it or in any parent (`CFG/CLAUDE.md` does not count): every `AGENTS.md` in that directory and its parents. One `CLAUDE.md` anywhere on that path switches all of them off, unless it imports them |
| `always` | Every `AGENTS.md` in the directory and its parents |
| `not-loaded` | None, unless imported or a symlink target |
| `unknown` | No transcript shows it. Treat them as in `fallback` for listing and backup, and ask the person to run `/context` in one such repo and say whether the file is listed |

If `on_installed_version` is `false`, tell the person which version the evidence is
from and confirm it the same way. Apply the rule per repo in scope: the repo's own
`AGENTS.md` goes in its `instructions`, one above it in `parents` with the repos it
applies to, and `loaded_by_claude` is `true` for both. `files` in the same JSON lists
every instruction file sessions really loaded: use it to check the result, and to see
that a file such as `~/AGENTS.md` is loaded in folders outside the repos in scope
(`loaded_by_claude: true` as well). An `AGENTS.md` in a subdirectory has only been seen
loaded through an import; list it as another tool's file.

**Files reached from instruction files.** Claude Code loads every file an
instruction file imports with `@path`, and imports can nest. Once **Project files**
(below) has written `project-files.json`, run:

```bash
python3 -I "$RUN/harness/instruction_files.py" --home "$HOME" --cfg "$CFG" \
  --project-files "$RUN/preflight/project-files.json" \
  --out "$RUN/preflight/instruction-files.json"
```

It follows `@path` imports from every user, project and parent instruction file,
recursively and cycle-safe, at most 5 hops (Claude Code's limit). It skips code spans
and code blocks, and skips tokens that are not paths (`@types/node`, `@team`). It
also records local Markdown files that an instruction file points to by path (a
Markdown link or a backticked path to a file that exists); these are `reference`
rows and are not followed further. `broken` lists path-like imports that resolve to
nothing, such as `@~/.claude/legacy-rules.md`; P2.5 reports them. Every file in
`instruction-files.json` is backed up (0.3), hashed and inventoried (1.1), and can
be changed at G2 apply like the file that imports it. Re-run it after the repo list
or `project-files.json` changes. Add shared files that Claude Code loads as extra
arguments (positional roots).

**Shared instruction files.** G0 looks for these files at `~` and at each repo root
itself and fails if one has no entry. For each file found in the "other tools" row, ask the
person one question: does another tool read this same file (`shared`), is it a
separate copy they keep in sync for another tool (`copy`), or is it Claude-only
(`claude-only`)? Record the answer, the tool's name, and `loaded_by_claude`
(`true` or `false`, from the row above) in `config.instructions.shared_files.<id>`.
A file Claude Code does not load (for example an `AGENTS.md` next to a `CLAUDE.md`
that does not import it) is backed up, used by the duplicate-document
check, and kept in sync when its counterpart changes, if the person says the copy
should follow. It is inventoried with zero always-on cost and is never split, ablated
or counted as always-on. A `shared` file's units are still ablated on
copies, but you never edit or delete it on Claude-only evidence, because this audit
never measures the other tool. The one change you may offer is to stop Claude sessions
loading it — for example by moving the other tool's instructions to that tool's own
location. Ask the person where that tool reads its instructions (or read that tool's
documentation if it is installed on the machine); do not look it up on the web. A
`copy` is edited only together with its counterpart, and only when the person says
the copy should follow.

Default scope (propose this, let the person add or remove):

| In scope by default | Ablated? |
|---|---|
| User instructions (`CFG/CLAUDE.md`, `CFG/rules/`), and shared or copied instruction files that Claude Code loads | Yes |
| User skills, agents, commands (`CFG/{skills,agents,commands}`) | Yes |
| Project skills, agents, commands in each repo in scope (`.claude/{skills,agents,commands}`) | Yes, exactly like user ones; a git-tracked file is changed only through the person's own PR (`08-apply-verify.md` §10.1) |
| Enabled plugins | Yes |
| Hooks, user and project | Inventory + hygiene; guards tested in P3 |
| Permissions allow/deny lists, user and project | Inventory + hygiene only |
| MCP servers and connectors, user and project (`.mcp.json`) | Inventory + hygiene only (duplicates, unused) |
| Auto-memory | Inventory; FACT verification only |
| Organization-managed settings and instructions | Inventory only; never changed |
| Project-level instruction files in the repos in scope, nested `CLAUDE.md` files included | Inventoried, split and classified like user ones; ablated only if the person opts in per project |

**Repos.** Propose the person's working repos: the first 5 `repos` in
`RUN/preflight/repo-candidates.json`, ranked by sessions over the window (automated
ones excluded). A session counts for the repo that holds its `cwd`, a linked worktree
for its main repo. A `cwd` that is a **workspace folder** holding several repos is not
a repo itself: such a session counts for the repo whose files it touched most
(`from_workspace` says how many), so propose the repos inside, never the folder. Offer
a workspace folder's `no_repo` sessions as a question ("which of the repos in it?").
If `repos` is empty, say so and ask which folders they work in. The person
adds, removes or replaces them; any language or stack is fine. They feed the repo facts sheet (P2.3), the disk check (0.4), 0.8, synthetic
tasks (P5.3) and PF. Record each in `config.repos.<id>.path`.

A person may end up with **no repo**: none is a git repo, and they decline a
snapshot for every folder. Say plainly that only the triage-only mode is then
possible (it needs no repo), ask whether they want that, and if so record
`state.json.mode.name: triage-only` now, with their words (`topic: mode`). G0 accepts
zero repos only then; 1.6 still runs and returns `impossible`. The same holds for a
person who started with `start --triage-only`.

Check every path the person adds before scanning it, and tell them at once if one
fails:

- **It does not exist** (`[ -d <path> ]` fails): say so and ask whether to drop it or
  use another path. Never keep a missing path; G0 fails on it.
- **It is not a git work tree** (`GIT_OPTIONAL_LOCKS=0 git -C <path> rev-parse
  --is-inside-work-tree` does not print `true`): tasks are replayed from commits, so
  this folder cannot host real, hand-picked or synthetic tasks as it is. Offer two
  choices and record the answer in `state.json.approvals` (`topic: scope`): leave it
  out, or audit a **snapshot**: a copy under `LAB/snapshots/<repo-id>/` that you
  initialise as a git repo there. Never run `git init` or any other write in their
  folder. Make the snapshot with `rsync -a` from their folder, excluding dependency
  and build directories (the 0.2 prune list) and every `.env*` file, then
  `git init -q`, `git add -A` and one commit with
  `-c user.name=setup-lab -c user.email=setup-lab@localhost`. Record the snapshot as
  `config.repos.<id>.path` and their folder as `config.repos.<id>.snapshot_of`. The
  snapshot lives under `LAB`, not `WORK`, because the OS may purge `WORK` within days
  while the audit lasts weeks; it is a frozen copy, so their later edits do not reach
  it. Hand-picked tasks then start from the snapshot commit. With the default `LAB`
  (`CFG/setup-lab/`) the snapshot sits inside `CFG`, so a parent walk from it would
  find the person's own `CFG/CLAUDE.md`. Never walk from the snapshot: parent
  instruction files, the replayable-session match (1.6) and the shareable summary's
  banned names all use `snapshot_of`, the folder the person actually works in, and
  never list a file under `LAB` or `CFG/CLAUDE.md` as a parent (`gatecheck.py` does
  the same).

**Project files.** Once the repos are settled, scan each one for the project rows of
the table above and write `RUN/preflight/project-files.json` (schema in
`10-schemas.md`): per repo ID, the absolute paths of its project instruction files
(nested ones included), skills, agents, commands, `.claude/settings*.json` and
`.mcp.json`, and for each whether git tracks it. A repo with none of them gets empty
lists, not a missing entry. Parent instruction files go in a top-level `parents`
list (`path`, the repo IDs it applies to, `tracked: null`), not under each repo. This
file drives the backup (0.3), the flow scan (0.7) and the P1 inventory; if the repo
list changes, re-scan before going on.

Record the person's reply on scope verbatim in `state.json.approvals`
(`topic: scope`). Item IDs do not exist until P1, so at G0
`state.json.scope.include` and `state.json.scope.exclude` hold categories:
`user-prose`, `user-skills`, `user-agents`, `user-commands`, `plugin:<name>`,
`project-prose:<repo-id>`, `project-setup:<repo-id>`, `memory`, `hooks`,
`permissions`, `mcp`. At the end of P1.1, replace each category with the item IDs it
covers. The flows reply (0.7) and the config confirmation (0.9) are separate
`approvals` entries (`topic: flows`, `topic: config`); `state.json.gates.G0.approval`
may hold a short summary that points to them.

### 0.3 Back up the live config

1. List every file to back up, with paths relative to `/` so §Restore in
   `08-apply-verify.md` can extract with `-C /`: `CFG/CLAUDE.md`, `CFG/rules/`,
   `CFG/settings.json`, `CFG/settings.local.json`,
   `CFG/{skills,agents,commands,hooks}/`,
   `CFG/plugins/{installed_plugins.json,known_marketplaces.json}`, `CLAUDE_JSON`,
   every file in `config.instructions.shared_files` (loaded by Claude or not), every
   file in `RUN/preflight/instruction-files.json` (imports and references included),
   the auto-memory files, and every file listed in `RUN/preflight/project-files.json`:
   project instruction files (nested ones included), the `parents` list, project
   skills (the whole skill directory), agents, commands, `.claude/settings.json`,
   `.claude/settings.local.json` and `.mcp.json`. A project `.mcp.json` or
   `settings.local.json` can hold credentials like `CLAUDE_JSON`; never print them.

   ```bash
   umask 077
   python3 -I "$RUN/harness/backup_files.py" --out-dir "$RUN/backup" "${PATHS[@]}"
   (cd / && tr '\n' '\0' < "$RUN/backup/files.txt" | xargs -0 shasum -a 256) \
     > "$RUN/backup/manifest.sha256"
   TAR_META=(); tar --version 2>/dev/null | grep -q bsdtar && TAR_META=(--no-xattrs --no-mac-metadata)
   COPYFILE_DISABLE=1 tar "${TAR_META[@]}" -czf "$RUN/backup/config.tar.gz" -C / -T "$RUN/backup/files.txt"
   chmod 600 "$RUN/backup/config.tar.gz" "$RUN/backup/manifest.sha256"
   ```

   `backup_files.py` expands the paths and lists each file once (a repo's root
   `CLAUDE.md` is in both `project-files.json` and `instruction-files.json`). It
   follows symlinks, because a linked skill folder is live config like any other, and
   lists files under their real path, so a restore never replaces a link; the links go
   to `links.txt`. Exit code 1 means a link points nowhere: record it for P2.5 (broken
   reference) and go on. On macOS, `tar` otherwise stores a file's extended attributes (such as
   `com.apple.provenance`, which many files carry) as an extra AppleDouble member
   named `._<file>`. That member is not in the manifest and would fail the check.
   `COPYFILE_DISABLE=1` and the two flags stop it. GNU `tar` ignores the variable and
   needs no flags. Every later backup that follows this procedure (P3, P11) uses the
   same two lines. `gatecheck.py` ignores any `._*` member that still appears, and
   reports how many it ignored.

   (`shasum` ships with macOS and most Linux distributions; `sha256sum` is the same
   hash if it is missing.) `CLAUDE_JSON` holds user MCP servers (P2 hygiene may
   change them) and can hold credentials in their `env` and `headers`. Never print
   its contents — not in logs, diffs or hand-backs. Running sessions rewrite the rest
   of it constantly, so every comparison of this file, here and later (G2 step 2,
   P11.1, `integrity.py`), uses the hash of its `mcpServers` value only:
   `jq -S '.mcpServers' "$CLAUDE_JSON" | shasum -a 256 > "$RUN/backup/claude-json-mcp.sha256"`.
2. For each `SRC` (id `<sid>`): prefix every git command on a live repo with
   `GIT_OPTIONAL_LOCKS=0`, because even read-only git can take `index.lock` while the
   person's agents work there. Record `git -C "$SRC" rev-parse HEAD` and the current
   branch in `RUN/backup/src-<sid>-head.txt`; save staged and unstaged changes with
   `GIT_OPTIONAL_LOCKS=0 git -C "$SRC" diff --binary HEAD > "$RUN/backup/src-<sid>-uncommitted.patch"`
   (may be empty), and untracked files with:

   ```bash
   (cd "$SRC" && GIT_OPTIONAL_LOCKS=0 git ls-files -z --others --exclude-standard \
     | COPYFILE_DISABLE=1 tar "${TAR_META[@]}" --null -czf "$RUN/backup/src-<sid>-untracked.tar.gz" -T -)
   ```

   With no `SRC`, write `none` to `RUN/backup/src-none.txt`.
3. Verify with the shipped script; do not write your own loop:
   `python3 -I "$RUN/harness/backup_verify.py" --backup "$RUN/backup" --claude-json "$CLAUDE_JSON"`.
   It hashes every archived file in memory, so nothing is extracted and nothing has
   to be deleted (no copy of `CLAUDE_JSON` lands on disk), skips `._*` members, compares
   `CLAUDE_JSON` by its `mcpServers` value against the live file, and writes
   `RUN/backup/verify.txt` (one line per mismatch, then a last line `mismatches: <n>`).
   Any mismatch fails G0. Later backups (P3, P11) are verified the same way.

### 0.4 Tooling and API key

Write every result to `RUN/preflight/tools.txt`, one `key: value` line per check
(`gatecheck.py` reads these keys): `lab_git_toplevel`, `bare`, `jq`, `git`,
`python3`, `mined_reader`, `api_key`, `free_disk_gb`, `largest_checkout_gb`,
`gitleaks`, `entrypoints` and `prompt_sources` (0.1 step 6, the lines `sessions.py`
prints), `effort_help` (0.1 step 7). Values:
`lab_git_toplevel: none` when `LAB` is outside every repo, else the repo root;
`mined_reader: available` or `missing`; `api_key: present`, `missing` or `deferred`;
`bare: yes` or `no`; sizes in whole GiB, rounded against the check: free space down, the largest checkout
up (`largest_checkout_gb: 0` only when no repo is in scope).

| Check | Command | If missing |
|---|---|---|
| Claude Code with `--bare` | `claude --help \| grep -- --bare` | Stop; ask the person to update |
| `jq`, `git`, `python3` (3.10+) | `command -v …`; `python3 --version` | Stop; ask the person |
| `setup-lab:mined-reader` agent available | It appears among the agent types this session can spawn | Stop the run here (`state.json.next_action`: re-check P0.4). The plugin is loaded for the auditing session only, never installed into the person's setup. Tell the person exactly this: quit this session, then start a new one with `claude --plugin-dir <absolute path to the setup-lab directory>` (the directory that holds `.claude-plugin/plugin.json`), and type `/setup-lab:setup-audit resume <run-id>`. Rule 2 in `SKILL.md` cannot be met without the agent, and a generic agent cannot be limited to Read, Grep and Glob. |
| API key present at `config.api_key.ref` | The presence check for its source (below); never prints the value. Skipped while `config.api_key.source` is `deferred` | See below |
| Key's organization named and approved | Ask the person; may be deferred with the key | See below |
| Free disk ≥ `runs.min_free_disk_gb` + `runs.max_concurrency` × the largest checkout | `python3 -c 'import shutil,sys; print(shutil.disk_usage(sys.argv[1]).free // 2**30)' "$TMPDIR"`; checkout size with `du -sk` (KiB; `$(( (kib + 1048575) / 1048576 ))` rounds up to GiB), excluding dependency directories (`-I node_modules` on macOS, `--exclude=node_modules` with GNU `du`; also `.venv`, `target`, `vendor` as the stack needs), for each repo in `config.repos` | G0 fails. Tell the person how much space to free; scaffold clones and their checks need it. Free space can be an order of magnitude short: one setup had 14 GB free against a 1.4 GB checkout. The floor `runs.min_free_disk_gb` is sized for repos of hundreds of MB. When free space is below the floor but at least 4 × (`runs.max_concurrency` × the largest checkout plus the size of the repos' dependency directories), offer the person a lower floor; with their approval (verbatim in `state.json.approvals`), set the new value in `RUN/preregistration.yaml` and note it in `log.md` (allowed before G6). |
| Secret scanner | `command -v gitleaks` | Optional; P5 falls back to a regex set |

**API key.** `--bare` authenticates only with `ANTHROPIC_API_KEY` or an
`apiKeyHelper` passed through `--settings`; it never uses the subscription login, so
test runs bill to an API key. Each person uses their own key; never a shared key or a
colleague's. The harness reads it through an `apiKeyHelper` script, so the key is
never in the test agent's environment, where `env` or a debug print could copy it
into a stored stream. Ask the person where the key is (or will be) stored and record
the source and reference — never the key — in `config.api_key.source` and
`config.api_key.ref`:

| `config.api_key.source` | Presence check (prints nothing secret) | The helper runs | To store a key (the person runs it; it prompts for the value) |
|---|---|---|---|
| `macos-keychain` | `security find-generic-password -s "$REF" >/dev/null && echo present` | `security find-generic-password -s "$REF" -w` | `security add-generic-password -s setup-lab-anthropic -a "$USER" -w` |
| `secret-tool` (Linux) | `secret-tool lookup service "$REF" >/dev/null && echo present` | `secret-tool lookup service "$REF"` | `secret-tool store --label=setup-lab service setup-lab-anthropic` |
| `command` | `sh -c "$REF" \| wc -c` is non-zero and the command exits 0 | the command, for example a password manager's read command | as that tool documents |

Suggest `setup-lab-anthropic` as the name; do not guess an existing one. Never ask
the person to paste the key into the chat.

**Deferring the key.** P0–P2 make no call billed to an API key: inventory, triage
and the hygiene list need no key. They do make a few subagent calls on the person's
own plan (gate re-runs from G2 on, the P1.3 spot-check, the P2.3 classifiers), which
count toward its usage limits; say so. The first headless runs are the P3 deny-rule tests
and P6. A person who wants inventory and triage first may set
`config.api_key.source` to `deferred` (with `ref`, `org` and `org_approved` left
`null`) and pass G0. The key's presence and the organization's approval are then
checked before P3 starts, as rows of the G2 checklist (`02-triage-enforcement.md`),
and the run stops at G2 until both are recorded.

**Organization.** Test runs send the person's real prompts and code to whichever
organization owns the key. Ask which organization that is (`config.api_key.org`) and
whether that organization is approved for sending this code and these prompts; record
their answer verbatim in `config.api_key.org_approved`. If they are not sure, stop
until they have checked with whoever approves AI tool use where they work.

`claude plugin eval` is not required. If you use it for anything, always pass
`--no-publish`.

The harness uses the Python standard library only. The only downloads the workflow
may make are the ones `config.downloads` allows: dependency installs into `CACHE`
(0.8) and Playwright browsers for design grading (PF). Neither happens inside a test
run.

### 0.5 Spend ceiling

Ask the person for a hard ceiling for the whole run (all phases). Do not ask blind:
first show the rough size table,
`python3 -I "$RUN/harness/feasibility.py" table "$RUN/preregistration.yaml"`, which
gives the number of headless runs and a cost range for a full audit at a few setup
sizes, plus what each delegation flow adds. Say plainly that the cost range uses the
prereg's planning assumption (`feasibility.run_usd_low` (0.25) to
`feasibility.run_usd_high` (1.50) USD per run, judge included), not a price; that
1.6 refines the run count for their actual setup before anything is spent; and that
per-run cost is measured in P6, with a P6 estimate after T0 and a spend plan at G6.
Mention that a triage-only audit (inventory, hygiene and enforcement, 1.6) makes no
audit runs. Record the ceiling in `config.budget.ceiling_usd`. `0` is a valid answer
("only the free part"): it means no headless runs, so 1.6 can only recommend
triage-only and P3 offers deny rules untested. G1 refuses `partial` or `full` with a
ceiling of 0; ask again if the person later picks one.

**Questions that can wait.** Downloads (`config.downloads.*`) and each repo's stack,
restore and checks (0.8) decide nothing in triage-only mode. When the person said
they want only the free part, or the size table already shows their setup is small,
offer to defer them: write `deferred` for each `config.downloads` key and
`setup: deferred` under each `config.repos.<id>` instead of 0.8's fields. G0 accepts
that. If they then choose `partial` or `full` at 1.6, ask them right after G1's mode
choice, update both config copies and re-hash (0.9); G1 fails until they are
answered.

### 0.6 Transcript retention (optional recommendation)

If `state.json.env.transcript_window_days` is under 60, offer the person one change,
which they may decline: raise `cleanupPeriodDays` in `CFG/settings.json` (for
example to 120) so that a later audit, and the loop's L5, can replay more of their
real tasks. Say plainly:

- it does not help this run, whose bank is built now;
- it keeps more of their prompts, code and tool output on disk for longer (show the
  current size of `CFG/projects`), which is a privacy and disk tradeoff;
- it is a live config change: you make it only with their approval, after backing up
  `settings.json` (P0.3 already has it) and checking its sha256 against the manifest,
  or they make it themselves. If `CFG/settings.json` does not exist, the change
  creates it with only this key: say so, record in `log.md` that the file was
  created, and note that restoring means deleting that file.

Record their answer verbatim in `state.json.approvals`, whichever it is.

### 0.7 Delegation flows

Find the person's flows that hand work to subagents — design implementation, code
review, and fixing findings (review reports or PR comments) — and map each onto a
flow type, as `11-subagent-fidelity.md` §Flow discovery describes. The scan covers
user, project (every file in `RUN/preflight/project-files.json`) and enabled-plugin
skills, agents and commands alike. The P1 inventory does not exist yet, so build the
agent-name list here: the `name` (else file name) of every agent file in
`CFG/agents/`, each repo's `.claude/agents/`, and each enabled plugin's installed
`agents/` (its `installPath` from `CFG/plugins/installed_plugins.json`), plus the
built-in agents (`general-purpose`, `Explore`, `Plan`, `statusline-setup`,
`claude-code-guide`, and any other the auditing session lists as built in); write it
to `RUN/preflight/agent-names.txt`, one per line. Write a plugin agent as
`<plugin>:<name>`, the form it is dispatched by: a bare `pr-reviewer` would match a
user agent and a plugin agent alike, and a bare common word such as `fixer` would
match prose. Match a name only as a whole token: not preceded by a word character,
`:` or `-`, and not followed by a word character or `-` (regex
`(?<![\w:-])NAME(?![\w-])`), so the bare `pr-reviewer` does not match inside
`fe-kit:pr-reviewer`. Dispatch keywords (`dispatch`, `spawn`, `Agent`, `Task`,
`subagent_type`) match case-insensitively: "Dispatch" and "Spawn" start sentences.
Usage comes from `RUN/inventory/usage-events.jsonl` (0.1 step 7). Write
`RUN/preflight/flows.json`: one row per flow found, and one row per flow type in `fidelity.flow_types` that has no flow, saying
so. Then run `python3 -I "$RUN/harness/transcript_facts.py" credit --run "$RUN"` and
copy its counts into the `calls` fields (`11-subagent-fidelity.md` §Flow
discovery). Show the person the table with the scope in 0.2: which flows PF will test,
and which flow types were not found (those are skipped and reported, never dropped
silently). Record the flows in scope in `config.flows.fidelity` (an inline list,
`[a, b]`); an empty list means PF is out of scope. The person's words go in
`state.json.approvals` (`topic: flows`). If a design flow is in scope and no Playwright browsers are
installed, ask whether `config.downloads.playwright_browsers` may be `true`.

### 0.8 Stack, dependency restore and checks per repo

Scaffolds need each repo's dependencies restored without the network during a test
run, and tasks need the repo's own checks. Detect both per repo in `config.repos`;
nothing here assumes a language or package manager. If the person deferred this
(0.5, `setup: deferred`), do it after G1 when the mode is `partial` or `full`.

| Marker (repo root, or each workspace in a monorepo) | `stack` | `build_cache` (online, outside any test run; fills `CACHE`) | `restore` (offline, inside a scaffold, from `CACHE`) | Where checks come from |
|---|---|---|---|---|
| `pnpm-lock.yaml` | `node-pnpm` | `pnpm install --frozen-lockfile` | Node restore (below) | `package.json` scripts, run as `pnpm <script>` |
| `package-lock.json` | `node-npm` | `npm ci` | Node restore (below) | scripts, run as `npm run <script>` |
| `yarn.lock` | `node-yarn` | `yarn install --immutable` (Yarn 2+) or `yarn install --frozen-lockfile` (Yarn 1) | Node restore (below) | scripts, run as `yarn <script>` |
| `bun.lock` or `bun.lockb` | `node-bun` | `bun install --frozen-lockfile` | Node restore (below) | scripts, run as `bun run <script>` |
| `uv.lock` | `python-uv` | `UV_CACHE_DIR="$CACHE/deps/<hash>" uv sync --frozen` | `uv sync --frozen --offline` (same `UV_CACHE_DIR`) | `pyproject.toml` tool sections: `uv run pytest`, `uv run ruff check`, `uv run mypy` when configured |
| `poetry.lock` | `python-poetry` | `POETRY_CACHE_DIR="$CACHE/deps/<hash>" poetry install --no-interaction` | the same with `PIP_NO_INDEX=1` | as above, with `poetry run` |
| `requirements*.txt` (no lockfile above) | `python-pip` | `pip download -r requirements.txt -d "$CACHE/deps/<hash>"` | `python3 -m venv .venv && .venv/bin/pip install --no-index --find-links "$CACHE/deps/<hash>" -r requirements.txt` | as above, with `.venv/bin/python -m` |
| `go.mod` | `go` | `GOMODCACHE="$CACHE/deps/<hash>" go mod download` | `GOFLAGS=-mod=mod GOPROXY=off` with the same `GOMODCACHE` | `go build ./...`, `go vet ./...`, `go test ./...` |
| `Cargo.lock` | `rust` | `CARGO_HOME="$CACHE/deps/<hash>" cargo fetch --locked` | `cargo … --offline` with the same `CARGO_HOME` | `cargo check --locked --offline`, `cargo test --locked --offline` |
| `Makefile` with `test`, `check` or `lint` targets, and no marker above | `make` | the person's command, or `none` | the person's command, or `none` | `make <target>` |
| none of these | `other` | ask the person | ask the person | ask the person |

**Node: one build and one restore for every package manager.** A scaffold has a
throwaway `HOME`, so the npm, pnpm, yarn or bun cache in the person's `HOME` is not
there, and an `--offline` install would fail. Instead, `CACHE/deps/<hash>/` holds the
finished install itself, at the paths it has in the repo:

- `build_cache`: clone the repo at the lockfile's commit into a fresh directory,
  `BUILD=$(mktemp -d "$WORK/cache-build-<hash>.XXXXXX")`, run the row's install
  command there, then copy every install artefact into `CACHE` at the same relative
  path:

  ```bash
  cd "$BUILD" && mkdir -p "$CACHE/deps/<hash>" \
  && find . -path ./.git -prune -o \( -type d -name node_modules -prune -print0 \) -o \
       \( \( -name .pnp.cjs -o -name .pnp.loader.mjs -o -path ./.yarn/cache -o -path ./.yarn/unplugged \
          -o -path ./.yarn/install-state.gz \) -prune -print0 \) \
  | COPYFILE_DISABLE=1 tar --null -cf - -T - | tar -xf - -C "$CACHE/deps/<hash>"
  ```

  This keeps every workspace's `node_modules` in a monorepo, and the Plug'n'Play
  files of Yarn 2+. Leave the clone where it is: Claude Code's own check refuses a
  recursive delete whose path comes from a variable, so no unattended step deletes
  anything. The end-of-run cleanup (`08-apply-verify.md` §Cleanup) lists it and asks.
- `restore`, run at the scaffold's root: `cp -cR "$CACHE/deps/<hash>/." .` on macOS
  (APFS copy-on-write), `cp -R --reflink=auto "$CACHE/deps/<hash>/." .` on Linux.
  Write the exact command into `config.repos.<id>.restore`, keeping `<hash>` literally:
  the lockfile hash is only known when `build_cache` runs, and `run.py` replaces
  `<hash>` with the sha256 of the scaffold commit's lockfile before running the
  command. `<hash>` is the only placeholder allowed in `restore` or `build_cache`; G0
  fails on any other `<…>`.
- Yarn version: Yarn 2+ when the repo has `.yarnrc.yml`, or `package.json`
  `packageManager` names `yarn@2` or later, or `yarn.lock` has a `__metadata:` line;
  Yarn 1 when `packageManager` names `yarn@1`, or any of the first 3 lines of
  `yarn.lock` is `# yarn lockfile v1` (real Yarn 1 lockfiles start with
  `# THIS IS AN AUTOGENERATED FILE…` and have that line second).

When several markers match, the language marker (lockfile, `go.mod`, `Cargo.lock`)
sets `stack`, `build_cache` and `restore`. A `Makefile` then only adds checks: add a
`make <target>` check only when its body runs something other than the checks already
listed (read the target). In a repo with `go.mod` and a `Makefile` whose `test`
target runs `go test ./...`, the Makefile adds nothing.

Rules:

- Prefer the commands the repo's CI runs (`.github/workflows/*.yml`,
  `.gitlab-ci.yml` and similar) over guessing from script names.
- Keep only checks that read and build: typecheck, lint, test, build. Never a script
  whose body publishes, releases, deploys, pushes or migrates a real database.
- Installs that are not relocatable (Python virtualenvs) cannot be copy-on-write
  cloned into a scaffold at another path. For those, `CACHE` holds the package
  manager's download cache (`UV_CACHE_DIR`, `PIP_CACHE_DIR`, `POETRY_CACHE_DIR`;
  `GOMODCACHE` for Go; `CARGO_HOME` for Rust) and each scaffold restores offline from
  it. Node installs are relocatable and are cloned whole (above).
- `build_cache` runs once per lockfile hash, outside any test run, and only if
  `config.downloads.dependencies` is `true`. If it is `false`, build `CACHE` only from
  what the package manager already has locally; if that fails, ask the person.
  `CACHE` is keyed by lockfile hash, not by run, so a later run reuses it. The
  template leaves `config.downloads.dependencies` `null`: ask the person before any
  `build_cache` command runs, and record the answer.
- The person may replace any detected command with their own. Record
  `detected_from` as the marker or CI file, or `person`.

Write each repo's `stack`, `build_cache`, `restore`, `checks` (name → command) and
`detected_from` into `config.repos.<id>`. A repo with no checks is allowed; say so at
G0, because its tasks are then judged on the diff and the reference alone, and record
the person's words in `config.repos.<id>.no_checks`. A repo with nothing to restore
(a Makefile repo whose tools come from the system, such as `bats` or `shellcheck`) gets
`restore: none` and `build_cache: none`, which the harness treats as a no-op, and the
person's words in `config.repos.<id>.no_restore`. Never write prose into `restore`:
the harness runs it as a command.

### 0.9 Write the audit config and confirm it

Fill `LAB/audit-config.yaml` from 0.1–0.8 and show it to the person as a table, one
row per key, with what was detected and what you are asking them to supply or
confirm: repos and their commands, plugin source repos, shared instruction files and
their relation, key source and organization, ceiling, flows, downloads. Ask them to
confirm or edit. Record their words in `state.json.approvals` (`topic: config`).
Then set `config.confirmed` to `true`, copy the file to
`RUN/audit-config.yaml`, and record its sha256 in `state.json.config_hash`.

To see before the person answers which G0 rows fail for another reason, dry-run the
gate on the draft:
`python3 -I "$RUN/harness/gatecheck.py" "$RUN" G0 --draft "$LAB/audit-config.yaml"`. It
writes `RUN/gates/G0.draft.json` and never passes. Do not copy an unconfirmed config
to `RUN/audit-config.yaml`.

The config describes the person, not this run: a later run starts from it, re-runs
0.2 and 0.8, and shows only what changed. If its `config.version` is older than the
template's, carry its values into a fresh copy of the template and show the person
the keys that were added. If a fact changes during a run (a repo
added, the key moved), update both copies, re-hash, and note it in `log.md`; a change
to `config.repos` after G5 means rebuilding the affected tasks.

### G0 checklist

`scripts/gatecheck.py` implements these rows in order, one check each.

| Check | Evidence |
|---|---|
| `RUN` exists with `state.json`, `preregistration.yaml`, `log.md`, `harness/gatecheck.py`; `LAB` is outside every git repo (re-checked with `git rev-parse`) | the files; `lab_git_toplevel` in `tools.txt` |
| Transcript window measured; automated sessions listed; no session `pending` (every unknown `promptSource` answered) | `state.json.env.transcript_window_days`, `state.json.env.cleanup_period_days`, `state.json.env.window_start`, `RUN/preflight/sessions.jsonl`, `automated-sessions.json` |
| Secret scan run over transcripts, history and instruction files (counts and locations only), re-run after 0.2 (`instruction_files_read: true`); if it found anything, the person was told which kinds to rotate and answered | `RUN/preflight/secret-scan.json`, `state.json.approvals` (`topic: secrets`) |
| Setup detected: counts written, every detection row has a result (possibly 0); `always_on_tokens` may wait for P1 | `RUN/preflight/setup-shape.json` |
| Every repo in scope scanned for project files; a fresh scan finds none missing, parent instruction files included; every file reached from instruction files (imports, references) is listed, by a walk seeded from `CFG/CLAUDE.md`, `CFG/rules/**`, the project and parent files and the shared files Claude Code loads — not from `instruction-files.json` itself; every `AGENTS.md` that the detected behaviour loads for a repo is listed | `RUN/preflight/project-files.json`, `RUN/preflight/instruction-files.json`, `RUN/preflight/loaded-instructions.json` |
| Every instruction file that another tool may read has the person's answer and `loaded_by_claude`; a fresh look at `~` and each repo root finds none without an entry, and none marked `false` that Claude Code loads | `config.instructions.shared_files`, `RUN/preflight/loaded-instructions.json` |
| Every repo in scope exists and is a git work tree (a snapshot under `LAB` counts), and has a `stack`, a `restore` command (or `none` with the person's words in `no_restore`; no placeholder but `<hash>`) and its `checks` (or the person's words in `no_checks`), or `setup: deferred`. Zero repos only with `state.json.mode.name` `triage-only` | `config.repos`, `state.json.mode` |
| Scope approved by the person | `state.json.approvals` (`topic: scope`, verbatim) or `state.json.gates.G0.approval`; `state.json.scope.include` (categories), `state.json.scope.exclude` |
| Audit config confirmed by the person and snapshotted | `config.confirmed` is `true`; `RUN/audit-config.yaml` hash equals `state.json.config_hash` |
| Model to test recorded with full ID, effort (`default` when `unpinned`) and where the effort came from | `RUN/preflight/model-mix.json`, `state.json.env.main_model`, `state.json.env.effort`, `state.json.env.effort_source` |
| Backup verified against manifest (`._*` macOS metadata members ignored); archive mode 600; every file in `project-files.json` (parents included) and in `instruction-files.json` is in the backup | `RUN/backup/verify.txt` ending `mismatches: 0`, `RUN/backup/files.txt` |
| Each `SRC` HEAD, uncommitted patch and untracked files recorded, or no `SRC` | `RUN/backup/src-*` |
| Tools present and `setup-lab:mined-reader` available | `RUN/preflight/tools.txt` |
| Key present at its recorded source and its organization named and approved in the person's words, or `config.api_key.source` is `deferred` (then checked at G2) | `tools.txt`, `config.api_key.source`, `config.api_key.ref`, `config.api_key.org`, `config.api_key.org_approved` |
| Free disk ≥ `runs.min_free_disk_gb` + `runs.max_concurrency` × largest checkout (free space re-measured) | `RUN/preflight/tools.txt`, `RUN/preregistration.yaml` |
| Ceiling recorded (0 or more; 0 means triage-only) | `config.budget.ceiling_usd` |
| Downloads allowed or not, as the person answered, or `deferred` | `config.downloads.dependencies`, `config.downloads.playwright_browsers`, `config.downloads.plugin_details` (absent means `false`) |
| If the window is under 60 days: retention recommendation offered and the answer recorded | `state.json.approvals` (an entry with `topic: retention`) |
| Delegation flows mapped to flow types; every flow type has a row, found or not; `in_scope` is `true` exactly for the flows in `config.flows.fidelity`; flows in scope (or none) approved by the person | `RUN/preflight/flows.json`, `config.flows.fidelity`, `state.json.approvals` (`topic: flows`) or `state.json.gates.G0.approval` |

---

## P1 Inventory

Goal: one row per instruction-bearing item, with a stable ID, what it costs, how
often it is used, and whether what is installed matches what is in `SRC` (if the
person has a local plugin source repo).

### 1.1 Enumerate

Record each item in `RUN/inventory/items.jsonl` (schema in `10-schemas.md`).

| Source | How to find | Item ID |
|---|---|---|
| User prose | `CFG/CLAUDE.md`, `CFG/rules/**`, every user-level file in `instruction-files.json` (imports and references), and every file in `config.instructions.shared_files`. A shared or copy file with `loaded_by_claude: false` is an item with zero cost, used only by the duplicate-document check (0.2) | `doc:user-claude`, `doc:<slug>` (for example `doc:design-rules` for an imported `CFG/design-rules.md`, `doc:home-agents` for `~/AGENTS.md`) |
| Managed prose and settings | The managed location from 0.2 | `doc:managed-<file>`; never ablated or changed |
| Project prose | `CLAUDE.md`, `CLAUDE.local.md`, other tools' files Claude Code loads, `.claude/rules/**`, nested `CLAUDE.md` / `CLAUDE.local.md` files (all from `project-files.json`), and the files they import or reference (`instruction-files.json`) | `doc:proj-<repo>-<file>`; nested or imported: `doc:proj-<repo>-<dir-slug>-<file>` (directory path relative to the repo, `/` → `-`) |
| Parent prose | The `parents` list in `project-files.json`: one item per file, however many repos it applies to. `source: user` (it is in no repo's git), `tracked: null`, `applies_to`: the repo IDs | `doc:parent-<dir-slug>-<file>` (directory relative to `~`, `/` → `-`; for example `doc:parent-code-CLAUDE.md` for `~/code/CLAUDE.md`) |
| User skills | `CFG/skills/*/SKILL.md` (a directory without `SKILL.md` is not a skill; list it in `RUN/inventory/oddities.json`, one `{path, reason}` entry each) | `sk:user:<name>` |
| Plugin skills, agents, commands, hooks | The **installed** copy, because that is what runs today: the `installPath` that `CFG/plugins/installed_plugins.json` gives for the plugin. That path wins over every other version signal. If its `.claude-plugin/plugin.json` `version`, the `installed_plugins.json` version or the marketplace's version disagree, record all of them in `RUN/inventory/version-mismatch-<name>.txt` (informational; not drift). Diff `installPath` against another cache directory only when one exists whose manifest version equals the `installed_plugins.json` version (`diff -rq -x .in_use -x .DS_Store`), and append the result to that file; otherwise write "no second directory to diff". | `sk:<plugin>:<name>`, `ag:<plugin>:<name>`, `cmd:<plugin>:<name>`, `hk:<plugin>:<event>:<script>` |
| User agents, commands | `CFG/agents/*.md`, `CFG/commands/**/*.md` | `ag:user:<name>`, `cmd:user:<name>` |
| Project skills, agents, commands | From `project-files.json`: `.claude/skills/*/SKILL.md`, `.claude/agents/*.md`, `.claude/commands/**/*.md` in each repo in scope. Costs and usage exactly as for user ones. Record `tracked` (git tracks the file). | `sk:proj-<repo>:<name>`, `ag:proj-<repo>:<name>`, `cmd:proj-<repo>:<name>` (`<repo>` is the `config.repos` key) |
| Hooks | `CFG/settings.json` and `CFG/settings.local.json` → `.hooks` (event, matcher, command); the same in each repo in scope's `.claude/settings.json` and `.claude/settings.local.json`. `path` is the settings file that registers the hook; `sha256` is the hash of the hook entry (`jq -S -c` of the entry); `target` is the script path from its command (P2.5 broken-hook rule), with `target_exists`. `statusLine.command` is an item too | `hk:user:<event>:<script>`, from `settings.local.json`: `hk:user-local:<event>:<script>`; `hk:proj-<repo>:…`, `hk:proj-<repo>-local:…`; `hk:user:statusLine:<script>`. IDs must be unique (G1) |
| Permissions | `.permissions.allow/deny/ask` in the same user and project settings files. `path` is null and `sha256` is the hash of the rule string. The same rule often sits in both `settings.json` and `settings.local.json`; the `-local` IDs keep them apart. | `perm:<allow\|deny\|ask>:<rule>`, from `settings.local.json`: `perm:user-local:<allow\|deny\|ask>:<rule>`; `perm:proj-<repo>:<allow\|deny\|ask>:<rule>`, `perm:proj-<repo>-local:<allow\|deny\|ask>:<rule>`. IDs must be unique (G1) |
| MCP servers | With `jq`, from `CLAUDE_JSON` (`mcpServers`, and per-project entries under `projects`), each in-scope project's `.mcp.json`, and enabled plugins' manifests. Record name, type, and command or URL only; never print `env` or `headers` values. `path` is null and `sha256` is the hash of the server's JSON (computed, never printed). Do not run `claude mcp list`: it starts stdio servers and contacts remote ones. Entries under `CLAUDE_JSON.projects[<dir>].mcpServers` are private to the person and to that directory: `source: user`, counted under `mcp_servers.project` in the setup shape. Also list, by name only, the connectors this session shows in its deferred-tool list (claude.ai connectors), with the session's `cwd`, and add any the person names. On a fake machine, `SETUP_LAB_CONNECTORS` replaces the session's list (0.2). | `mcp:<name>`; from a repo's `.mcp.json`: `mcp:proj-<repo>:<name>`; from `CLAUDE_JSON.projects`: `mcp:local-<dir-slug>:<name>`; connectors: `mcp:connector-<name>` |
| Auto-memory | `CFG/projects/*/memory/*.md` | `mem:<project-slug>:<file>`. `<project-slug>` is the repo ID when the project directory's decoded path (Claude Code encodes it with `/` → `-`) is a repo in scope or inside one, else the decoded path's last component (for example `mem:r1:feedback_tokens.md`, `mem:scratch:MEMORY.md`); never the encoded absolute path. Its units for the contradiction check are `u:mem-<project-slug>-<file stem>#<nnn>` |

When 1.1 is done, replace the categories in `state.json.scope.include` and
`state.json.scope.exclude` with the item IDs they cover (0.2). If
`config.plugin_sources` is empty, set `state.json.scope.plugin_source` to `installed`
now: the installed copy is what runs, 1.4 is skipped, and there is nothing to ask.

Prose documents are split into units in P2; in P1 each document is one item. Project
items go through every later step exactly as user items do: classification and
hygiene (P2), enforcement (P3), fences (P4), the trigger screen and ablation (P7–P9;
project prose only where the person opted in, 0.2), and the flow scan (PF). They differ only in where a change is applied
(`08-apply-verify.md` §10.1).

### 1.2 Cost

- Plugin items, offline (the default): `claude plugin details` may sync the
  marketplace over the network and rewrite the plugin cache, which breaks the
  no-network and read-only rules. Unless `config.downloads.plugin_details` is `true`,
  do not run it. Read the installed files instead:
  `python3 -I "$RUN/harness/plugin_costs.py" --plugin <plugin> --marketplace <marketplace> --dir <installPath> --out "$RUN/inventory/plugin-costs-<plugin>.jsonl"`.
  It uses the same estimate as user items (characters ÷ 4: frontmatter `name` +
  `description` always-on, body on-invoke, 0 always-on when
  `disable-model-invocation: true`) with `cost_method: "chars/4 (offline, plugin files)"`,
  and prints the component counts that `reconcile.txt` compares against.
- Plugin items, when `config.downloads.plugin_details` is `true`:
  `claude plugin details <plugin>@<marketplace>` gives always-on and on-invoke tokens
  per component. Save the raw output to `RUN/inventory/plugin-details-<plugin>.txt`,
  with the `ls -la` of the plugin's cache directories before and after; a change to
  anything other than `.in_use` stops the phase and goes to the person. If the
  version it reports differs from the `installPath` version, `installPath` still wins
  and the difference goes in `version-mismatch-<plugin>.txt`.
- Skills with `disable-model-invocation: true` never enter the model's context; their
  always-on cost is 0 whatever `plugin details` lists.
- User skills/agents/commands: always-on ≈ characters of frontmatter `name` +
  `description` ÷ 4; on-invoke ≈ body characters ÷ 4. Record `cost_method: "chars/4"`.
- Prose documents: chars ÷ 4, counted as always-on only when the file loads at
  session start in its scope: user files and their imports; a repo's root
  `CLAUDE.md`, `CLAUDE.local.md`, `.claude/rules/**` and their imports; parent files
  (for sessions in the repos they apply to). Nested `CLAUDE.md` files load only when
  Claude works in that directory, and referenced files only when read: their cost
  is `on_invoke_tokens`. A copy that Claude does not load costs 0.
- Auto-memory: Claude Code loads a project's `MEMORY.md` (its first 200 lines) at
  session start in that project, and reads the other memory files only when needed.
  So `MEMORY.md` is always-on (chars ÷ 4 of those lines) for sessions in its project,
  and every other memory file is `on_invoke_tokens`. `cost_method: "chars/4"`.
- Hooks, permissions and `statusLine` are not model context: 0 and 0, with
  `cost_method: "n/a (not model context)"`.
- MCP servers that are not loaded in the auditing session (a project's `.mcp.json`,
  `CLAUDE_JSON.projects` entries for another directory): their tool names are not
  known offline. Record 0 with `cost_method: "not loaded in the auditing session"`.
- Deferred MCP and connector tools: the session lists their names even when no tool
  is loaded. Always-on ≈ characters of the listed names ÷ 4, per server, with
  `cost_method: "deferred-names chars/4"`.
- Fill `always_on_tokens` in `RUN/preflight/setup-shape.json` from these totals; P0
  leaves it empty because costs are computed here.
- Write `RUN/inventory/token-costs.md`: always-on total per source, and the top 15
  items by always-on cost.

### 1.3 Usage (over the window)

Count real invocations from transcripts, not from memory or descriptions. Exclude
sessions whose `cwd` starts with `WORK_ROOT` or `WORK_ROOT_REAL` (0.1 step 7; the
harness's own runs), not any `cwd` that merely contains `setup-lab`. Report uses in
automated sessions (`automated-sessions.json`) in a separate column; they show what a
script invokes, not what the person relies on.

`RUN/inventory/usage-events.jsonl` already holds them (`transcript_facts.py collect`,
0.1 step 7): one row per `Skill` call, `Agent`/`Task` call and slash command, with
`kind`, `name`, `sidechain`, `session`, `cwd`, `ts`, `automated` and `turn` (typed
messages in the session so far). Resuming or forking a session copies its earlier lines
into a new transcript file, so the script counts a call once, by its tool-use ID, and a
command once, by its message ID. Never count raw lines.

`command` events are slash commands the person started a session or turn with
(`/fe-kit:review` is stored inside a `<command-name>` tag); P0.7 uses them to credit
`Agent` calls to a flow. Aggregate `usage-events.jsonl`
into `usage-raw.txt` (counts per kind and name, main and sidechain, automated
sessions separate). A skill, agent or command name that matches a project item
counts for that item when the event's `cwd` is inside that repo; a name that matches
no item is listed under `unmatched` in `usage.json`, never dropped. A command name
matches `sk:` items first (a skill invoked as `/name` or `/plugin:name`), then `cmd:`
items; one that matches neither and is a Claude Code built-in (`clear`, `compact`,
`model`, `effort`, `config`, `cost`, `context`, `doctor`, `help`, `init`, `login`,
`logout`, `memory`, `mcp`, `permissions`, `resume`, `status`, `agents`, `hooks`,
`plugin`, `exit`, `export`, `rewind`, `usage`, `ide`, `add-dir`, `statusline`,
`output-style`, `review`, `security-review`, `pr-comments`, …) goes under `builtin`,
not `unmatched`. An agent name that matches no item and is a built-in agent
(`agent-names.txt`, 0.7: `general-purpose`, `Explore`, `Plan`, …) goes under
`builtin` too. Slash-command counts go in each item's `usage.commands`.

Slash-command use comes from `CFG/history.jsonl`, whose `timestamp` is epoch
milliseconds (a number), so compare against a cutoff in epoch ms. The pattern matches
a command name only; a plain `startswith("/")` also counts pasted file paths such as
`/Users/…`. `history.jsonl` often reaches further back than the transcripts; use the
same window anyway so the counts are comparable:

```bash
jq -r --argjson c "$CUTOFF_MS" '
    select((.timestamp // 0) >= $c) | (.display // "")
    | select(test("^/[a-z][a-z0-9:_-]*( |$)")) | split(" ")[0]' "$CFG/history.jsonl" \
| sort | uniq -c | sort -rn > "$RUN/inventory/usage-commands-raw.txt"
```

These two sources overlap: a command typed in a session appears in both. Use the
transcript `command` events for `usage.commands` and `history.jsonl` only to
cross-check (or alone, when transcripts are shorter than the window).

Merge into `RUN/inventory/usage.json` keyed by item ID. Items with zero uses are not
automatically cut — a rarely used skill can still be valuable — but zero use is
recorded and shown at G2 and G10.

Check a sample before trusting the counts: pick min(3, number of events in
`usage-events.jsonl`) counted invocations and have a `haiku` `setup-lab:mined-reader`
subagent open the transcript lines and confirm they are real. Write one line per check
to `RUN/inventory/usage-spotcheck.md` (`confirmed` or `not confirmed`). With zero
events there is nothing to check: write the single line `no usage to check (0
invocations)` and spawn no subagent. Never write a `confirmed` line for an event that
was not opened.

### 1.4 Drift between installed and source

Skip this section if `config.plugin_sources` is empty. For each enabled plugin whose
source is a `SRC` (its directory inside `SRC` comes from that source's
`.claude-plugin/marketplace.json`):

```bash
diff -rq "<installed copy from 1.1>" "$SRC/<plugin directory from marketplace.json>" \
  -x evals -x results -x .git -x node_modules -x .in_use -x .DS_Store \
  >> "$RUN/inventory/drift-<name>.txt"
```

Also compare the `version` fields. Only this section writes `drift-*.txt` files; a
version disagreement inside the plugin cache goes in `version-mismatch-*.txt` (1.1).
If anything differs, the experiments (which load plugins from `SRC` copies) will test
something other than what the person runs today. Ask the person to choose, record the
answer verbatim in `state.json.gates.G1.approval`, and set
`state.json.scope.plugin_source` (`SRC` or `installed`); with no drift it is `SRC`.
With no `SRC` at all, 1.1 already set it to `installed` and nothing is asked:

- **Audit `SRC`** (recommended when they intend to change `SRC` anyway): the usage
  numbers describe the installed version; note that in the report.
- **Audit the installed copy**: build variants from the installed copy (1.1) instead
  of `SRC`.

Do not reinstall or bump a plugin version yourself.

### 1.5 Name collisions

List every name that appears in more than one source (for example a user skill
`sk:user:create-pr` and a plugin skill `sk:<plugin>:create-pr` with the same name).
For each, record which one the session shows and the diff between the two files.
Output `RUN/inventory/collisions.md`. These feed P2 hygiene and the P7 collision groups.

### 1.6 Feasibility: is a full audit possible, and worth it?

Before any spend, decide with the person whether to run the full audit, a part of it,
or only the free part. Small or new setups cannot produce trustworthy verdicts, and
a person should hear that now, in plain words, not at P5 in task-bank terms.

```bash
python3 -I "$RUN/harness/feasibility.py" check "$RUN"
```

It writes `RUN/inventory/feasibility.json` and `feasibility.md` from the inventory,
usage, sessions, transcript window, repos and ceiling: the measured facts (testable
skills and agents, prose always-on tokens and the prose groups they make, window
days, typed sessions, git repos in scope, replayable real-task candidates — typed
sessions whose `cwd`, or whose `repo` for a workspace folder, is inside a git repo in
scope), and a verdict:

| Verdict | When | Recommended mode |
|---|---|---|
| `impossible` | No git repo in scope, or real candidates plus `task_bank.handpicked_max` (20) cannot reach the non-synthetic share the bank needs | `triage-only`; partial and full cannot run |
| `not-worthwhile` | Fewer than `feasibility.min_factors` (4) testable factors, fewer than `feasibility.min_typed_sessions` (20) typed sessions, or fewer than `feasibility.min_window_days` (14) days of transcripts | `triage-only` |
| `full-over-ceiling` | Worthwhile, but the full audit's low cost estimate is above `config.budget.ceiling_usd` | `partial` if its smallest form (fixed runs plus one item or one flow) fits the ceiling; otherwise `triage-only`, with what partial would need |
| `full-possible` | None of the above | `full` |

The recommended mode never has a low estimate above the ceiling, and `feasibility.md`
lists the smallest ceiling each mode needs. Prose groups are estimated with the
2.4 grouping rule (one topic per group; at most 8 units or 600 tokens, whichever
allows more units), counting units and H2 topics in the documents themselves, not
from tokens alone. With fewer than `feasibility.min_factors` factors, `full` skips
P8 and confirms each factor in P9 (`07-screens-confirmation.md` §P8). The screen and
the confirmation count the same factors: above 31, skills and agents are grouped
(`07-screens-confirmation.md` §Factors) and a group is confirmed as one item.
Confirming the members of a kept group one by one costs extra; `feasibility.md` states
the worst case next to the table.

**A concrete partial audit.** `feasibility.md` ends with a plan: the named items and
flows that fit 80% of the ceiling at the low estimate (the run stops to ask there), and
the total runs, cost range and days. When nothing fits, it shows the top 3 items as an
example and what they would need. Items are ranked by always-on tokens, main-thread
uses and contradictions. A prose item is one H2 section of a document (`doc:user-claude
§ Git Control`); a section copied into another file is listed once, with the others in
`also_in`. Before P2 the contradictions are only possible ones, from
`contradiction_pairs.py`: use them to choose, never report them as findings. After P2.5,
re-run `feasibility.py check` so that confirmed contradictions count, and at G2 offer
the person the updated list. A named section becomes its P2.4 groups; record their IDs
in `state.json.mode.items` then.

For each mode it gives the estimated headless runs and a cost range (runs ×
`feasibility.run_usd_low` to `feasibility.run_usd_high`; a planning assumption, not a
price) and, for `full`, the wall-clock days at `feasibility.run_minutes` per run:

| Mode | Phases | What the person gets |
|---|---|---|
| `triage-only` | P0–P3, then the report and the shareable summary (`08-apply-verify.md` §Stopped runs) | Inventory with costs and usage, hygiene fixes (duplicates, stale references, broken hooks, contradictions), enforcement of irreversible-action rules. No ablation, no verdicts. P3's deny-rule tests are the only headless runs (about 2 per rule); with no API key, hooks are still tested offline and deny rules are offered untested, labelled so |
| `partial` | P0–P3, then P4–P7 and P9 only for the items the person names, PF only for the flows they name; P8 is skipped (named items go straight to P9), P6 and P11 run in full | Verdicts for the named items and flows only |
| `full` | Every phase | Verdicts for every testable item, and PF for every flow in scope |

Show the person `feasibility.md` as it is: the verdict, the reasons, and the three
modes with runs and cost ranges. Say the verdict plainly, for example: "A full audit
would take about 1,500 headless runs and cannot give trustworthy verdicts at your
setup's size (1 testable factor, 8 typed sessions over 5 days). I recommend the
triage-only audit, which costs nothing on your API key. Re-run when you have at least
4 skills, agents or rule groups and a few weeks of sessions." Ask them to choose a
mode (one question). For `partial`, offer the plan's list and its run count, and ask what to add or
drop. Record their words in
`state.json.approvals` (`topic: mode`) and the choice in `state.json.mode`
(`name`, `items`, `flows`, and `verdict` copied from `feasibility.json`). Never offer
`partial` or `full` on an `impossible` verdict. If they choose `partial` or `full`,
ask now whatever 0.5 deferred (downloads, 0.8 per repo) and, with a ceiling of 0, a
ceiling above 0. A person may still choose `full` on
`not-worthwhile` or `full-over-ceiling`; say what it costs and that the ceiling stops
the run at 80%.

### G1 checklist

| Check | Evidence |
|---|---|
| Item counts per source match an independent count (`ls`/`find` vs `items.jsonl`; for plugins, `find "$installPath"/skills -name SKILL.md`, `"$installPath"/agents/*.md` and `"$installPath"/commands` plus any extra component paths in its `plugin.json`, never `plugin_costs.py`'s own summary). `gatecheck.py` recounts user skills, agents and commands, memory files and each enabled plugin's components on disk itself; `reconcile.txt` is your own count and explanation, not the evidence | `items.jsonl`, the files on disk, `RUN/inventory/reconcile.txt` |
| Every file in `project-files.json` (parents included) and in `instruction-files.json` has an item, every project setting, permission and `.mcp.json` server has an item, and every non-managed `doc` and `memory` item's file is in `RUN/backup/files.txt` | `RUN/preflight/project-files.json`, `RUN/preflight/instruction-files.json`, `items.jsonl`, `RUN/backup/files.txt` |
| Every item has a unique ID, path (null for `permission` and `mcp` items), source, sha256, always-on and on-invoke cost | `items.jsonl` validated by a script (no missing fields, no duplicate ID) |
| `always_on_tokens` filled in the setup shape | `RUN/preflight/setup-shape.json` |
| Usage computed over `state.json.env.transcript_window_days`, automated sessions separate, exclusions stated, and min(3, invocations found) spot-checks confirmed; with 0 invocations, `no usage to check` and no `confirmed` line | `usage.json`, `usage-events.jsonl`, `usage-spotcheck.md` (one line per check: `confirmed` or `not confirmed`) |
| With no `SRC`: `state.json.scope.plugin_source` is `installed` (no question). With a `SRC`: drift recorded (1.4), `plugin_source` is `SRC` or `installed`, and the person's choice recorded if drift exists | `drift-*.txt`, `state.json.scope.plugin_source`, `state.json.gates.G1.approval` |
| Collisions listed | `collisions.md` |
| Feasibility verdict recomputed by `feasibility.py` and equal to the stored one; the person chose a mode the verdict allows (never `partial` or `full` on `impossible`; `partial` names items or flows), in their words; for `partial` or `full`, nothing is still `deferred` and the ceiling is above 0 | `feasibility.json`, `feasibility.md`, `state.json.mode`, `state.json.approvals` (`topic: mode`), `audit-config.yaml` |
