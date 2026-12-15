# Handoff: SQ7g2a · `/code-review high` of PR #91 before merge (board-writes)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this
file. The session runs `/code-review high 91` and reports to Rich. It doesn't
merge, and it fixes nothing without Rich's go-ahead.

Gate: PR #91 open, head `205d056` or a later commit, merge state `CLEAN` and
CI passing (`gh pr view 91 --json mergeable,mergeStateStatus,headRefOid`;
`gh pr checks 91`). No other board-writes unit in flight. If the head has
moved, read the new commits first and say what changed. Work in the
`feat/board-writes` worktree (`.claude/worktrees/board-writes`), fast-forwarded
to `origin/feat/board-writes`.

## Context

PR #91 builds SQ7g2a (ledger N51), the first half of SQ7g2's split (N50). Once
an Attempt's container has exited, the supervisor imports the bundle its agent
handed over (`.squadra/commits.bundle`) into
`refs/squadra/quarantine/<item>/<attempt>` in `FLEET_HOME`. It then counts the
commits there against the recorded base commit. The host never opens the
workspace as a repository. Three commits:

- `479cb52` feat: the import, the verification Engine, the dry-run import,
  finalize retention, and the tests (new file `tests/test_workspace_import.py`);
- `24144f3` docs: the Quarantine ref glossary entry and settled row, ADR-0002
  §3, and ledger N51;
- `205d056` docs: the ledger row names PR #91.

The building session ran ruff, the format check, pyright strict (0 errors) and
pytest (1284 passed, including the hermetic shell test). CI passed on both
pushes. It also did a mutation check: with the no-follow guards removed, both
symlink tests fail. No review has run yet.

Read before reviewing:

- `CLAUDE.md`, whose hard invariant is no silent broadening in claim, reap or
  finalize. The import is security-sensitive host-side git on agent-written
  input.
- `docs/board-writes/LEDGER.md`: note N51 in full; notes N43, N45 and N50;
  rows SQ7g2a, SQ7g2b, SQ7g3, SQ7g5, SQ10 and SQ12.
- `docs/board-writes/handoffs/SQ7g-workspace-import.md`, section "SQ7g2a"
  (the spec the PR was built against) and its Names section.

## The review

1. Run `/code-review high 91`.
2. **Check the PR against the spec.** Go through the SQ7g2a section item by
   item: the import's order, the dry-run seam, retention, the words, ADR §3
   and the test list. Report anything missing or built differently. N51's
   "Recorded choices" lists the deliberate differences:
   - the `import_commits(item_id, attempt, branch, workspace)` signature;
   - the result types live in `workspace.py`, not `domain.py`;
   - the names Eric didn't give (`verify_quarantined_tip`,
     `quarantine_prefix`, `copy_bundle`, `run_git`);
   - the dry run copies into a temp directory and doesn't apply the root
     refusal;
   - `commits_present` is replaced under dry run;
   - `delete_quarantine(item_id)` and `finalize(item_id, workspace, project)`
     drop the attempt number.

   Judge whether each is sound. Don't treat it as a defect just because it
   differs from the handoff's wording.
3. **Don't re-raise a ruled decision as a defect.** Note one only if the code
   contradicts it. Ruled:
   - 2b, the bundle transport (N43);
   - an exit with no bundle keeps no commits (N43);
   - the ref is keyed by Attempt (N42, N50);
   - retention: finalize deletes the Increment's refs, otherwise a human does;
   - between the halves, relinquish, timeout and egress-escalate import
     nothing, and the resumable exit is SQ7g2b's (N50);
   - in the contained flow every Attempt is 1 and `last_error` is written
     nowhere (N50);
   - Eric's names and causes, confirmed as given (N50);
   - the ADO adapter is frozen (N49);
   - the glossary's Relinquish entry still says "archives the worktree" until
     SQ12.
4. **Known findings.** Already recorded in N51 as found, not fixed. Report
   these as known, not new:
   - the bundle copy has no size bound;
   - the import fetch doesn't set `fsckObjects`;
   - `git_host.py` and README § Host-side git hardening still name the
     `base..HEAD` count (SQ7g3);
   - the runner-skill template (SQ7g5);
   - SQ12 has no handoff.
5. **Look hardest at:**
   - **`workspace.copy_bundle` and `_copy_out`:**
     - the `openat` chain with `O_NOFOLLOW` on macOS and Linux;
     - the `lstat` to `fstat` inode comparison;
     - descriptor closing on every path;
     - `os.write`'s return value is ignored. A short write would leave a
       truncated copy. Suspected by the building session after the PR
       opened, not verified; confirm it or rule it out;
     - a hardlinked bundle (`st_nlink` isn't checked);
     - the copy's mode and `O_EXCL` after the unlink.
   - **`BundleWorkspaceAccess.import_commits`:**
     - the step order (root, delete the ref, copy, fetch, read the tip back,
       delete the copy);
     - every failure path leaves no ref behind, and `_delete_ref`'s result
       is ignored on the failure paths;
     - only `refs/heads/<branch>` can land;
     - no git runs with the workspace as `work_dir` or as a repository
       argument;
     - the copy path is absolute.
   - **`supervisor._import_and_verify` and `_read_commits_present`:**
     - the import runs on every tick an Attempt's container is exited;
     - the workspace path is re-derived through `_workspace_for` (is
       `workspace_record_refusal` still the guard for that path?);
     - `merge-base --is-ancestor` exit codes;
     - only validated SHAs reach the git argv.
   - **`dry_run.DryRunWorkspace.import_commits` and
     `_dry_run_commits_present`:** can a dry-run tick write anything to
     `FLEET_HOME` or `fleet_root` now? Do the exhaustiveness test and the
     `TickSeams` and `dry_run_seams` docstrings still hold?
   - **`cleanup.DeterministicCleanup.delete_quarantine`:**
     - the `for-each-ref` prefix with its trailing slash;
     - every delete is tried, and the partial-result retry still works;
     - the new `list_refs` seam's default.
   - **The tests:**
     - do they prove what they claim? In particular the same-key tick test
       and "target never read";
     - do they pass when run as root? `geteuid` is injected; check every
       construction site.
   - **The `CLAUDE.md` rules:** no Claude trailers on the three commits or in
     the PR body; type-prefixed subjects; strong typing.
6. Run the validation in `CLAUDE.md`.

## After the review

- Report the findings to Rich, most severe first, each with a concrete failure
  scenario. Say plainly if there are none.
- Fix nothing without Rich's go-ahead. If a finding contests a ruling (N43,
  N45, N50) or one of N51's recorded choices, offer `/ask-juval` (design) or
  `/ask-eric` (names) before any fix.
- If fixes are made:
  - commit them on `feat/board-writes` with type-prefixed subjects and no
    Claude trailers;
  - record them in N51 (a "Review fixes" bullet), or in N52 if they're a new
    decision;
  - push, then confirm PR #91 is still `CLEAN` with CI passing.
- Don't merge. Rich merges by merge commit, after rebasing onto `main` if it
  has moved (`CLAUDE.md`).

## Wrap-up

Add a session-log row ("PR #91 review") with the outcome. In its handoff
column, write "SQ12 next (N50; its handoff not yet written); gate: PR #91
merged".
