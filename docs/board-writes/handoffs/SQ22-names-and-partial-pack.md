# Handoff: SQ22 · SQ21's names, then the partial pack (board-writes)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this
file. The session does two things in order: gives Rich the `/ask-eric` prompt
below and applies what Rich rules, then stops a refused import leaving a partial
pack in `FLEET_HOME`.

Gate: PR #94 (SQ21, which carries this handoff) merged on squadra `main`, and no
other board-writes unit in flight (the dependabot PRs #13 and #14 don't count).
Fetch, then fast-forward the `feat/board-writes` worktree
(`.claude/worktrees/board-writes`) to `origin/main`. GitHub deletes the branch on
merge; if it's gone, recreate it from `origin/main` under the same name. If it
can't fast-forward, stop and tell Rich.

## Step 1: give Rich this prompt, first thing

Before reading anything else, print the block below for Rich to paste, then wait.
Only Rich can invoke `/ask-eric`; don't consult Eric any other way. Add no opinion
of your own: the consult is blind.

```text
/ask-eric Names only. squadra's SQ21 (PR #94) added five names without asking you, and the next change needs a sixth. For each, keep it or rename it, and say whether any word collides with the glossary. Please read GLOSSARY.md, GLOSSARY-SETTLED.md, ledger notes N50 to N54 (docs/board-writes/LEDGER.md), src/squadra/manifest.py, src/squadra/workspace.py and src/squadra/constants.py in ~/Code/squadra/.claude/worktrees/board-writes, and your session 2026-12-15-eric-bundle-size-cause.md.

Background: an agent leaves two files in its workspace's .squadra/ directory, commits.bundle and outcome.json (the manifest). The host reads both after the container exits. A third file there, increment.json, is written by the host.

1. open_squadra_file(workspace, filename, size_cap) -> int, in manifest.py. Opens .squadra/<filename> and returns a descriptor. Follows no symlink, takes only a regular file, refuses one over size_cap. Used for the bundle and the manifest.
2. OverSizeCapError, in manifest.py. Raised when the file is over its size cap; carries its size. The bundle's reader turns it into BUNDLE_TOO_LARGE; the manifest's reader turns it into present but invalid.
3. NotRegularFileError (an OSError), in manifest.py. Raised when the path holds something other than a regular file, or the file changed between the check and the open. The bundle's reader turns it into BUNDLE_REFUSED.
4. BUNDLE_SIZE_CAP_BYTES (64 MiB), in constants.py.
5. MANIFEST_SIZE_CAP_BYTES (1 MiB), in constants.py.
6. Not built yet: a temporary git repository the host would make for one import and delete afterwards. The bundle would be fetched into it first, and only a good result fetched on into FLEET_HOME. It is not a Workspace and no agent sees it. What should it be called in code and prose? The import already has a "scratch ref" (import_scratch_ref, refs/squadra/import/<item>/<attempt>) in FLEET_HOME.

Two wordings to check as well:
7. A manifest that is a symlink, over its size cap, unreadable or unparseable is described as "present but invalid" (ManifestRead.present and .valid). The bundle's equivalents are called "refused". Is one word per file right, or should they match?
8. "Partial pack", for the tmp_pack_* file git leaves in objects/pack when a fetch fails.
```

When the answer is back, ask Rich to rule on it. Then apply the ruled names
across `src/`, `tests/`, ADR-0002 and the ledger's live text (N54's list of names
gets a "Ruled" line; leave history alone), and fill in Choice in the session
file. Commit that on its own (`refactor:`). If Rich would rather defer Eric, go on
to step 2 and record the names as still open.

## Step 2: no partial pack left in `FLEET_HOME`

Read first: `CLAUDE.md` (hard invariant: no silent broadening);
`docs/board-writes/LEDGER.md` N51 to N54; `src/squadra/workspace.py`
(`import_commits`, `_import`, `_fetch`); `dry_run.py`; ADR-0002 §3.

**The problem.** When git refuses the bundle (a malformed object or a corrupt
pack), it leaves `objects/pack/tmp_pack_*` in `FLEET_HOME`. No object in it can be
read, but it costs up to the bundle's size cap (64 MiB) each time. An Attempt whose
teardown keeps failing is re-imported every tick, so it leaves one per tick. It
predates SQ21: a corrupt bundle does it without the `fsckObjects` flag.

**The candidate, tested by hand on 2026-12-16.** Fetch the bundle into a
temporary bare repository whose `objects/info/alternates` names `FLEET_HOME`'s
object directory (so the bundle's prerequisites resolve), then fetch the branch
from it into the scratch ref in `FLEET_HOME`. Delete the temporary repository
whatever happened. With `fetch.fsckObjects=true` on both fetches and the `..`
tree bundle from SQ21's test 3:

| git | Fetch into the temporary repository | Fetch on into `FLEET_HOME` | Partial pack in `FLEET_HOME` |
|---|---|---|---|
| 2.56.0, 2.46.0 | refused | nothing to fetch | none |
| 2.45.0 | imports (the flag is ignored on a bundle) | refused | **one left** |

So it fixes the partial pack from git 2.46, and on 2.45.0 it also makes the fsck
guard hold, which today it doesn't. To close 2.45.0's leftover too, check the
objects inside the temporary repository before the second fetch. `git index-pack
--fsck-objects --fix-thin --stdin` there, fed the bundle's pack, refused the
bundle on all three versions and left `FLEET_HOME` clean.

Not tested: a good bundle through this path, the fleet-host's own git (jammy's is
older than 2.45), `git fsck` as the check, SHA-256 repositories, and what the
second fetch costs at the size cap.

**Rejected:** `git prune` in `FLEET_HOME` (it deletes a human's unreachable
objects), and deleting `tmp_pack_*` by pattern (another git process may be writing
one).

**Keep true.** The copy, its size cap and its no-follow open; the quarantine ref
written only by `update-ref`, with a commit; the import never deleting a
quarantine ref (N52); the root refusal first; the flag never in `host_git_argv`
or on `fetch_base` (N53); every host-side git argv built by `host_git_argv`. The
temporary repository goes where the copy goes, under `fleet_root/<item>/`, never
in the workspace. A crash can leave it behind, so the next import clears it first.
`NoCommitsCause` gets no new member: a refusal stays `IMPORT_FAILED`. The dry run
writes nothing new.

If the candidate fails a test, or can't keep one of those true, stop and tell
Rich; a different structure is a question for `/ask-juval`, which only Rich can
invoke.

**Acceptance tests.**

1. After a refused import (the `..` tree, and separately a corrupt pack),
   `FLEET_HOME`'s `objects/` holds exactly the files it held before. This fails on
   today's code.
2. Two ticks that each re-import a refused bundle leave nothing more than one.
3. A good bundle still imports, and its commits stay readable in `FLEET_HOME`
   after the temporary repository is deleted (nothing borrowed through it).
4. The temporary repository is gone after a success, a refusal and an exception;
   one left by a crash doesn't stop the next import.
5. SQ21's suite still passes, including the fsck test and its control.
6. One-off: the good and the `..` bundle on a git before 2.46, built from source.
   On Rich's Mac that needs `SDKROOT` set to `MacOSX15.4.sdk` and `NO_OPENSSL=1
   NO_CURL=1 NO_EXPAT=1 NO_GETTEXT=1`. If the guard holds there, say so on SQ10's
   row: the git 2.46 floor would no longer be needed.

## Finish

Run the validation in `CLAUDE.md`. Update ADR-0002 §3 and `import_commits`'
docstring, add a ledger note, update rows SQ22 and SQ10, add a session-log row.
Commit, push, open a PR. Don't merge. SQ12 is next after this and has no handoff
yet.

## Not in scope

- Upgrading the fleet-host's git: Rich's action (N54, SQ10's row).
- What bounds a workspace's size, and disk headroom: SQ10's row.
