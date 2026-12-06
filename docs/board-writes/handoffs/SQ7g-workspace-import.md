# Handoff: SQ7g · the Attempt's workspace, the commit import and `ResolvedRemote` (board-writes, part 7g, split SQ7g1–SQ7g5)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this file,
once per unit. Each session builds the first of SQ7g1, SQ7g2, SQ7g3, SQ7g5
whose ledger row isn't done. SQ7g4 floats and isn't started from this file without Rich asking.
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

- Each Attempt gets a standalone repository, a **Workspace**: a host-side clone
  of `FLEET_HOME` at the base commit, with no remotes, and that base recorded
  on the host.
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
   path); `docs/board-writes/LEDGER.md` rows SQ7g–SQ7g5, SQ7f and SQ7h, notes
   N41 (with Rich's rulings), N42 and N43, and the previous SQ7g unit's
   session log row and note, if any.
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
  `QuarantinedTip(attempt, ref, sha)`. "Import" is the contract and the
  bundle is 2b's transport. Write `import_commits` in full.
- **Not yet named (2b, N43):** the bundle's filename beside `outcome.json` in
  `.squadra/`. SQ7g2 asks Eric for it before writing it.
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
    Use them verbatim. Avoid "quarantine branch", bare "quarantine",
    "release"/"promote" and "archive". The Reaped, Relinquished and
    Escalated comment wordings come from the same session.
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

### SQ7g2 · the import, its verification and the Attempt's exit (~2.25 d after the 2b ruling, was ~2 d; Juval's C, A for §3)

Gate addition: SQ7g0 done (N42's rulings recorded, 2026-10-29). Build SQ7g0's
Q1 ruling as N43 re-ruled it: one exit sequence for every exit short of
finalize that imports the Attempt's handed-over bundle, the quarantine ref's
retention, and the glossary and board wording that follow. SQ7g1 built the
location.

N45 additions (Juval, adopted 2026-12-05; PR #80's review): each exit step runs
only after the previous one worked (teardown, import, persist the manifest,
remove; a failed teardown leaves the workspace in place), and the exit is
resumable: a pending-exit marker in `fleet_root/<item>/` stays until the
removal works, and every tick re-runs pending exits. Juval's test: a fake
sandbox whose teardown fails once (workspace and marker survive that tick; the
next tick tears down and removes; the marker goes), then the same with
`remove_workspace` failing once. Teardown is already the shared
`teardown(project)` verb, reading no compose file (#80). Recompute this unit's
estimate with the resumable exit before starting. Release gate: SQ7g2 merges
before squadra's first live run on the fleet-host.

Code: `workspace.py`, `manifest.py` (the bundle's filename, beside
`outcome.json`), `engines.py`, `supervisor.py` (`_build_facts`,
`_read_commits_present`, `_retry`, `_escalate`, `_escalate_egress`, the timeout
path, `_relinquish`, `_finalize`, `TickSeams`, `dry_run_seams`), `dry_run.py`,
`cleanup.py`, `status.py` (the persisted manifest result), `board.py` (the
Reaped, Relinquished and Escalated texts, both dialects); `GLOSSARY.md`,
`GLOSSARY-SETTLED.md`.

- First: `/ask-eric` by hand for the two unnamed names (the bundle's
  filename, `increment.json`'s base field; see Names), and for the no-bundle
  wording (N43): the Reaped, Relinquished and Escalated variants that say no
  commits were kept, and the `last_error` text ("no bundle handed over" is
  Juval's placeholder).
- `BundleWorkspaceAccess.import_commits(attempt) -> QuarantinedTip | None`:
  refuse as root. Read the Attempt's bundle from the workspace's `.squadra/`
  without following symlinks, refusing anything but a regular file, and copy
  it host-side (under `fleet_root/<item>/`) before git reads it, so the agent
  can't swap it mid-import. Delete the Attempt's quarantine ref first (fact
  3), then run `fetch <bundle copy> refs/heads/<branch>:<quarantine ref>` from
  `FLEET_HOME` (`work_dir=FLEET_HOME`), read the tip there, and delete the
  copy. Only that one ref is fetched, whatever else the bundle lists. No git
  runs with the workspace as `work_dir` or as a repository argument. No
  bundle: the ref is still deleted first (unconditionally, or a stale ref
  from a reused Attempt number would verify), and the import returns `None`,
  which the Engine reads as no commits (N43).
- The verification Engine, pure, in `engines.py`: takes the recorded base and
  the facts read in `FLEET_HOME` about the `QuarantinedTip` (is-ancestor,
  `base..tip` count) and returns a verdict. `commits_present` is that verdict,
  counted in `FLEET_HOME`; the workspace path leaves its signature.
- The import is a mutating seam (fact 4). `DryRunWorkspace.import_commits`
  makes the same no-follow copy, runs a read-only `git bundle list-heads` on
  it, logs `[dry-run] WOULD import`, and approximates commits as "the bundle
  lists the branch and its tip ≠ base". Fix the `TickSeams` docstring's
  read/write lists.
- **The exit sequence (SQ7g0, Q1; Juval's option C).** One sequence for every
  exit short of finalize: retry, escalate, egress-escalate (today
  `_escalate_egress` only tears down and leaves the workspace in place),
  timeout and relinquish. Each trigger stays in its own code, and all five
  call the sequence after the container is stopped:
  1. import the Attempt's handed-over bundle into its quarantine ref (N43
     re-ruled Q1: a bundle, not whatever commits the workspace holds);
  2. persist the manifest result (`read_manifest`'s data, not a copy of the
     file) under `fleet_root/<item>/`, keyed by Attempt;
  3. `remove_workspace`.

  The sequence runs unconditionally whenever the workspace exists. That
  includes relinquish and timeout, which the gather never imports, and
  retry and escalate, where the import runs a second time; accept that. It
  is gated on the workspace being present and runs in that order, so a
  rerun after an interrupted exit skips the import and the ref survives.
  An import refusal (root, a symlinked or non-regular bundle) goes in
  `last_error`, and the workspace is removed anyway. An exit with no bundle
  (Rich, 2026-12-04, N43) keeps no commits: no ref, `last_error` says no
  bundle was handed over, the board comment says no commits were kept, and
  the workspace is removed.
- **Retention.** Finalize deletes every `refs/squadra/quarantine/<item>/*`
  (`delete_quarantine` for the Increment). Otherwise refs stay until a human
  deletes them. Build nothing finer.
- **Words.** The Reaped, Relinquished and Escalated comments (ADO and GitHub)
  take Eric's wording: workspace removed, commits kept in quarantine ref
  `refs/squadra/quarantine/<item>/<n>`, or Eric's no-bundle variant when the
  Attempt handed over no bundle (never the promise unconditionally); Escalated's clean restart says to
  inspect or delete `refs/squadra/quarantine/<item>/*` in `FLEET_HOME` first.
  The glossary takes Eric's Quarantine ref, Attempt and Relinquish entries
  verbatim, plus GLOSSARY-SETTLED rows (Quarantine ref; rejected quarantine
  branch, archive; sessions `2026-10-29-eric-sq7g0-quarantine-ref-entries`).
- Juval's tests 1 and 2 (cross-user, alternates) and the fleet-host script
  are retired by N43: the host never opens the workspace as a repository.
  Their place is taken by the bundle tests below.
- ADR-0002 addendum, §3: the completion triple's commits are `base..tip` of
  the Attempt's quarantine ref in `FLEET_HOME`.
- Tests: N41's `test_b_the_commit_count_reads_the_agent_repo…` inverted (a
  fake `refs/remotes/origin/main` and one commit in the workspace read as
  nothing unless the branch imports and verifies). A stale ref from Attempt n
  never passes Attempt n+1. The import refuses on root. Bundle tests: a
  bundle that is a symlink (pointing at a host file) or not a regular file is
  refused and its target never read; a bundle listing extra refs (another
  `refs/heads/*`, a `refs/squadra/*`) lands only the Attempt's branch; a
  bundle whose prerequisite isn't in `FLEET_HOME`, or whose tip doesn't
  descend from the recorded base, imports nothing that verifies; a missing
  bundle reads as no commits; marker `core.fsmonitor`, `core.sshCommand`,
  `uploadpack.packObjectsHook`, `core.pager` and `diff.external` in the
  workspace's config never fire during the import. The dry-run decorator
  writes no ref. Juval's exit test: plant a
  marker as the workspace's `core.fsmonitor` and `core.pager` and a symlink
  pointing out of it, then run each of the five exits plus one interrupted
  and rerun exit. Assert the marker never fired, the ref resolves to the
  Attempt's tip, the manifest result is persisted, the workspace is gone and
  the symlink's target is intact. Finalize deletes all the Increment's refs.
  Juval's two no-bundle tests (N43): a workspace holding commits but no
  bundle ends each exit with no ref, a `last_error` and the workspace
  removed; and the same-key test, where an old
  `refs/squadra/quarantine/<item>/1` is present when a clean restart reuses
  Attempt 1 and leaves no bundle, so the ref must be deleted and the run must
  read as no commits, even with a valid manifest.

Cut line: the import, the Engine, `commits_present` in `FLEET_HOME`, the
dry-run seam, the exit sequence with its five callers and its test, and the
bundle tests can't be cut. The board-comment wording can trail into SQ7g3's
start.

**No fleet-host step.** The cross-user check and Rich's fleet-host step
existed to choose between 2a and 2b; the 2b ruling retired them (N43). The
uid check (fact 9) moves to the in-container runner's wiring.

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

### SQ7g5 · the agent's side of the bundle (~0.5 d; N43; after SQ7g2, which fixes the bundle contract)

Code: `domain.py` (`IncrementContext`), `manifest.py` (`write_increment_context`),
`supervisor.py` (where `increment.json` is written), `_templates/runner-skill.md`,
README (the upgrade line); the manifest and scaffold tests. Not
`runner-wrap.sh` (N43).

- `increment.json` gains the recorded base (SQ7g1 records it host-side),
  under the name Eric gave in SQ7g2. The host writes it before launch, as
  today's fields.
- The runner-skill template's final act becomes two writes: the bundle of the
  Attempt's branch from that base (`git bundle create`, run by the agent in
  its own workspace) into the filename SQ7g2 fixed, then `outcome.json`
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
