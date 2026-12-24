# P10 Recommendations, P11 Apply and verify, Restore

## P10 Recommendations

Goal: turn verdicts into a concrete change set the person can approve item by item,
with the evidence next to each change.

### 10.1 Choose an action per item

Go down the ladder and take the first action that fits. Prefer actions that remove
always-on text or move it somewhere it is checked or loaded only when needed.

| Verdict / situation | Action |
|---|---|
| `ABSORBED`, `leans_helpful` false | Delete. Show the largest *S* its interval does not exclude. |
| `ABSORBED`, `leans_helpful` true | Show it as "ABSORBED — leans helpful", with *S*, its 90% interval and the largest *S* not excluded. Propose deletion separately from every other change: it is never part of an "approve all" and needs its own explicit approval naming the item. With no such approval, keep it. |
| `HARMFUL`, fence shows no real failure behind it | Delete. |
| `HARMFUL`, fence shows a real failure (it was added for a reason) | Draft a narrower rewrite: scoped to the situation in the fence, no absolutes, with the reason in one clause. Test the rewrite as a new item on the original trigger and bystander sets (P9 protocol). Recommend it only if it comes out `KEEP`; otherwise recommend deletion and say the failure may return. |
| `KEEP`, deterministic (same steps every time) | Move into a script or hook; keep a one-line pointer if the model must know it exists. |
| `KEEP`, a `PROCEDURE` in prose | Move into a skill whose description says when to use it. Re-run P7 on the new skill. |
| `KEEP` skill with body over 500 lines | Split: `SKILL.md` keeps the flow; detail moves to linked reference files. Verify with P7 (still fires) and a non-inferiority test against the original. |
| `KEEP` skill whose tool outputs are large | Hand the large output to a cheaper subagent that returns a summary. Verify non-inferiority and report the cost change. |
| `KEEP` prose group | Propose a shorter merged rewrite; recommend it only if non-inferior to the original group. |
| `TRADEOFF` | No recommendation; show both numbers and let the person choose. |
| `NOT_FIRING` with an accepted new description | Replace the description. |
| `NOT_FIRING`, no description fixed it | Delete, or (if its content is valuable and short) put a compact index of it in always-loaded context. The person decides. |
| `INCONCLUSIVE` | The person decides: keep, or cut-and-watch (reversible items only). |
| P8 cut-and-watch candidates | The person decides: keep, or cut-and-watch. |
| `ENFORCED` guard prose | If P8 showed no effect, delete the prose; the mechanism stays. Guard mechanisms are never cut-and-watch. |
| Collision (P7) | Sharpen both descriptions, or merge the two items. Test with P7. |
| Change to a project file that git tracks (`tracked` in `items.jsonl`) | Write the patch to `RUN/changes/<item-id>.patch` and tell the person it changes the repo for everyone who uses it; they apply it through their own PR. Never edit the file in their checkout. An untracked project file (such as `.claude/settings.local.json`) is changed like `CFG`. |
| Change to an instruction file another tool reads (`config.instructions.shared_files`, relation `shared`; P0.2) | None to the file itself; offer only the P0.2 option to stop Claude sessions loading it. A `copy` gets the same change as its counterpart, if the person wants the copy to follow. |
| PF result per flow (GF2) | As `11-subagent-fidelity.md` §Recommendations says: an `ADOPT` contract or tier change becomes a patch; `TRADEOFF` goes to the person; anything else changes nothing. |

Every rewrite, split or merge you recommend has been tested. An untested rewrite is
listed under "not yet tested" and not recommended.

### 10.2 The change set

- Changes to a `SRC`: made in its worktree from G2 (`state.json.src_worktrees`; or a
  new worktree on a branch the person names), left uncommitted unless the person asks
  you to commit. Plugin versions are not bumped.
- Changes to `CFG` (and to instruction files that are not `shared`): written as patch
  files in `RUN/changes/<item-id>.patch`, not applied yet. Each records the sha256 of
  the file it was built against.
- Each change references its item ID and verdict.

### 10.3 The report

Fill `templates/report.md` into `RUN/report/report.md`:

1. Summary: always-on tokens before → after (projected), counts per verdict, spend,
   what is not covered (including "untestable in harness" items).
2. Validity: G6 results (controls, A/A, position bias, judge agreement), deviations,
   the transcript window, task provenance per set (real, hand-picked, synthetic) and
   any verdict that changes without synthetic tasks, tasks with transcript-only
   references and whether any verdict changed without them, drop rates, model(s) the
   results hold for.
3. Per item: verdict, the numbers (n, *S* and interval per task set, *S* and n per
   provenance, primary objective deltas), fence (why it existed), proposed action,
   tokens saved.
4. Hygiene and enforcement already applied (G2, G3).
5. Decisions needed: each `TRADEOFF`, `INCONCLUSIVE`, cut-and-watch candidate,
   collision.
6. Subagent fidelity (if PF ran): per flow, adherence rate per role with n and
   interval, each comparison's outcome, the cause diagnostics, and flows or flow types
   skipped.

Write it for the person, plainly, with numbers. No verdict without its n.

### 10.4 Shareable summary

The report is for the person and stays under `LAB`: it names items, quotes units and
cites tasks. Teammates comparing setups get only the report's **Shareable summary**
section (between its `shareable:start` and `shareable:end` markers in
`templates/report.md`), and only after it passes the scrubber.

1. Fill it from artifacts, not from memory: `RUN/preflight/setup-shape.json` for the
   setup's shape, `verdicts.jsonl` joined with `units.jsonl`/`items.jsonl` for the
   verdict counts per item class, `runs.jsonl` and judge records for run counts and
   token totals, gate files for pass/fail, `fidelity/results.jsonl` per flow type.
   Only counts, rates with their n, verdicts by item class, pass/fail, token totals,
   the model ID and setup-shape numbers. No item or flow names, no prompt text, code,
   file paths, repo or plugin names, people's names, or secrets. Free text is not
   allowed; the scrubber accepts only the template's own words.
   The **Run status** rows are required in every summary, finished or not: `Run mode`
   (`full`, `partial` or `triage only`, from `state.json.mode`), `Phase reached`
   (`P0`–`P11` or `PF`, the last phase whose gate passed) and `Stopped because` (one
   of the template's fixed reasons: `completed` for a finished full or partial run).
   The scrubber fails a summary without them, so a run that stopped early can never
   pass for one that ran and found nothing.
2. Run the scrubber from this skill's directory. It reads the confirmed config and the
   inventory to learn the repo, plugin, source and item names it must not see:

   ```bash
   python3 -I scripts/scrub_summary.py --report "$RUN/report/report.md" \
     --template templates/report.md --config "$RUN/audit-config.yaml" \
     --items "$RUN/inventory/items.jsonl" --tasks "$RUN/tasks" \
     --state "$RUN/state.json" --out "$RUN/report/shareable-check.json"
   ```

   With `--state` it also checks that the run-status rows equal `state.json` (mode,
   `stop.phase_reached`, `stop.reason`; no `stop` means `completed`) and agree with
   each other: `completed` only for a full or partial run at P11, and a triage-only
   run reaches at most P3. A run stopped before P5 has no `RUN/tasks`; with `--state`
   the scrubber skips the missing directory and says so, so the same command works for
   every run.

   It fails on any word outside the template's vocabulary, a path, URL, email, code
   block or inline code, a secret pattern, an inventory item ID or name, a repo,
   plugin or marketplace name from the config, and any six-word run from a task
   prompt. Fix every finding by removing the text (never by adding words to the
   template), and re-run until it reports zero findings.
3. Write the passing section, alone, to `RUN/report/shareable-summary.md`. Tell the
   person that this file is the only output meant to be shared, that sharing it is
   their choice, and that it should be read once before it goes anywhere. Never send
   or post it yourself.

### Stopped runs

A run that ends before P11 — `triage-only` after G3, the person stopping, a stop
condition that the person decides not to resolve, or a budget stop — still gets a
report and a shareable summary, so the person has something to keep and the team
something to compare:

1. Set `state.json.stop.phase_reached` and `state.json.stop.reason` (the scrubber's
   reasons: `triage only chosen`, `setup too small`, `no git history`, `no API key`,
   `budget reached`, `stop condition`, `person stopped`). For a triage-only run, the
   reason follows the 1.6 verdict, so teams count the same run the same way:
   `setup too small` when it was `not-worthwhile`, `no git history` when it was
   `impossible`, and `triage only chosen` only when the verdict allowed more. The
   scrubber enforces this with `--state`.
2. Write `RUN/report/report.md` from `templates/report.md` with what exists:
   the inventory and its costs and usage (P1), the feasibility verdict and why (1.6),
   the hygiene table and what was applied (P2), and enforcement (P3) if reached. A
   section from a phase not reached says "not run"; every count or cell from such a
   phase is `not run`, never `0`.
3. Fill the shareable summary the same way (setup shape and run status from
   artifacts; verdict, fidelity, harness and volume cells `not run`), run the scrubber
   as in 10.4 (the same command, `--state` included), and write
   `RUN/report/shareable-summary.md` when it passes.
4. Run the end-of-run cleanup (§Cleanup). `state.json`: `next_action: "none"`.

### Cleanup

The one step that deletes the audit's scratch data, at the end of every run (11.4,
§Stopped runs) and never in between (`SKILL.md` rule 6):

1. List what would be removed, with sizes (`du -sh`): `WORK` (the per-run scratch
   directories: cache-build clones, enforcement test repos, anything `run.py` left
   after a crash), `LAB/snapshots/` if the run made snapshots, and stale worktrees
   under `LAB/worktrees/` whose PR the person says is open. Show `CACHE` separately:
   later runs reuse it.
2. Ask the person, one question for the list: delete all, delete some (they name
   which), or keep. Record their words in `log.md`.
3. Delete only what they approved, each path written out literally in its own
   command (no variable in the path), or give them the commands to run. Report free
   disk afterwards.

### G10 — approval

Present the report. Ask for approval per item, or for all with named exceptions.
"All" never covers an "ABSORBED — leans helpful" item: ask about each of those
separately, one question per item, after the batch. Record verbatim in
`state.json.gates.G10.approval`, with the list of approved item IDs and, for each
leans-helpful item, its own approval words.

### G10 checklist

| Check | Evidence |
|---|---|
| Every P9 verdict appears in the report with its n and intervals per task set | `RUN/report/report.md`, `verdicts.jsonl` |
| GF2 passed, or PF out of scope; every PF result appears with its n and intervals | `RUN/gates/GF2.json`, `RUN/fidelity/results.jsonl`, `report.md` |
| Every recommended rewrite, split or merge has a test result; untested ones are listed as "not yet tested" | `RUN/candidates/*/eval.md`, `report.md` |
| Every change references its item ID and verdict, and records the hash of the file it was built against | `RUN/changes/*.patch`, `SRC` worktree diff |
| Approval recorded verbatim, with the approved item IDs | `state.json.gates.G10.approval` |
| Every leans-helpful item proposed for deletion has its own approval naming it, separate from any batch approval; the others are kept | `verdicts.jsonl` (`leans_helpful`), `state.json.gates.G10.approval` |
| Shareable summary passes the scrubber with zero findings, and the shared file equals the report's section | `RUN/report/shareable-check.json`, `RUN/report/shareable-summary.md`, `report.md` |

---

## P11 Apply and verify

### 11.1 Apply

1. Fresh backup of everything the approved changes touch (same procedure as P0.3,
   including its `COPYFILE_DISABLE=1` tar line), into `RUN/backup-p11/`, verified.
2. For each file a change touches, its live sha256 must equal the one the change was
   built against (for `CLAUDE_JSON`, the hash of its `mcpServers` value). If not,
   rebuild the change against the current file and ask again. Write the comparison to
   `RUN/results/apply-check.txt`.
3. Apply approved patches to `CFG` (and to instruction files that are not `shared`,
   and untracked project files); leave patches to git-tracked project files for the
   person's PR. Delete a leans-helpful item only if G10 holds its own approval;
   apply approved `SRC` changes in their worktrees. For an approved PF change whose files
   another approved change also touches, run the merge re-check in
   `11-subagent-fidelity.md` §Recommendations before going on.
4. Build `baseline-new.json` and its variant.

### 11.2 Held-out regression

New config vs old (pre-P11 baseline) on the **held-out** set, which has not been used
since P5: `task_bank.heldout_tasks` (48) tasks × `regression.heldout_reps` (2), judged
pairwise in both orders, with objective metrics. Pass: non-inferiority at
`regression.delta_ni` as defined in `06-statistics.md`. If the person approved the
fallback at G5, this is the gross-regression check at `regression.fallback_delta_ni`,
and the report says so. Report the always-on token reduction either way.

If it fails:

- If the point estimate of *S* is at least 0.5 − `regression.delta_ni`, the check was
  underpowered rather than evidence of harm. Report that, and ask the person whether
  to keep the changes or revert them.
- If the point estimate is below 0.5 − `regression.delta_ni`, find the cause by
  bisection on non-held-out bystander tasks (so the held-out set is not used for
  selection): revert half of the approved changes by group, re-test, keep halving
  until the change set that causes the regression is found. Propose reverting it; the
  person approves (verbatim in `state.json.gates.G11.approval`); re-test the final
  config once on the held-out set.

### 11.3 Cut-and-watch

For each approved cut-and-watch item, record in `RUN/watch.jsonl`: item ID, the
removed text (so it can be restored exactly), the **watch signal** (the failure from
its fence, in a form you can search for in transcripts), and the window
(`watch.window_days`). At the end of the window — via the loop's L7, or the person
running `/setup-lab:setup-audit status` — search new transcripts for the signal with
a `setup-lab:mined-reader` subagent. A recurrence → propose restoring the item, with
the transcript reference.

### 11.4 Close out

- Tell the person that changes in `SRC` reach their real sessions only after they
  release and reinstall the plugin, and that version numbers are theirs to choose.
- Each `SRC` worktree stays until the person tells you its PR is open; then remove it
  with `git -C "$SRC" worktree remove <path>`.
- Run the end-of-run cleanup (§Cleanup): it lists `WORK` and any snapshots with
  their sizes and asks before deleting. `CACHE` is shared by later runs: show its
  size and ask whether to keep it; delete it only if the person says so. Report free
  disk.
- Update the report with the regression result and the watch list, and re-run 10.4 on
  the final report.
- `state.json`: all phases done, `next_action: "none"`.

### G11 checklist

| Check | Evidence |
|---|---|
| Backup before apply, verified | `RUN/backup-p11/verify.txt` |
| Live hashes matched before apply | `RUN/results/apply-check.txt` |
| Every applied PF change was approved at G10; merged PF files passed the merge re-check | `state.json.gates.G10.approval`, `RUN/fidelity/merge-recheck.md` |
| Held-out regression passed, after any reverts the person approved | `RUN/results/regression.md`, `state.json.gates.G11.approval` if reverted |
| Watch list recorded with signals and windows | `watch.jsonl` |
| Report final; shareable summary re-scrubbed with zero findings | `RUN/report/report.md`, `RUN/report/shareable-check.json` |
| Cleanup listed and asked; `WORK` and `CACHE` deleted or kept, as the person answered | `df` output and the answer in `log.md` |

---

## Restore

Use when an applied change must be undone, or the person asks. Tell the person which
files will change before restoring anything. The commands use the P0 backup; to
restore a later state, substitute `backup-g3/` or `backup-p11/`. All three were made
with paths relative to `/` (P0.3). Paths are real paths: a skill that is a symlink is
restored where the link points, and the link itself is left alone. If a link was
removed or replaced, recreate it from `RUN/backup/links.txt` (link path, tab, target).

See which live files differ from the backup:

```bash
(cd / && shasum -a 256 -c "$RUN/backup/manifest.sha256" 2>/dev/null | grep -v ': OK$')
```

Restore named files, or everything except `CLAUDE_JSON`, then re-verify:

```bash
umask 077
tar -xzf "$RUN/backup/config.tar.gz" -C / <path-relative-to-/> …
# or: tar -xzf "$RUN/backup/config.tar.gz" -C / --exclude '*/.claude.json'
(cd / && shasum -a 256 -c "$RUN/backup/manifest.sha256" 2>/dev/null | grep -v ': OK$')
```

`CLAUDE_JSON` also holds Claude Code's live state, so never restore it whole.
Restore only its `mcpServers` value. Give these commands to the person to run with
every Claude Code session closed (a running session rewrites the file), and do not
print the file:

```bash
umask 077; new=$(mktemp "${CLAUDE_JSON}.XXXXXX")
tar -xOzf "$RUN/backup/config.tar.gz" "${CLAUDE_JSON#/}" \
  | jq --slurpfile cur "$CLAUDE_JSON" '$cur[0] + {mcpServers: .mcpServers}' > "$new" \
  && mv "$new" "$CLAUDE_JSON"
```

The backup copy streams from the archive into `jq` and is never written out, so
there is no temporary directory to delete.

`SRC`: the person's checkout is never changed by the audit, because all `SRC` work
happens in a worktree. To drop the audit's changes to a source, remove its worktree
(`git -C "$SRC" worktree remove <path>`); deleting its branch is a separate step that
needs the person's go-ahead. If the person's own uncommitted work was lost some other
way: `git -C "$SRC" apply "$RUN/backup/src-<sid>-uncommitted.patch"` and
`tar -xzf "$RUN/backup/src-<sid>-untracked.tar.gz" -C "$SRC"`.

After any restore, re-run P1.1–1.2 for the touched items and record the restore in
`log.md`.
