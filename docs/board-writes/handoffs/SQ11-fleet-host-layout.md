# Handoff: SQ11 · the fleet-host's layout, now that it may host many fleets (board-writes, part 11)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this file.
The session runs `/ask-juval`, then `/ask-eric`, records both, and asks Rich to
rule. It builds nothing.

Gate: the ledger-sync session (`handoffs/SQ11-pre-ledger-sync.md`) done and
its PRs merged, on squadra `main` after PR #84 (`92d51c3`, N47), and no other
board-writes unit in flight. If that session changed anything this handoff
relies on (a row, a note number, a fact), it updated this file; read its
session-log row "Ledger sync (claude-skills)" first.
Fetch first, then fast-forward the `feat/board-writes` worktree
(`.claude/worktrees/board-writes`) and the main checkout to `origin/main`. If
either can't fast-forward, stop and tell Rich. Not alongside SQ7g2 or SQ12–SQ15
(one board-writes PR at a time).

**Since this file was first written** (PR #82), three things merged:

- PR #81 (`c9e9e29`): Eric's _Vertical_ note in `GLOSSARY.md`, ledger N46.
  Unrelated to the fleet-host.
- PR #83 (`9030cf3`): this handoff's gate after #81.
- PR #84 (`92d51c3`): **N47**, from claude-skills T2-auth-record (2026-12-07).
  It rules parallel hosts (i′), the claim contract, the attempt budget and the
  agent PR author, and adds rows SQ12–SQ15. Several of its rulings answer part
  of this session's question; see facts 8–12. **N47 is ruled: don't reopen
  it.** Ask the advisors what the layout should be given it.

So this session's ruling note is the next free one: **N48**, or **N49** if the
ledger-sync session took N48 (its session-log row says). Its session-log row
goes after the last row. The dependabot PRs (#13, #14) are not board-writes
units and don't block the gate.

## Context

PR #80's second review asked where the default `workspace_dir` lands on the
fleet-host. The answer came from squadra's provisioning, not the VM (ledger
N45, "Second review", C):

- `FLEET_HOME=/opt/squadra/app-backend`. `/opt/squadra` is an ordinary
  directory that cloud-init creates and hands to `azureuser`.
- No data disk, mount or symlink is set up, and the first `fleet-tick` clones
  app-backend straight into that path.
- The default puts workspaces at `/opt/squadra/app-backend.workspaces`, beside
  `FLEET_HOME` on the OS disk.

Rich, 2026-12-06: "The issue is I created that a long time ago, before squadra,
and I thought I would only develop one application `gswa-backend` but that has
now changed with squadra, that may be working across many repos and projects at
a time." (squadra's docs call that repository `app-backend`.)

So the layout was sized and named for one application, and squadra already has
a model for many fleets on one host (one fleet per repository, ledger N34–N36),
which N47 extends: a fleet runs on one host at a time, a host may run several
fleets, and a host holds credentials for one trust domain. This session asks
what the host's layout should be under those rulings, and what changes where.

Read only these:

1. squadra `CLAUDE.md`; `docs/board-writes/LEDGER.md` rows SQ5g, SQ5g2, SQ7c,
   SQ7h, SQ7i, SQ10 and SQ11; notes N34, N35, N36 (one fleet per repository),
   N42 (Q2, where workspaces live), N45 ("Second review") and **N47** in full
   (parallel hosts); rows SQ12, SQ13, SQ14 and SQ15.
2. The provisioning: `docs/fleet-host/cloud-init.fleet-host.yaml`,
   `docs/fleet-host/fleet-host-activate.sh`, `docs/fleet-host/goss.yaml`,
   `docs/fleet-host/SMOKE.md`; the units `src/squadra/_units/squadra.service`
   and `squadra.timer`; `cli.py` `install-units` and `fleet-tick`.
3. The code that derives host paths: `config.py` `default_workspace_dir` and
   `_resolve_workspace_dir`; the five `fleet_root` defaults SQ7i lists;
   `repo.py` `ensure_app_repo` (the first tick's clone).
4. ADR-0002 §11 (the fleet-host) and the SQ7g addendum §2.
5. N47's sources in board-knowledge `sessions/`, for the advisors' own
   reading: `2026-12-07-juval-parallel-hosts-claim-contract.md` (sections 3
   and 4), `2026-12-07-eric-claim-lease-rehost-terms.md` and
   `2026-12-06-juval-github-app-host-switching.md`.

## Facts found while writing this handoff (verify them, don't trust them)

1. **One fleet's parameters are host-wide files.** cloud-init writes one
   `/opt/squadra/fleet-host.env` with a single `FLEET_NAME=app-backend`,
   `FLEET_HOME`, `FLEET_APP_REPO_URL`, `FLEET_ADO_ORG`, `FLEET_ADO_PROJECT` and
   `FLEET_KEY_VAULT`, one `/opt/squadra/PINNED_VERSION` and one venv
   (`/opt/squadra/venv`). `fleet-host-activate.sh` reads that one env file and
   installs one fleet's units.
2. **The units are already per fleet.** `install-units` renders
   `squadra-<name>.service` and its timer from the `[fleet] name`, with
   `FLEET_HOME`, `FLEET_ROOT`, `FLEET_APP_REPO_URL` and `FLEET_KEY_VAULT` in
   each unit. It refuses a second fleet whose repository another fleet's
   service on the host already serves (SQ5g2).
3. **Everything sits on the OS disk.** cloud-init has no `disk_setup`,
   `fs_setup` or `mounts`. The VM is a Standard D4s v5 (4 vCPU, 16 GiB) in West
   US 3, per Rich's portal screenshot of 2026-12-06; its OS disk size isn't
   recorded anywhere in squadra. The VM is deallocated, so none of this is
   checked live. On next start: `readlink -f /opt/squadra/app-backend`,
   `df -h /opt/squadra`, `lsblk`.
4. **Per-fleet state lands in three places today.** `FLEET_HOME` (the clone),
   `fleet_root` (default `FLEET_HOME/.claude/fleet`, inside the clone; SQ7i
   plans to move it) and `workspace_dir` (default `<FLEET_HOME>.workspaces`,
   beside the resolved `FLEET_HOME`). With N fleets under `/opt/squadra`, the
   defaults give `/opt/squadra/<name>`, `/opt/squadra/<name>.workspaces`, and
   later SQ7i's state sibling, all next to the host-wide `venv`, `fleet-host.env`
   and `PINNED_VERSION`.
5. **Workspace size.** Since PR #82 each Attempt's workspace holds the base
   commit's history (an `init` plus a fetch of that one commit), still a full
   object copy of that history per Attempt. `cap` Attempts per fleet can be live
   at once (`FLEET_MAX_RUNNERS`), times the number of fleets.
6. **Host-wide resources shared by every fleet.** One native Docker daemon
   (compose project names carry the fleet name, SQ5g); one Key Vault with the
   ADO-shaped secret pair (`fleet-ado-pat`, `anthropic-api-key`), where SQ7c
   would derive the secret set per fleet (todo, on its trigger); one `azureuser`
   that owns `/opt/squadra` and runs every unit.
7. **Pinning is host-wide.** One venv and one `PINNED_VERSION` mean every
   fleet on the host runs the same squadra version and upgrades together.

From N47 (ruled 2026-12-07; quoted from the ledger, verify against it):

8. **One host at a time per fleet; several fleets per host.** "A fleet runs on
   exactly one host at a time. A fleet lease on the board enforces this, and a
   named operation, rehost, transfers it." "FLEET_MAX_RUNNERS is per holder:
   this fleet's runner cap on this host." Deferred: (ii), one fleet on several
   hosts; deferred indefinitely: (iii), several fleets on one repository
   (N34 (A′) and SQ5g2 stand).
9. **The host has an identity outside the repository.** "The host id is
   configured once per host (for example in `~/.config/squadra/`), never in
   `squadra.toml`, and is stamped into fleet_root as a check." A holder is
   (fleet name, host id).
10. **`fleet_root` is a cache.** "The board is the only shared state;
    fleet_root is a host cache." Must not: "Make a rehost depend on copying
    fleet_root." This bears on SQ7i (where `fleet_root` lives).
11. **One trust domain per host.** "Each trust domain (the owner of a
    repository and its board) has its own agent PR author ... A host holds
    credentials for one trust domain, and each host has its own credential."
    squadra gets its token from a credential Utility (SQ13), never `gh`'s own
    login. So "many repos and projects" on one host means many repositories
    of one owner; repositories of another owner need another host.
12. **What must not carry the host.** Must not: "Put the host into the fleet
    name, tag prefix, compose project or branch template."

## The session

1. **Check the gate** and the facts above. Say which facts were wrong.
2. **`/ask-juval`** (the skill's steps: a `board-juval` subagent, the question
   and the facts quoted verbatim, no recommendation, so he answers blind).
   Question: "The fleet-host's layout was provisioned for one application
   before squadra existed. squadra may now run fleets for many repositories and
   projects on it at once. Given these facts, what should the host's layout
   be: where each fleet's `FLEET_HOME`, `fleet_root` and workspaces live, what
   stays host-wide (venv and version pin, env file, Key Vault, Docker, user)
   and what becomes per fleet, and whether a data disk is warranted? What has
   to change in squadra, what only in provisioning, and when, priced against
   SQ7i, SQ7c, SQ7h, SQ10 and SQ12–SQ14? N47 is ruled and not reopened." Pass
   facts 1–12, Rich's quote, and the file list above.
3. **Settle Juval's blocking questions with Rich** before Eric, one at a
   time.
4. **`/ask-eric`**, same steps with a `board-eric` subagent. Question: "With
   many fleets on one host, what are the names: the host, `/opt/squadra` and
   what sits in it, each fleet's directories, `fleet-host.env`, and the line
   between host-wide and per-fleet? Which existing names (Fleet, `FLEET_HOME`,
   fleet home, fleet-host, `fleet_root`) still mean one thing, beside N47's
   Host, Holder, Fleet lease and Rehost (drafted, entering the glossary in
   SQ12)?" Pass the same facts, plus Juval's layout as the material to name.
5. **Put the decisions to Rich one at a time**, smallest first. Fill in the
   Choice of both session files with his words.
6. **Record.** Add the next free ledger note (N48, or N49 after the
   ledger-sync session took N48; N47 is the parallel-hosts ruling) with
   the rulings, update row SQ11 and any row the rulings touch (SQ7i, SQ7c,
   SQ7h, SQ10, SQ12–SQ14), and add build rows if a build follows. Add a session-log row. Commit on
   `feat/board-writes` with type-prefixed subjects and no Claude trailers, push,
   and open a PR. Don't merge.

Out of scope: changing cloud-init, the units or any code; starting the VM.
Starting the VM to check fact 3 is Rich's call, and it's the only live step.
