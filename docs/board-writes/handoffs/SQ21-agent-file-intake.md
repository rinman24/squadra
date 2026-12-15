# Handoff: SQ21 · bounded intake of agent-written files (board-writes)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this
file. The session builds row SQ21: the host stops trusting the size and shape
of the two files an agent hands it, `.squadra/commits.bundle` and
`.squadra/outcome.json`.

Gate: the PR carrying this handoff merged on squadra `main`, and no other
board-writes unit in flight (the dependabot PRs #13 and #14 don't count).
Order: SQ12 → SQ21 → SQ7g2b. SQ21 needs only SQ7g2a, so Rich may run it before
SQ12. Fetch first, then fast-forward the `feat/board-writes` worktree
(`.claude/worktrees/board-writes`) to `origin/main`. GitHub deletes the branch
on merge; if it's gone, recreate it from `origin/main` under the same name. If
it can't fast-forward, stop and tell Rich.

## Why

The tick is shared, so a file that fills the disk or raises in one Increment's
gather stops finalize and reap for the whole fleet. Ruled by Rich 2026-12-15
(N53) as a precondition for gswa-backend's first live run.

Read first:

- `CLAUDE.md` (hard invariant: no silent broadening in claim, reap or
  finalize); `docs/board-writes/LEDGER.md` row SQ21, note N53, and N51 and N52
  for the import as built.
- board-knowledge `sessions/2026-12-15-juval-pr91-review-residuals.md` and
  `2026-12-15-eric-bundle-size-cause.md`, in full. Both are binding.
- `handoffs/SQ7g2a-review-residuals.md` for the two review findings, verbatim.
- `src/squadra/workspace.py` (`NoCommitsCause`, `copy_bundle`, `_copy_out`,
  `BundleWorkspaceAccess.import_commits`, `_fetch`), `manifest.py`
  (`read_manifest`), `dry_run.py` (`DryRunWorkspace.import_commits`),
  `supervisor.py` (`_gather`), `constants.py`, and ADR-0002 §3.

## Build

1. **The bundle's size cap.** One constant in `constants.py`. `copy_bundle`
   refuses when `held.st_size` is over it, and `_copy_out` also counts what it
   reads and stops past it, leaving no copy. Exactly at the size cap is
   accepted. No `st_blocks` check: a sparse file shows its full size in
   `st_size`. Dry run is covered through the same `copy_bundle`.
   - **The number:** measure the largest `base..tip` bundle in gswa-backend's
     history, then add a generous margin. Use `~/Code/gswa-backend` read-only
     and write the bundles to a temporary directory. Record the measurement
     and the margin in the ledger note.
   - **The cause** (Eric):
     `BUNDLE_TOO_LARGE = "bundle too large: over the size cap"`.
     `BUNDLE_REFUSED` keeps its name and phrase. Log the size and the size
     cap; neither goes in the phrase.
   - **Descriptions that need the new case:** `copy_bundle`'s docstring
     ("Anything refused: `BUNDLE_REFUSED`" stops being true), step 2 of
     `import_commits`' docstring, and the causes listed in ADR-0002 §3.
2. **`fsckObjects` on the import's fetch only.** The flag goes on `_fetch`'s
   argv, not in `host_git_argv`: on `fetch_base`, one old malformed object
   upstream could block every claim. A refused fetch stays `IMPORT_FAILED`.
   Whether the key is `fetch.fsckObjects` or `transfer.fsckObjects`, and
   whether either acts on a bundle fetch, is **unverified**. Run acceptance
   test 3 first. If the flag has no effect, split item 4 into its own row,
   tell Rich, and finish the other two parts.
3. **`read_manifest` bounded, no-follow and never raising.** Share the
   no-follow, bounded open with `copy_bundle`. `workspace.py` already imports
   from `manifest.py`, so the shared helper can't live in `workspace.py`
   without a cycle. A manifest that is oversized, undecodable or a symlink
   reads as present but invalid; an absent one still reads as absent.
   - The manifest needs its own size cap. Nobody has ruled its number: choose
     a small constant, and record why.
   - Inputs that raise today (run 2026-12-15 against `9547f64`, Python
     3.11.16): invalid UTF-8 (`UnicodeDecodeError`), 200,000 nested `[`
     (`RecursionError`), a 5,000-digit integer (a plain `ValueError`, not
     `JSONDecodeError`), and a file the host can't read (`PermissionError`).
     Catching `JSONDecodeError` and `UnicodeDecodeError` alone is not enough.

Names: write "size cap", never bare "cap" (`config.cap` is the runner cap) and
never "the host's size cap". "Intake" is planning prose: no module, class,
function or glossary entry takes it. If you need another name, `/ask-eric`
first.

## Acceptance tests (Juval)

1. **Size cap:** a sparse bundle over it is refused with `BUNDLE_TOO_LARGE`, no
   copy remains, and another item in the same tick still finalizes. A bundle
   exactly at it imports.
2. **Growth:** a source that yields more bytes than `st_size` reported is
   stopped at the size cap.
3. **fsck works on bundles:** a bundle whose tree has a `..` entry is refused,
   no quarantine ref is written, and the bad object is absent from
   `FLEET_HOME`. Control: the same bundle imports without the flag.
4. **fsck scope:** `fetch_base`'s argv doesn't carry the flag.
5. **No false refusals:** bundles cut from several real gswa-backend branches
   import with the flag on. A one-off check, not a suite test: record the
   result in the note.
6. **Manifest:** each input in build step 3, an oversized file and a symlink
   read as present but invalid, and the tick completes.

## Finish

Run the validation in `CLAUDE.md`. Add a ledger note (the two size caps and
their reasons, test 3's result and git version, test 5's result), update row
SQ21 and add a session-log row. Commit, push, open a PR. Don't merge.

## Not in scope

- What bounds a workspace's own size, whether the disk has headroom for the
  size cap, and rerunning test 3 with the fleet-host's git: SQ10's row.
- The auto-maintenance guard in `host_git_argv`: SQ7g3's row.
- Whether a host-caused `IMPORT_FAILED` should use up an Attempt (N52).
