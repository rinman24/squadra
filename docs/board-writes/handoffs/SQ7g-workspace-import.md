# Handoff: SQ7g · the Attempt's workspace, the commit import and `ResolvedRemote` (board-writes, part 7g, split SQ7g1–SQ7g5)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this file,
once per unit. Each session builds the first of SQ7g1, SQ7g2a, SQ7g2b, SQ7g3,
SQ7g5 whose ledger row isn't done. SQ12 (N47's glossary and ADR-0007) runs
between SQ7g2a and SQ7g2b, from its own handoff, not this file (N50), and so
does SQ21 (`handoffs/SQ21-agent-file-intake.md`, N53). SQ7g3 and
SQ7g5 need only SQ7g2a, so Rich may run them before SQ7g2b. SQ7g4 floats and
isn't started from this file without Rich asking.
Gate: the previous unit's PR (for SQ7g1, this handoff's PR) merged on squadra
`main`, and no other board-writes unit in flight. Fetch first, then
fast-forward the `feat/board-writes` worktree (`.claude/worktrees/board-writes`)
to `origin/main`. GitHub deletes the branch on merge, so if the worktree or
branch is gone, recreate it from `origin/main` under the same names. If it
can't fast-forward, stop and tell Rich.

## Context

SQ7d's test (N41) found two defects with one cause. First, the increment's
linked worktree shares `FLEET_HOME`'s config, refs and objects. Under
app-backend's mount the agent can't commit at all, because git in `/work`
can't find its git dir. Second, the push as specified reads the worktree's git
dir, so the agent picks the push destination, runs `core.sshCommand` on the
host and gets the ADO PAT sent to its host. Rich ruled N41 (Juval's proposal,
options 3 + 2) and, on 2026-12-03, its transport: 2b, a bundle the agent
writes, with 2a never built (N43). The rules this file builds:

- Each Attempt gets a standalone repository, a **Workspace**, made host-side
  by `git init` plus a fetch of the one base commit from `FLEET_HOME` (no
  tags, no `FETCH_HEAD`, no remote ever added; N45's second review, B), with
  that base recorded on the host.
- The agent's commits reach the host by one import, from a bundle the agent
  writes, into a quarantine ref in `FLEET_HOME`. They are verified there by a
  pure Engine and pushed from there. No host-side git op runs in the
  workspace once the agent has it, and the host never opens it as a
  repository.
- The push's URL and credential come from one value. The push stays unwired
  (G2 is out of scope); SQ7g writes its contract and pins it with tests.

Juval sized it at ~3.5 d (3–4.5). That is three sessions under the ~100K
budget, so it is split as SQ5 was. Juval's cut line holds: his activities A–E
(contract docs and ADR addendum, the workspace, the import and verification,
the pair and typed `work_dir`, the acceptance tests) are all in SQ7g1–SQ7g3
and can't be cut. The ADO host binding (Rich's call, not ruled) and the
dry-run approximation's polish moved to SQ7g4, which floats. The 2b ruling
(N43) adds SQ7g5 (~0.5 d), the agent's side of the handover.

Read only these, in every unit:

1. squadra `CLAUDE.md` (hard invariant: no silent broadening on the claim
   path); `docs/board-writes/LEDGER.md` rows SQ7g–SQ7g5, SQ7f, SQ7h, SQ10,
   SQ12, SQ14 and SQ20, notes N41 (with Rich's rulings), N42, N43, N44, N45
   (with its second review), N47, N49 and N50, and the previous SQ7g unit's
   session log row and note, if any. For SQ7g2a and SQ7g2b, also board-knowledge
   `sessions/2026-12-14-juval-sq7g2-refresh-scope.md` and
   `2026-12-14-eric-sq7g2-names-and-texts.md` in full, and Juval's
   `2026-12-07-juval-parallel-hosts-claim-contract.md` (section 3) and
   `2026-12-07-juval-escalated-charged-attempt-budget.md`.
2. Juval's session, `~/Code/board-knowledge/sessions/2026-10-28-juval-sq7d-push-contract.md`
   (on board-knowledge `main` since its PR #7): Choice (item 5 holds the 2b
   ruling), and sections Decision, "Options, priced" (row 2b), "The contract
   as it should read", "Every host read of the workspace" and Sequencing.
   "The test that decides 2a or 2b" is history now. Read it; don't write it.
3. Eric's naming session, `~/Code/board-knowledge/sessions/2026-10-28-eric-sq7g-workspace-names.md`
   (on board-knowledge `main`). Its names are binding (below). Read; don't
   write it.
4. The code your unit touches (listed per unit). The one consumer compose file,
   `~/Code/gswa-backend/.squadra/compose.yaml` (app-backend), is read-only.

## Names (Eric, 2026-10-28)

Use these; don't invent others. If a unit needs a name not here, `/ask-eric`
by hand (`~/.claude/skills/ask-eric/SKILL.md` steps 2–4, as SQ2c did) before
writing it in.

- **Workspace** (glossary entry, Eric's wording in his session): the git
  repository an Attempt's agent works in, mounted as `/work`. One per
  Attempt. Never "increment workspace", never "worktree" for it. Billet's
  Workspace is a berth in fleet docs. In **Attempt**, "worktree" becomes
  "workspace" (twice).
- Code renames, Eric's table: `worktree.py` → `workspace.py`; `WorktreeAccess`
  → `WorkspaceAccess`; `GitWorktreeAccess` → `BundleWorkspaceAccess` (2b,
  ruled in N43; `FetchWorkspaceAccess` named 2a, which isn't built); `WorktreeCreateResult`
  → `WorkspaceCreateResult`; `DryRunWorktree` → `DryRunWorkspace`;
  `_worktree_for` / `SandboxSpec.worktree` / `TickSeams.worktree` →
  `_workspace_for` / `.workspace` / `.workspace`; `CleanupAccess.remove_worktree`
  → `remove_workspace`; `prune_worktrees` deleted; `delete_branch` →
  `delete_quarantine`; `[pipeline] worktree_dir` → `workspace_dir`, and a toml
  that still sets `worktree_dir` is refused with a message naming the new key
  (never silently ignored). `commits_present` keeps its name.
- **The quarantine ref** (code and contract name, not glossary): one function
  builds it, `refs/squadra/quarantine/<item>/<attempt>`. Keyed by Attempt,
  not Increment, so a stale ref from Attempt n can't pass Attempt n+1's
  verification when `main` hasn't moved. Commits are *pushed from*
  quarantine, never "released" or "promoted".
- **`WorkspaceAccess.import_commits(attempt)`** returns a Whole Value,
  `QuarantinedTip(attempt, ref, sha)`, or, since N50, `NoCommitsKept(cause)`. "Import" is the contract and the
  bundle is 2b's transport. Write `import_commits` in full.
- **Added by the SQ7g2 refresh** (Eric, `sessions/2026-12-14-eric-sq7g2-names-and-texts.md`,
  confirmed as given by Rich, N50). Section numbers are his:
  - The bundle: `.squadra/commits.bundle` (`BUNDLE_FILENAME`, `bundle_path(workspace)`
    in `manifest.py`); the host's copy in `fleet_root/<item>/` keeps the name.
  - The **pending exit**, never "marker" (the word already means four things
    in this code): `fleet_root/<item>/pending-exit.json`,
    `PENDING_EXIT_FILENAME`, `PendingExit`, seams `write_pending_exit` /
    `read_pending_exit` / `delete_pending_exit`; the fact is `pending_exit`.
  - The **exit record** (Juval, 2026-12-17; Rich adopted it on 12-18):
    `fleet_root/<item>/exit-<n>.json`, from `exit_record_filename(attempt)` (no
    constant; the name is keyed, like the quarantine ref), type `ExitRecord`,
    seam `write_exit_record`, with no read or delete seam. It holds the
    manifest read as its field `manifest_read`. Defined once, in
    `ExitRecord`'s docstring.
  - **The gather's import** (Juval, 2026-12-19, Finding A; Eric named it):
    `IncrementView.gather_import: CommitsKept | None`, `None` when the gather
    didn't import. Observed this tick; only an exit begun this tick reads it,
    and only a `QuarantinedTip` is carried into `PendingExit.commits_kept`,
    before the import step. Never "gathered commits kept": `commits_kept`
    names the exit's record, which only grows.
  - `CommitsKept = QuarantinedTip | NoCommitsKept(cause: NoCommitsCause)`; the
    field on every ending record is `commits_kept`. `NoCommitsCause` is a
    closed enum of host-written phrases: `NO_BUNDLE` "no bundle handed over"
    (verbatim: it is N43's search string), `BUNDLE_REFUSED`, `IMPORT_REFUSED`,
    `IMPORT_FAILED`. A closed set is a `cause`; `reason` means free text.
  - `Ending` (N47's five), `_end_claim` (the one function that writes an
    ending), `ExitStep` (`TEAR_DOWN`, `IMPORT_COMMITS`, `WRITE_EXIT_RECORD`,
    `REMOVE_WORKSPACE`), `evidence_of(edge)` with `Reaped.edge: FailureEdge`.
  - `_escalate_at_claim` → `_decline_claim`, writing N47's
    `AttemptBudgetExhausted(charged, attempt_budget)`.
  - Board texts: `fleet: <ending> — Attempt n <what happened>. <host facts>.
    <commits clause>.`, n never n + 1; the full texts and `last_error` lines
    are in his section 2. Relinquished says "sandbox torn down", not
    "stopped".
  - The Quarantine ref entry is his 2026-12-14 text (section 3), which drops
    the clean-restart sentence; it replaces the 2026-10-29 entry.
- **Added by SQ7g1** (Eric, `sessions/2026-12-04-eric-sq7g1-base-commit-record.md`,
  N44): the **base commit**, recorded host-side in `fleet_root/<item>/base-commit`
  (`BASE_COMMIT_FILENAME`, seam `write_base_commit`), read as a `BaseCommit(sha)`
  Whole Value; and `increment.json`'s field **`base_commit`** (SQ7g5 builds it).
  Never bare "base" beside `base_ref`.
- **`ResolvedRemote(url, credential)`**, returned by `TargetRemote.resolve() ->
  ResolvedRemote | None` (never a `ResolvedRemote` with no credential). It
  asserts at construction that the credential's host is the URL's host. Never
  call it "the origin".
- **`FleetHome`**: the distinct type for `host_git_argv`'s host-owned
  `work_dir`, so a workspace path fails pyright by name.
- **Added by SQ7g0** (Rich confirmed Eric's names as given, N42):
  - **Quarantine ref** enters the glossary. Eric wrote the entry, plus the
    new Attempt and Relinquish entries, in
    `~/Code/board-knowledge/sessions/2026-10-29-eric-sq7g0-quarantine-ref-entries.md`.
    Avoid "quarantine branch", bare "quarantine", "release"/"promote" and
    "archive". **Superseded in part (N50):** the Quarantine ref entry and the
    Reaped, Relinquished and Escalated wordings are now Eric's 2026-12-14
    ones (above); the Attempt and Relinquish entries go to SQ12, which merges
    the 2026-10-29 Attempt text, N47's and "declined" into one entry.
  - `WORKSPACE_DIR_SUFFIX = ".workspaces"` and
    `default_workspace_dir(fleet_home: FleetHome) -> Path` (one function,
    in `config.py`).
  - `status.json`'s `worktree` becomes `workspace`: an absolute host path.
    A pre-SQ7g file is refused with its own message ("`worktree` was
    renamed `workspace` in SQ7g …"), not mapped. `squadra increment init
    --worktree` becomes `--workspace`, and `runner-wrap.sh` reads
    `FLEET_WORKSPACE` instead of deriving the path. Wording and README rows
    are in `~/Code/board-knowledge/sessions/2026-10-29-eric-sq7g0-workspace-dir-suffix.md`.
  - The Workspace entry gains "It lives outside `FLEET_HOME`, never inside
    it."

## Facts found while writing this handoff (verify them, don't trust them)

**Status at the SQ7g2 refresh (`2dba8a9`, N50).** Facts 1, 2, 5 and 8 are
history: SQ7g1 and its follow-up acted on them. The workspace is no longer a
clone (`git init` plus a one-commit fetch, `workspace.py:213–253`), so fact 1's
`--no-hardlinks` and fact 5's "stripping `origin`" are moot; fact 5's rule
stands (git runs in the workspace only inside `create`). `delete_branch` and
`branch_deleted` are gone (fact 2); finalize deletes one Attempt's quarantine
ref today. `ComposeSandbox` now passes `FLEET_WORKSPACE` at launch (fact 8).
Facts 3, 4, 6, 7, 9 and 10 still hold. The facts the SQ7g2 halves rely on are
restated in the SQ7g2 section.

1. **A plain local clone shares object files with `FLEET_HOME`.** On git
   2.56.0, `git clone <path>` hardlinked 5 of 5 object files; `--no-hardlinks`
   shared none. A shared inode means the agent, as the files' owner, can
   `chmod` and rewrite an object in `FLEET_HOME`. The create must use
   `--no-hardlinks` (or `file://`), and Juval's test 4 must assert it.
2. **Finalize would stall on a standalone workspace.** `_finalize` requires
   `result.branch_deleted`, and `delete_branch` is `git branch -D <branch>` in
   `FLEET_HOME`. Once the workspace isn't a linked worktree, `FLEET_HOME` has
   no such branch, so `branch -D` fails every tick, or deletes a human's
   branch with the same name (Eric). `update-ref -d` on an absent ref exits 0,
   so `delete_quarantine` is safe before any quarantine ref exists.
3. **A failed import leaves an old ref in place.** `git fetch <ws>
   refs/heads/<missing>:<ref>` exits 128 and doesn't touch `<ref>`. The import
   deletes the Attempt's quarantine ref before it fetches.
4. **The import is a write inside fact-gathering.** `commits_present` is read
   when the container has exited, and after SQ7g it's counted from the
   quarantine ref, so the import (an `update-ref`) runs during the gather. It
   must be a mutating `TickSeams` seam that `dry_run_seams` wraps, under the
   exhaustiveness test in `tests/test_supervisor_dry_run.py`. Today the
   `TickSeams` docstring lists `commits_present` as a pure read.
5. **Making the workspace runs git inside it, once, before launch.** Checking
   out the Attempt's branch at the base and stripping `origin` both run with
   the workspace as the working directory. That's before the agent has it, on
   a repo the host just made. Allow it only inside `create`, and say so in the
   addendum. Everywhere else, `FleetHome` (SQ7g3) shuts the door.
6. **The doc contracts still say "push from the worktree".** `git_host.py`
   and `remote_auth.py` docstrings, and README § Host-side git hardening, read
   `remote_git_argv(credential, "push", "origin", branch, work_dir=worktree)`.
   SQ7g3 rewrites them; until then, N41's tests pin that wording.
7. **No contained agent has ever run claude** (Juval, confirmed by grep in
   N41): `ComposeSandbox.launch` is `up -d --build` with no command override,
   and app-backend's agent defaults to `sleep infinity`. SQ7g1 confirms this
   in its first hour. If it holds, nothing live has a workspace or quarantine
   ref to migrate, beyond `FLEET_HOME`'s existing linked worktrees.
8. **`FLEET_WORKTREE` is set by nobody, and its default already resolves to
   the workspace.** `ComposeSandbox` passes no env, and app-backend's `..` is
   relative to the compose file, which lives in the workspace
   (`<workspace>/.squadra/compose.yaml`). So squadra setting `FLEET_WORKSPACE`
   (Eric's name) changes nothing until app-backend renames its variable.
9. **The uid no longer decides the transport, but it still matters** (N41,
   N43). `squadra-<name>.service` renders `User=azureuser`
   (`units.DEFAULT_USER`); app-backend's `AGENT_UID` defaults to 1000;
   nothing records azureuser's uid. Under 2b the import reads a file, so it
   doesn't care. But app-backend's SMOKE.md step 4 requires the agent uid to
   equal `/work`'s owner, "so commits into the bind mount need no chown", and
   SQ7g1 makes the workspace as the service user, so a mismatch stops the
   agent committing. That is checked when the in-container runner is wired,
   not in SQ7g. `gswa-fleet-host` is deallocated. **Never start it from a
   session**: `squadra.timer` fires `OnBootSec=2min`, so starting it starts
   live ticks.
10. **The bundle's writer is the runner skill, and it has no base to name**
    (N43). `outcome.json` is written by the runner skill: squadra scaffolds it
    from `src/squadra/_templates/runner-skill.md`, and app-backend keeps its
    own copy, `.claude/skills/afk-slice-runner/SKILL.md`. No claude-skills
    plugin holds a runner, so Juval's "claude-skills change" is squadra's
    template plus app-backend's copy. `increment.json` (`IncrementContext`:
    issue, title, tasks, predecessor states) carries no base, so the agent
    can't name the bundle's base today. SQ7g5 adds it.

## Decisions carried, not blocking

- **The transport: 2b, ruled** (Rich, 2026-12-03, N43). The agent writes a
  bundle and the host imports from it; the path fetch (2a) isn't built. That
  retires the owner-mismatch refusal, Juval's alternates test, the
  cross-user script and Rich's fleet-host step. The import still refuses to
  run as root.
- **An exit with no bundle keeps no commits: ruled** (Rich, 2026-12-04,
  adopting Juval's decision as written; N43, board-knowledge
  `sessions/2026-12-04-juval-no-bundle-exit-commits.md`). The import deletes
  the Attempt's quarantine ref first, returns `None`, records "no bundle
  handed over" in `last_error`, the board comment says no commits were
  kept, and the workspace is removed. That re-rules SQ7g0's Q1: every exit
  imports its *handed-over bundle*, not its commits. The template writes the
  bundle on every exit the runner chooses (SQ7g5). No exit-time backstop in
  `runner-wrap.sh` and no `compose exec` before a stop. A wrapper checkpoint
  during the run waits on a trigger (the first time a human looks for a
  no-bundle exit's commits) and belongs to the in-container runner's wiring.
- **Eric's blocking question and where workspaces live: ruled** in SQ7g0
  (N42, "Rich's rulings, 2026-10-29"). SQ7g0 ran before SQ7g1, so SQ7g1
  builds the location and SQ7g2 builds the exit sequence. In short:
  - Every exit short of finalize (retry, escalate, egress-escalate, timeout,
    relinquish) imports the Attempt's commits into its quarantine ref,
    persists the manifest result, and removes the workspace. Nothing is
    archived. Finalize deletes the Increment's quarantine refs; otherwise
    they stay until a human deletes them (Juval,
    `sessions/2026-10-29-juval-sq7g0-archive-or-remove.md`).
  - Workspaces live outside `FLEET_HOME`, by default in the sibling
    `<FLEET_HOME>.workspaces` (fleet-host `/opt/squadra/app-backend.workspaces`),
    and an absolute `[pipeline] workspace_dir` may override it (Juval,
    `sessions/2026-10-29-juval-sq7g0-workspace-location.md`).
  - The quarantine ref enters the glossary as **Quarantine ref** (Eric,
    `sessions/2026-10-29-eric-sq7g0-quarantine-ref-entries.md`).

## The units

### SQ7g1 · the workspace and where it lives (~1.75 d after SQ7g0's location ruling, was ~1.25 d; Juval's B, A for §2)

Goal: each Attempt's `/work` is a standalone repository that git works in,
made host-side, with nothing shared with `FLEET_HOME`; the worktree vocabulary
retired.

Code: `src/squadra/worktree.py`, `dry_run.py`, `cleanup.py`, `sandbox.py`
(`ComposeSandbox`, `_run_docker`), `supervisor.py` (`_worktree_for`,
`_spec_for`, `_claim_and_launch`, `_build_facts`, `_retry`, `_escalate`,
`_relinquish`, `_finalize`,
`_read_commits_present`, `TickSeams`, `dry_run_seams`, `build_seams`),
`config.py` (`worktree_dir`), `status.py` (the `workspace` field, and the base
if it goes there), `cli.py` (`squadra increment init --workspace`),
`scaffold.py` (`worktree_dir` line), `_scripts/runner-wrap.sh` (line 90's
hardcoded path), README (status and config tables, the upgrade line),
`constants.py` (the `fleet_root` comment's false "git-excluded" claim);
`tests/test_worktree_git_dir.py`, `tests/test_supervisor_dry_run.py` and the
worktree/cleanup tests.

- First hour: confirm fact 7 (no command override anywhere). Record it.
- `WorkspaceAccess.create`: fetch through the existing credential path, then
  record the base commit (`rev-parse` of `origin/<base_branch>` in
  `FLEET_HOME`), then `clone --no-hardlinks --no-checkout` into the workspace
  path, check out the Attempt's branch at the base and remove every remote
  (fact 5: these pre-launch steps run only here). The base is recorded
  host-side, under `fleet_root/<item>/` beside `claimed-at` or in
  `status.json` (your call; record it), through a `TickSeams` write seam that
  `dry_run_seams` wraps.
- **Where it lives (SQ7g0, Q2).** Workspaces live outside `FLEET_HOME`.
  `default_workspace_dir(fleet_home)` returns the sibling
  `<FLEET_HOME>.workspaces`, which the supervisor creates on first use.
  `SquadraConfig.workspace_dir` is an absolute `Path`. The optional
  `[pipeline] workspace_dir` overrides it, with these rules, each refused at
  config load with a message naming the fix:
  - it must be absolute (a relative value is refused, not reinterpreted);
  - after resolving symlinks, it may not contain or sit inside `FLEET_HOME`
    or `fleet_root`;
  - a toml that sets `worktree_dir`, anywhere, is refused, and the message
    says to delete the line, not rename it.

  There's no env or flag layer. `squadra init` stops writing the key and
  writes a comment showing the default and the disjointness rule.
  `status.json` records the Attempt's absolute workspace path at create, and
  the tick refuses while a claimed Increment's recorded `workspace` lies
  outside `workspace_dir`, following the `fleet_stamp_refusal` pattern.
  Correct `constants.py`'s "git-excluded there" comment. `fleet_root`'s own
  location isn't ruled (N42).
- squadra sets `FLEET_WORKSPACE=<workspace>` on every compose call
  (`ComposeSandbox`'s runner gains an env; compose interpolates on `ps`,
  `logs`, `down` and `exec` too). app-backend's rename of `FLEET_WORKTREE`, and
  its required form `${FLEET_WORKSPACE:?…}`, is a coordinated app-backend
  change for Rich, not written here (fact 8 says nothing breaks meanwhile).
  Note it in the ledger.
- Cleanup: `remove_workspace` removes the directory without following
  symlinks (test it with a planted symlink pointing out of the workspace).
  It becomes the only end-of-Attempt disposal: `archive` and the archive
  move are retired (SQ7g0, Q1). `_retry`, `_escalate` and `_relinquish` call
  it for now, and SQ7g2 puts the import and manifest steps in front of it.
  Until SQ7g2 an exit removes without importing, which is harmless because
  no contained agent has run (fact 7).
  `delete_quarantine(attempt)` is `update-ref -d` on the Attempt's ref (fact 2;
  a no-op until SQ7g2); `prune_worktrees` goes. For the upgrade, one README
  line: `FLEET_HOME`'s existing linked worktrees are left to a manual `git
  worktree prune`, or `prune` stays for one release. Your call; record it.
- `commits_present`, for this unit only, counts `<recorded base>..HEAD` in the
  workspace (it has no `origin/main` any more). That is still the agent's
  answer, as it is today (N41), and SQ7g2 moves it to `FLEET_HOME`. Say so in
  the docstring.
- All of Eric's renames (SQ7g0's additions included: `status.json`'s
  `workspace`, `--workspace`, `runner-wrap.sh` reading `FLEET_WORKSPACE`),
  the config key refusal, the glossary's Workspace entry with "It lives
  outside `FLEET_HOME`, never inside it.", and the two Attempt
  worktree→workspace edits (Eric's full Attempt rewrite describes the exit
  sequence, so SQ7g2 writes it), plus a GLOSSARY-SETTLED row (Workspace;
  rejected Worktree, Increment workspace; session
  `2026-10-28-eric-sq7g-workspace-names`). Leave Relinquish for SQ7g2.
- ADR-0002 addendum, §2: the restatement Eric asked for. Host-side git is
  `FLEET_HOME`'s; the workspace is made by the host and owned by the agent,
  and the host runs no git in it after launch.
- Tests: N41's (a) tests inverted (git works in the mount, `git commit` in
  `/work` succeeds, and nothing the agent does there touches `FLEET_HOME`'s
  config). Juval's test 3 is replaced (SQ7g0, Q2): no workspace is nested any
  more. In its place, during a workspace's life, a recursive listing of
  `FLEET_HOME` and of `fleet_root`, and `git status --porcelain --ignored` in
  `FLEET_HOME`, show no part of it. The refusals each refuse with a message
  naming the fix: a toml with `worktree_dir`, a relative `workspace_dir`, one
  inside `FLEET_HOME`, one overlapping `fleet_root`, a claimed Increment whose
  recorded workspace is outside `workspace_dir`, and a pre-SQ7g `status.json`.
  With no toml, a temp `FLEET_HOME` resolves to its sibling. Juval's test 4 (no file in the
  workspace shares an inode with `FLEET_HOME/.git`). Finalize completes
  against a standalone workspace. `FLEET_WORKSPACE` reaches every compose
  call. The dry-run exhaustiveness test covers the base-record seam.

Cut line: the workspace, its location outside `FLEET_HOME` with the
disjointness refusal, fact 1's `--no-hardlinks`, fact 2's cleanup and test 4
can't be cut. If the renames run long, the config-key rename and its refusal
can go to SQ7g2's start; the module and type renames can't, since
SQ7g2 builds on them.

### SQ7g2 · split into SQ7g2a and SQ7g2b (refreshed 2026-12-14, N50)

**Refreshed 2026-12-14 (N50).** The SQ7g2 section was last edited 2026-12-05
(N45) and predated N45's second review, N47 and N49. The refresh session
(`handoffs/SQ7g2-pre-refresh.md`) consulted Juval (board-knowledge
`sessions/2026-12-14-juval-sq7g2-refresh-scope.md`) and Eric
(`sessions/2026-12-14-eric-sq7g2-names-and-texts.md`), and Rich ruled. Both
sessions are binding for these units; read them in full. What changed and why:

- **Split.** The whole priced at ~3.4 d against the row's 2.25 d (the resumable
  exit alone is ~0.9 d), so it no longer fits one session. SQ7g2a (the import,
  ~1.55 d), then **SQ12** (N47's glossary and ADR-0007, its own unit, docs
  only), then SQ7g2b (the resumable exit and the endings, ~1.85 d). Juval's
  test: SQ12's "before any code" covers code that writes a word N47 defines.
  SQ7g2a writes none; SQ7g2b writes several (Rich: "Between the halves").
- **The exits mapped onto N47's endings.** Timeout is a failure edge, not an
  ending; the at-claim escalation is a declined claim, not an ending. Every
  ending names Attempt n, Escalated carries its cause, and the declined claim
  gets its own record, all in SQ7g2b, not SQ14: the new texts name
  `refs/squadra/quarantine/<item>/<n>`, so n + 1 would point at a ref that
  doesn't exist.
- **The resumable exit designed** (Juval): the pending exit stores the decided
  ending, outranks every other decision, and the ending is written last.
  "Gated on the workspace being present" is retired.
- **Attempt numbers.** One source until SQ14, and no test assumes the number
  advances (in the contained flow it is always 1).
- **The review-response path is out** (new row SQ20). Rich ruled: a review
  answer is a fresh Attempt; once its PR opens, a PR-stage Attempt is held by
  the fleet with no host.
- **Eric's names and texts are binding** (Names, above), confirmed as given.
- **The release gate** now includes SQ7g5 and SQ10 (below).

Corrections to the old text: the workspace is not a clone (facts 1 and 5);
finalize today deletes only the current Attempt's ref (`cleanup.py:149`), not
the Increment's; timeout has no code of its own (`engines.py:540–543` routes
it through `_retry_or_escalate`); N41's test is
`test_b_the_commit_count_still_reads_the_workspace_and_runs_nothing`
(`tests/test_workspace_git_dir.py:457`).

**Release gate (N45, N49, N50, N53).** gswa-backend moves to GitHub `genshift`
first (Rich, outside squadra). Its first live run means an agent completes an
Increment (Rich, N50). Before it: SQ7g2a, SQ21, SQ7g2b, SQ7g5, SQ10, SQ13, SQ7h's
bind-guard allowlist, SQ17, SQ18 and Rich's CODEOWNERS for `/.squadra/` and
`/squadra.toml` on gswa-backend's `main`; and the data disk at
`/opt/squadra/fleets` if SQ10's measurement says headroom is tight; and git 2.46
or later on the fleet-host, or SQ21's fsck guard is silently off there (Rich's
action, N54).

**Facts for both halves** (checked at `2dba8a9`):

- **One source for the attempt number until SQ14:** `view.facts.attempt`
  (`supervisor.py:650`). Pass it down as an argument into `import_commits`,
  the pending exit, the ref name and the ending record. Nothing below the
  Manager reads the status file for it. A resume uses the pending exit's n,
  never a recomputed one. SQ14 then changes `_build_facts` and
  `_next_attempt` and nothing in SQ7g2's seams.
- **In the contained flow there is no `status.json`** (only
  `runner-wrap.sh:114–115` writes it, and nothing runs it there). So every
  Attempt is 1, each retry replaces `<item>/1` and only the last failed
  Attempt's commits are kept, `last_error` is written nowhere (the board
  comment is the only record until SQ10), and exhaustion can't fire: a failing
  contained agent would be retried without limit until SQ10's claim record
  feeds `_build_facts` and `_next_attempt` (SQ10, item 1). No SQ7g2 test may
  assume the number advances.
- **Fleet root may sit outside `FLEET_HOME`** (fleet-host:
  `/opt/squadra/fleets/<name>.fleet-root`, N49). Only its default is inside;
  nothing may assume it.
- **The ADO texts are edited too.** While `ado` is registered, keeping its
  texts true is upkeep under N49's freeze, not new ADO work. Don't skip it.

### SQ7g2a · the import and its verification (~1.55 d; Juval's C, A for §3)

Gate: SQ7g1 done (PR #80 and its follow-up), the refresh PR merged.

Code: `workspace.py`, `manifest.py` (`BUNDLE_FILENAME`, `bundle_path`),
`engines.py` (the verification Engine), `supervisor.py` (`_build_facts`,
`_read_commits_present`, `_finalize`, `TickSeams` and its docstring,
`dry_run_seams`, `build_seams`), `dry_run.py`, `cleanup.py`, ADR-0002 addendum
§3, `GLOSSARY.md`, `GLOSSARY-SETTLED.md`; `tests/test_workspace_git_dir.py`,
`tests/test_supervisor_dry_run.py` and the cleanup tests.

- `BundleWorkspaceAccess.import_commits(attempt)` returns a `QuarantinedTip`
  or a `NoCommitsKept(cause)` (Eric's `CommitsKept`), never `None`, so the
  no-bundle case and each refusal carry their `NoCommitsCause`. In order:
  refuse as root (`IMPORT_REFUSED`); delete the Attempt's quarantine ref,
  unconditionally (fact 3; a stale ref under a reused number must never
  verify); read `.squadra/commits.bundle` without following symlinks,
  refusing anything but a regular file (`BUNDLE_REFUSED`; absent:
  `NO_BUNDLE`); copy it to `fleet_root/<item>/commits.bundle` before git reads
  it, so the agent can't swap it mid-import; run `fetch <copy>
  refs/heads/<branch>:<quarantine ref>` from `FLEET_HOME`
  (`work_dir=FLEET_HOME`), passing the copy as an **absolute path**, since
  fleet root may be outside `FLEET_HOME` (a failed fetch: `IMPORT_FAILED`);
  read the tip there and delete the copy. Only that one ref is fetched,
  whatever else the bundle lists. No git runs with the workspace as `work_dir`
  or as a repository argument. Adjust the cause list to the refusals the
  import actually has (Eric), but never put agent-controlled text into one:
  every cause reaches the board.
- The verification Engine, pure, in `engines.py`: takes the recorded base
  commit and the facts read in `FLEET_HOME` about the `QuarantinedTip`
  (is-ancestor, `base..tip` count) and returns a verdict. `commits_present` is
  that verdict, counted in `FLEET_HOME`; the workspace path leaves
  `_read_commits_present`'s signature.
- The import is a mutating seam (fact 4). `DryRunWorkspace.import_commits`
  makes the same no-follow copy, runs a read-only `git bundle list-heads` on
  it, logs `[dry-run] WOULD import`, and approximates commits as "the bundle
  lists the branch and its tip ≠ base". Fix the read/write lists in the
  `TickSeams` docstring and in `dry_run_seams` (both still list
  `commits_present` as a read), add the seam to the hand-written exhaustiveness
  test in `tests/test_supervisor_dry_run.py`, and fix `dry_run.py`'s "clone"
  docstrings (lines 73, 100).
- **Retention.** Finalize deletes every `refs/squadra/quarantine/<item>/*`
  (today `cleanup.finalize` deletes only the current Attempt's). Otherwise
  refs stay until a human deletes them. Build nothing finer.
- **Between the halves**, the exits keep SQ7g1's behaviour (teardown, then
  remove). Retry and escalate follow a gather that imported; relinquish,
  timeout and egress-escalate keep no commits until SQ7g2b. Harmless: nothing
  live has a contained agent (fact 7).
- **Words.** `GLOSSARY.md` takes Eric's 2026-12-14 Quarantine ref entry
  verbatim (his session, section 3), and `GLOSSARY-SETTLED.md` his row
  (section 4; date 2026-12-14; sessions
  `2026-10-29-eric-sq7g0-quarantine-ref-entries` and
  `2026-12-14-eric-sq7g2-names-and-texts`). Not Attempt or Relinquish: those
  are SQ12's. Until SQ12, Relinquish still says "archives the worktree" beside
  an entry that says the workspace is removed; Rich's ordering accepts that.
- ADR-0002 addendum, §3: the completion triple's commits are `base..tip` of
  the Attempt's quarantine ref in `FLEET_HOME`, imported from
  `commits.bundle`.
- Tests: N41's `test_b_the_commit_count_still_reads_the_workspace_and_runs_nothing`
  inverted (a fake `refs/remotes/origin/main` and one commit in the workspace
  read as nothing unless the branch imports and verifies). A stale ref from
  Attempt n never passes Attempt n+1 (a test of the key; it holds under any
  numbering). The same-key test plants `refs/squadra/quarantine/<item>/1`
  directly (not a "clean restart"), runs Attempt 1 with no bundle and asserts
  the ref was deleted and the run reads as no commits, even with a valid
  manifest; this is today's normal case, not an edge. The import refuses on
  root. Bundle tests, run with fleet root **outside** `FLEET_HOME`: a bundle
  that is a symlink (pointing at a host file) or not a regular file is refused
  and its target never read; a bundle listing extra refs (another
  `refs/heads/*`, a `refs/squadra/*`) lands only the Attempt's branch; a
  bundle whose prerequisite isn't in `FLEET_HOME`, or whose tip doesn't
  descend from the recorded base commit, imports nothing that verifies; a
  missing bundle reads as no commits (`NO_BUNDLE`); marker `core.fsmonitor`,
  `core.sshCommand`, `uploadpack.packObjectsHook`, `core.pager` and
  `diff.external` in the workspace's config never fire during the import. The
  dry-run decorator writes no ref. Finalize deletes all the Increment's refs.
- Juval's tests 1 and 2 (cross-user, alternates) and the fleet-host script
  stay retired (N43): the host never opens the workspace as a repository.

Cut line: nothing. If it runs long, the Quarantine ref glossary entry and its
settled row trail into SQ7g2b.

### SQ7g2b · the resumable exit and the endings (~1.85 d; after SQ12 and SQ21)

Gate: SQ7g2a, SQ12 and SQ21 merged.

Code: `supervisor.py` (`_retry`, `_escalate`, `_escalate_egress`,
`_relinquish`, `_escalate_at_claim` → `_decline_claim`, `_teardown`,
`_remove_workspace`, `_build_facts`, `TickSeams`, `dry_run_seams`),
`engines.py` (`_timeout`, `_retry_or_escalate`, `EscalateExhausted`, the
classification's step 0, `SweepLeak`), `domain.py` (`Reaped`, `Relinquished`,
`Escalated`, `AttemptBudgetExhausted`, `Ending`, `CommitsKept`,
`NoCommitsCause`, `ExitStep`), `board.py` (both dialects), `status.py`,
`dry_run.py`, `cleanup.py`, ADR-0002 addendum §2; the lifecycle, dry-run and
board tests.

- **First: `/ask-juval` by hand on the exit record** (Rich, N50): does the
  persisted file carry `commits_kept` and become the Attempt's exit record,
  `exit-<n>.json`, or stay the manifest read, `manifest-read-<n>.json`?
  Record the answer and Rich's Choice before writing the file. *Answered
  (N57):* the exit record, `exit-<n>.json`, under Juval's five rules; Rich
  adopted it as written on 2026-12-18.
- **The triggers onto N47's endings** (Juval's table):

  | Trigger | Ending | Charged | SQ7g2b | Left for SQ14 |
  |---|---|---|---|---|
  | `_retry` | Reaped | yes | the exit; evidence from the edge | `end_claim(…, Reaped)`; charged count from the board |
  | `_escalate` | Escalated, exhausted | yes | the exit; n, not n + 1; the cause | compare against the charged count |
  | `_escalate_egress` | Escalated, egress-denied | yes | the exit, so it now removes the workspace; the cause | `end_claim` |
  | timeout (an edge) | Reaped or Escalated, exhausted | yes | drop `StopContainer` from `_timeout`'s actions, so the exit's teardown is the only one; the edge reaches the evidence | — |
  | `_relinquish` | Relinquished | no | the exit; `claimed` still removed last | holder check; `end_claim(…, Relinquished)` |
  | rehost | Rehosted | no | nothing; the door stays open | calls the same exit on the source, after draining its pending exits |
  | `_decline_claim` | none: `AttemptBudgetExhausted` | — | its own record, charged = `status.attempt` | charged count from the board |

- **The exit, in four steps** (Juval). (1) Decide the ending. (2) Write the
  pending exit. (3) Teardown → import → write the exit record → remove the workspace, each only after the previous one worked. An Attempt's exit imports only while nothing is kept: a tip the gather kept is carried in (N57).
  (4) Write the ending through `_end_claim` (today tags, state and comment;
  SQ14 swaps its body for the adapter verb), then delete the pending exit.
  Board writes come after removal, because the texts state what the steps
  did. The stored ending (its kind, n, commits and charge) is written as
  decided, even if the board changed meanwhile. Its requeue is a
  model-gated transition from the item's bucket now: written only from
  ACTIVE or QUEUED, and otherwise refused and reported per item (N25), on
  every adapter, with no Reaped comment (Juval, N57). While an exit is
  pending, the item stays the fleet's (claimed, or with its pending-exit
  file) and counts against the runner cap.
- **The pending exit** (`pending-exit.json` in `fleet_root/<item>/`,
  `PendingExit`) stores the ending (`Ending`), n, the edge, `attempt_budget`,
  each completed `ExitStep` and the import's result. A resume starts at the
  first incomplete step with the stored n. It holds no path: the path to
  remove is recomputed from `workspace_dir` and the branch through
  `workspace_record_refusal` (N45). An unreadable pending exit sets that one
  Increment aside (`RefusedIncrement`) and never stops the tick. If writing it
  fails, the exit doesn't start and the item stays claimed. The dry-run
  decorator writes none ("WOULD write the pending exit of #<id>").
- **The `pending_exit` fact** is checked above step 0, and its only action is
  to resume the exit. It replaces `LifecycleFacts.teardown_failed` (hardwired
  `False`, `supervisor.py:649`) and the never-wired `SweepLeak`
  (`engines.py:386–390`). Without it, the tick after a failed timeout teardown
  re-classifies (container gone, no status) and lands in PROVISIONING.
- **The exit's signature** takes only (item, Attempt n, project, workspace),
  nothing about failure, so handoff (SQ20) and Rehosted (SQ14) can call it
  later.
- **Records** (Eric's names). Every ending names Attempt n:
  `EscalateExhausted(attempt + 1)` at `engines.py:558` goes. Escalated's cause
  is derived from the edge (`IMMEDIATE_ESCALATION_EDGES`, `domain.py:434`),
  not stored beside it. `Escalated.cap` → `attempt_budget` and
  `domain.py:225`'s "retry budget" → "attempt budget" land here, not in SQ14
  (SQ12 has merged). `Reaped.evidence: str` → `Reaped.edge: FailureEdge`,
  worded by one `evidence_of(edge)` shared by both dialects and `last_error`.
  Reaped, Relinquished and Escalated each require `commits_kept`, so a writer
  with no Attempt has nothing to pass. `_escalate_at_claim` becomes
  `_decline_claim` and writes `AttemptBudgetExhausted(charged,
  attempt_budget)`, no ending.
- **Texts.** Eric's, verbatim (his session, section 2): Reaped, Relinquished,
  Escalated (exhausted and egress-denied) and the declined claim, in both
  dialects, each with the commits clause ("commits kept in quarantine ref …"
  or "no commits kept: <cause>"); the `last_error` lines wherever a status
  file exists. Gone: n + 1, "retry cap", "triage via the status file" and the
  clean-restart recipe. The egress text names no host.
- **Retention of the exit record:** as `status.json` beside it; nothing
  deletes it; a later Attempt with the same n overwrites it.
- ADR-0002 addendum §2: "every exit short of finalize removes the workspace"
  becomes true (egress-escalate didn't); remove its SQ7g1-interim sentence.
- Tests: Juval's exit test (plant a marker as the workspace's
  `core.fsmonitor` and `core.pager` and a symlink pointing out of it; run each
  of the five triggers plus one interrupted and rerun exit; the marker never
  fired, the ref resolves to the Attempt's tip, the exit record is
  persisted, and `commits_clause` of its `commits_kept` equals the board
  text's commits clause; plus Juval's planted-record test, and the record
  survives the next claim's delete of `<item>/n`; the workspace is gone, the symlink's target is intact). Juval's
  fail-once tests: a fake sandbox whose teardown fails once (workspace and
  pending exit survive that tick; the next tick resumes, tears down and
  removes; the pending exit goes), then the same with `remove_workspace`
  failing once. A resume after a failed timeout teardown writes the decided
  ending, not a re-classification. The no-bundle exit test (a workspace with
  commits but no bundle ends each exit with no ref, the no-commits text and
  the workspace removed). Eric's render test: every ending, both dialects,
  with a kept ref and without, after a real exit; the number after "Attempt"
  equals the ref's n, the named ref resolves in `FLEET_HOME`, and "no commits
  kept: " appears exactly when the ref doesn't exist. The dry-run
  exhaustiveness test covers the pending-exit and exit-record seams.

Cut line: the pending exit carrying the decided ending, the `pending_exit`
fact, the ordered exit with the ending last, the four callers plus timeout,
and the fail-once and exit tests can't be cut. The ending records and their
texts (n, the cause, the declined claim, the Reaped, Relinquished and
Escalated texts) can trail into SQ7g3's start together, never in part:
changing n without the texts makes ADO's "next attempt would be {attempt}"
false.

**No fleet-host step** in either half. The cross-user check and Rich's
fleet-host step existed to choose between 2a and 2b; the 2b ruling retired
them (N43). The uid check (fact 9) moves to the in-container runner's wiring
(SQ10).

### SQ7g3 · `ResolvedRemote`, `FleetHome` and the push contract (~0.75 d; Juval's D, A for §1, the rest of E)

Code: `repo.py` (`TargetRemote`), `remote_auth.py`, `git_host.py`,
`workspace.py`, `cleanup.py`, `supervisor.py` (`build_seams`), README §
Host-side git hardening; `tests/test_worktree_git_dir.py` (renamed with the
module), `tests/test_git_host.py`, `tests/test_remote_auth.py`.

- `TargetRemote.resolve() -> ResolvedRemote | None`, one read; `ResolvedRemote`
  asserts the credential's host is the URL's host. `TargetRemote.credential()`
  is retired. It has two callers, not the one Eric's session counts: the
  app-repo sync's fetch (`repo.py` ~line 138) and the create's fetch (via
  `build_seams`). Both move to `resolve()`, so there is one path to a
  credential for the target remote. The bootstrap clone keeps
  `credential_for(repo_url)`, since there's no remote to resolve yet. The probe keeps its
  behaviour (SQ7f later shares the supported-remote check with it).
- The push argv builder, unwired: from a `ResolvedRemote`, a `QuarantinedTip`
  and `FleetHome`, it returns `remote_git_argv(r.credential, "push", r.url,
  f"{tip.ref}:refs/heads/{branch}", work_dir=fleet_home)`. Nothing calls it
  but its contract test (G2 wires it). The ref pushed is the `QuarantinedTip`'s.
- `FleetHome`: `host_git_argv`'s and `remote_git_argv`'s `work_dir` takes it,
  not `str | Path`. Every caller passes `FLEET_HOME` through it; the create's
  pre-launch steps (fact 5) use their own narrow path, named in the code. A
  workspace path fails pyright.
- The contract text, Juval's paragraph in Eric's names, replaces the push
  paragraphs in `git_host.py`, `remote_auth.py` and README § Host-side git
  hardening (fact 6). ADR-0002 addendum, §1: the push runs from `FLEET_HOME`
  to the `ResolvedRemote`, from the verified quarantine ref, under the tick
  lock. The Consequences bullet on #193 gets one line: the workspace is no
  longer a host-side git target after launch.
- Tests: the rest of N41's (b) tests inverted. With the workspace's `.git`
  replaced or redirected, `url.<base>.insteadOf`, `core.sshCommand` and
  `receivepack` set, the specified push lands in the target remote, runs
  nothing of the agent's, and the loopback listener sees no PAT for an
  agent-chosen host. Cleanup removes a workspace whose `.git` was replaced.
  `ResolvedRemote` refuses a host mismatch.

Cut line: none inside the unit; all of it is Juval's D and E. If it runs long,
stop at a green commit and add an SQ7g3b row for what's left. Never cut the
`ResolvedRemote` and its test.

### SQ7g4 · floated (~0.5 d; not started from this file without Rich)

- The ADO helper answers only for its own `host=` (Juval's optional item). It
  changes bytes SQ7 pinned, so it waits on Rich's call.
- The dry-run approximation's polish (e.g. reporting the would-be commit count
  from `bundle list-heads` plus the recorded base instead of "tip ≠ base").

### SQ7g5 · the agent's side of the bundle (~0.5 d; N43; after SQ7g2a, which fixes the bundle contract)

Code: `domain.py` (`IncrementContext`), `manifest.py` (`write_increment_context`),
`supervisor.py` (where `increment.json` is written), `_templates/runner-skill.md`,
README (the upgrade line); the manifest and scaffold tests. Not
`runner-wrap.sh` (N43).

- `increment.json` gains the recorded base (SQ7g1 records it host-side),
  as `base_commit` (Eric, N44). The host writes it before launch, as
  today's fields.
- The runner-skill template's final act becomes two writes: the bundle of the
  Attempt's branch from that base (`git bundle create`, run by the agent in
  its own workspace) into `.squadra/commits.bundle` (Eric, N50), then `outcome.json`
  last, so a valid manifest still implies a completed run. Its contract text
  says the bundle is how commits reach the host, and that the host reads
  nothing else of the repository.
- The bundle is written on every exit the runner chooses, not only in the
  final act (Rich, 2026-12-04, N43): the `needs-decision` and `failed`
  parks, and step 6's transient-failure exit ("exit non-zero without a
  manifest"), which writes the bundle and still no manifest. The template
  says an exit with no bundle keeps no commits.
- Not here (N43): no exit-time backstop in `runner-wrap.sh`, and no
  `compose exec` before a host-side stop. A wrapper checkpoint during the
  run waits on its trigger and belongs to the in-container runner's wiring.
- README: one upgrade line telling consumers to update their copy of the
  runner skill (squadra never overwrites a scaffolded copy).
  app-backend's copy (`.claude/skills/afk-slice-runner/SKILL.md`) is Rich's
  coordinated change; note it in the ledger, don't write it.

Cut line: the base field and the template's bundle step can't be cut.

## Out of scope for every unit

- Wiring the push (G2), the PR create, or the in-container runner (the
  command override).
- The review-response path (SQ20, N50): a review answer is a fresh Attempt
  (Rich, N50), and nothing is built for it here.
- SQ12's glossary and ADR-0007 (its own unit) and SQ14's claim contract.
- SQ7f (the shared supported-remote check) and SQ7h (the compose-boundary
  guard and host-held compose copy). SQ7h's host-held copy changes what
  app-backend's `..` resolves to, so it needs app-backend's `FLEET_WORKSPACE`
  rename first (noted on SQ7h's row); don't build it.
- SQ7c, N38's `agent_environ` gap.
- Any write to app-backend (`gswa-backend`), claude-skills or board-knowledge.
  The app-backend rename, the `AGENT_UID` change and app-backend's runner-skill
  copy (the bundle step, SQ7g5) are Rich's.
- Any tick, live or dry, against a real board; any network git op; starting
  `gswa-fleet-host`; any container run on Rich's Mac.

## Wrap-up (each unit)

Run the four validation commands in `CLAUDE.md`. Update
`docs/board-writes/LEDGER.md`: the unit's row status, a note for anything a
later unit or Rich needs (recorded choices, cuts, Eric's names), and the
session log. Commit, push, open the PR. Tell Rich the PR URL, what was built
and what was cut, and (after SQ7g5) that app-backend's runner-skill copy needs
the bundle step.
