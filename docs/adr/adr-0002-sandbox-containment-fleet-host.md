# ADR-0002 — Sandbox containment + dedicated fleet-host

- Status: **Accepted** — resolved via `/grill-with-docs` 2026-06-15; implemented
  across slices F1–F5 (the pure `LifecycleEngine`, the `SandboxAccess` /
  `CleanupAccess` / `WorktreeAccess` seams, the orchestration cutover, and the
  fleet-host runtime + secret bootstrap).
- Date: 2026-06-15
- Context origin: the fleet's original, uncontained tmux design (pre-extraction).
  The consumer side of this decision (sandbox image stage, `.squadra/` compose,
  skill-contract rewrite) is recorded in the consuming repo.
- Builds on: [ADR-0001](adr-0001-board-provider-seam.md) (the `BoardAccess` seam +
  configure-not-customize posture this extends to the new ResourceAccess seams).

## Context

The original AFK fleet ran each slice's Claude agent **uncontained** on
the developer dev container: the agent shared the host's credentials (the ADO PAT,
the Anthropic key), had unrestricted network, and did its own board/remote writes.
That is an unacceptable security boundary for an unattended agent that executes
model-authored code — a prompt-injection or a runaway run reaches the PAT, the
remote, and the whole network.

This ADR gives the fleet a real boundary: run each slice's agent in a **per-slice
ephemeral Docker compose project** (a *sandbox*) with no credentials and no network
except the Anthropic API, and move the supervisor onto a **dedicated Azure Linux
fleet-host VM** that holds the PAT + the Docker socket and performs all board /
remote / secret operations host-side. The agent becomes **commit-only**.

It realizes this in Python, extending squadra, and **aligns with — but does not
complete** — the Löwy closed-architecture target (new ResourceAccess seams + a pure
engine; no `SupervisorManager` restructure yet, which stays the standing P2).

## Decision

The resolved design — the spine the slices implement. Section numbers are stable:
the code cites them (e.g. `§5`, `§11`, `decision 2`).

1. **Handoff model — outcome manifest + host finalize.** The agent is a single
   end-to-end headless session that writes a structured `.squadra/outcome.json`
   into the bind-mounted `/work` worktree as its final act, then exits 0. The
   supervisor reads it host-side and performs **all** board/remote writes via
   `BoardAccess` (push, PR open, work-item links, QA Task, comments, tags). Per-Task
   live board mirroring during TDD is dropped in the fleet path.

2. **Worktree ownership is host-side.** Because the agent has no remote, the
   supervisor owns git: it fetches `origin/main`, creates the slice worktree on the
   branch, and bind-mounts it as `/work` **before** launch. The agent starts already
   on the branch (no `EnterWorktree` in the agent). Sandbox git identity is a
   throwaway local `user.name/email`, no credentials. Realized by `WorktreeAccess`.

3. **Completion signal = the `(exit, manifest, commits)` triple.** The FSM keys the
   transition on `(container_exit_code, manifest_present_and_valid, commits in
   base..HEAD)`: exited-0 + valid manifest + commits → finalize per `parked_state`;
   `parked_state=needs-decision` → tag + comment, no PR; exited-nonzero or
   malformed manifest → crash edge; alive + heartbeat stale → `agent-timeout`.

4. **`LifecycleEngine` = subsuming, derived-state, fact-driven FSM.** One pure
   `facts → (State, actions)` engine subsumes the old finalize/reap/claim passes.
   `State` is a **projection of observed reality each tick**, not independently
   persisted — preserving crash-only idempotence. The claim **budget** is
   cross-slice, so it stays an orchestrator concern (the engine emits per-slice
   `CLAIMABLE`; the orchestrator claims up to `cap`).

5. **Sandbox exec model — agent-as-command, one-shot, inspect-driven.** The compose
   `agent` service's command *is* `runner-wrap → claude`. `SandboxAccess.launch`
   does build + `compose up -d` and returns immediately (non-blocking tick
   preserved); container lifecycle == agent lifecycle; `docker inspect
   .State.ExitCode` *is* the agent exit code. `SandboxAccess` = `launch / inspect /
   logs / teardown / exec`; it **replaces the old `Launcher`** and absorbs
   `pid_alive` into `inspect`. tmux leaves the runner path.

6. **Finalize cleanup — deterministic `CleanupAccess`, no LLM.** The supervisor
   knows the merged branch (it opened the PR), so finalize deletes the branch +
   prunes the worktree + `compose down -v` deterministically. The fleet makes
   exactly **one** claude call (the contained runner); the auth-probe guards the
   claim path only.

7. **Failure-edge policy — differentiated.** `build-failed` + agent-crash +
   `agent-timeout` → retry under `max_attempts`, escalate on exhaustion.
   `egress-denied` → **escalate immediately** (security signal; comment the denied
   host, extracted from the egress-proxy log). `teardown-failed` → orthogonal
   non-blocking leak-sweep; never blocks the slice's board lifecycle.

8. **Egress — tight allowlist + dual-homed proxy + `internal` net.** agent +
   throwaway `sql`/`redis` + egress-proxy on an `internal: true` network (the agent
   has no default route out). The dual-homed egress-proxy is the only path out;
   agent sets `HTTPS_PROXY=http://egress-proxy:8888` + `NO_PROXY` for the sidecar
   names. Allowlist is **`api.anthropic.com:443` only** (resolved empirically). The
   CLI's auto-updater + telemetry + error reporting are disabled via the umbrella
   `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`. IMDS `169.254.169.254` is
   unreachable two ways (no route on the internal net; the proxy refuses CONNECT to
   it). The proxy is **tinyproxy** (`FilterDefaultDeny On` + anchored
   `^api\.anthropic\.com$` + `ConnectPort 443 563`), chosen over squid on footprint.

9. **Sandbox image — purpose-built `sandbox` stage on `builder-base`.** Reuses
   the consuming repo's `builder-base` venv (= CI deps, zero parity gap) + pinned `claude`
   (updater off) + `git` + the test toolchain; strips `az`, `tmux`, `sudo`, and the
   baked `COPY . .` (source arrives via `/work`). Consumer-owned.

10. **Dependency-changing slices park `needs-decision`.** A `uv.lock`/`pyproject`
    edit makes the baked venv stale and `uv sync` needs blocked PyPI egress. The
    runner detects this early and parks `needs-decision` — keeps egress tight.

11. **Fleet-host VM — systemd + managed-identity → Key Vault.** A dedicated Azure
    Linux VM with native Docker. `squadra.timer` fires a oneshot `squadra.service`
    running `squadra fleet-tick` every N minutes (crash-only per tick fits
    `Type=oneshot`). squadra is installed into a pinned VM venv; cloud-init
    bootstraps Docker + the venv + the units. The VM **managed identity → IMDS → Key
    Vault** `get` reads the PAT + `ANTHROPIC_API_KEY`: the supervisor holds the PAT
    in its own process env (for `BoardAccess`); the compose `agent` env carries
    **only `ANTHROPIC_API_KEY`**. `squadra.secrets.agent_environ` is the enforced
    projection: `fleet-tick` injects it into `ComposeSandbox`, which adds it to
    `compose up`'s environment and to no other docker call. Every docker call
    otherwise gets only an allowlist of the host's environment (what the docker
    client needs), so a consumer's compose file can't interpolate the PAT or any
    other host credential (SQ13a, N58; it closes N38). Proxy URLs pass without
    their userinfo, `SSH_AUTH_SOCK` only to an `ssh://` `DOCKER_HOST`, and a host
    adds non-secret names through `FLEET_DOCKER_ENV_PASSTHROUGH` (an environment
    variable, not `squadra.toml`, which agents write). A tick without Key Vault
    (`squadra tick`, the tmux ticker) projects the key from the host's
    environment the same way. `ANTHROPIC_API_KEY` is the only agent credential
    squadra supports; another form (an OAuth token) would come in through this
    projection, never through docker's environment, and a mounted credentials
    file is out of scope, since squadra can't check what it doesn't deliver
    (N58, PR #101 review round two). The PAT-exclusion is contract-tested. Secrets are fetched per tick
    into the process env and **never written to disk** (no `EnvironmentFile`). This
    retires `fleet-autostart.sh` / `fleet-cron.example` / the boot-time tmux ticker
    in favor of systemd. `squadra install-units` renders the packaged unit
    templates against the host; installing them does **not** enable the timer.

12. **Resource bounds — two-lever.** `FLEET_MAX_RUNNERS` keeps its meaning (claim
    budget = max concurrent slices), re-sized to *VM capacity ÷ per-slice
    footprint*; per-container `cpu`/`mem` limits live in the `.squadra/` compose.
    `MAX_RUNNERS=0` stays claim-suppression-only.

13. **Skill contracts — fleet "produce-artifacts" mode.** Reads move host-side (the
    supervisor injects a read-only `.squadra/slice.json`); write-tails move
    host-side via the manifest (`/tdd` fleet mode commits + drafts PR title/body into
    the manifest; `/qa` fleet mode writes `qa.md` + records its path; the runner
    emits the manifest instead of writing tags). Skills stay human-usable.

14. **Löwy fit — align, defer formal restructure.** New ResourceAccess contracts
    (`SandboxAccess`, `CleanupAccess`, `WorktreeAccess`) + the pure `LifecycleEngine`;
    `run_tick` refactored to facts→engine→execute; dry-run wrappers extended to the
    new seams. **No** `SupervisorManager` restructure — that stays the P2.

15. **Scope — single-repo execution, multi-repo-ready seam shape.** Ship containment
    for one fleet only; the `.squadra/` compose + `sandbox` stage are
    target-repo-owned by convention; `SandboxAccess` is provider-blind in shape.
    Multi-repo is a later config extension, not a rearchitecture.

16. **Cutover — clean, seam-granular.** The container path **replaces** the tmux
    path (no dual-substrate flag). Safety = contract tests + squadra dry-run, then a
    staged live smoke on the new VM **before** enabling the systemd timer. Fleet
    activation is manual/opt-in, so there is no live prod to regress.

## Consequences

- The agent can no longer leak the PAT or reach the network beyond Anthropic; a
  compromised run is contained to a throwaway compose project and a commit-only
  worktree.
- The supervisor is the single writer to the board/remote, simplifying idempotence
  and auditing, at the cost of a host-side finalize step the agent used to do.
- Operating the fleet now requires a provisioned VM + Key Vault + a managed-identity
  `get` grant; the on-host acceptance is codified as an executable `goss` spec rather
  than a manual checklist (see `docs/fleet-host/`).
- The tmux *ticker* is retired on the fleet-host (systemd owns scheduling);
  `fleetctl.sh`'s `start/stop/status/log` remain only for hands-on local/dev runs.
- Host-side git ops are hardened against the sandbox-escape vector the commit-only
  worktree opens (Issue #193). Every host-side git invocation is built through
  `squadra.git_host` and pins `-c core.hooksPath=/dev/null`, so a hook the agent
  plants in the bind-mounted worktree (or an agent-set `core.hooksPath`) cannot
  execute when a supervisor-context git op (worktree create/archive/prune, branch
  delete, `base..HEAD` commit count, the app-repo bootstrap, and the future
  push/PR-create) later runs against that worktree. The same builder clears git's
  dubious-ownership refusal with a `safe.directory` **scoped to the exact checkout
  path** — never the `safe.directory=*` wildcard, which (paired with a planted
  hook) would reopen the escape this control closes.

## Alternatives considered

- **TypeScript / sandcastle rewrite** — rejected (`/grill-me` 2026-06-15): a
  Python + Docker-`SandboxAccess` containment reuses squadra wholesale and the
  existing `builder-base` venv (zero parity gap).
- **DooD / DinD on the dev container** — rejected: native Docker on a dedicated VM
  avoids socket-sharing escape surface and the dev container's credential blast
  radius; the VM is the trust anchor.
- **squid** for the egress proxy — rejected on footprint; tinyproxy is ~10× lighter
  and equally precise for an exact-host CONNECT allowlist (§8).
- **Secrets via a systemd `EnvironmentFile`** — rejected: writing the PAT to disk,
  even 0600, violates the no-secret-on-disk posture; `fleet-tick` fetches into the
  process env and execs the tick (§11).
- **Keep the tmux ticker on the fleet-host** — rejected: a oneshot service under a
  timer is crash-only by construction and needs no tmux/cron on the VM (§11, §16).

## Addendum — squadra installs from public PyPI (2026-06-24)

squadra was first moved off Azure DevOps to a
private GitHub repo and the fleet-host pip-installed it with a `squadra-github-pat`
Key Vault secret (git+HTTPS via an env-var credential helper). squadra has since been
**published on public PyPI** (MIT, no third-party runtime deps), so that GitHub-PAT
step is retired:

- `fleet-host-activate.sh` now installs squadra **credential-free** from PyPI:
  `pip install --upgrade --force-reinstall "squadra==${SQUADRA_VERSION}"`. The version
  is pinned via `SQUADRA_VERSION` (env file) defaulting to `/opt/squadra/PINNED_VERSION`
  — the version-pin successor to the old commit pin. Activation reads **nothing** from
  Key Vault and needs no GitHub/ADO credential. The `squadra-github-pat` secret and
  `SQUADRA_REPO_URL`/`FLEET_GITHUB_PAT_SECRET` env vars are gone.
- `fleet-ado-pat` — the Azure DevOps PAT, unchanged: fetched at tick time
  (`squadra.secrets`) for the app-backend clone (`FLEET_HOME` / `FLEET_APP_REPO_URL`)
  and the ADO board ops. The §11 agent-env PAT-exclusion is unchanged.

The fleet-host now holds a single tick-time secret pairing in Key Vault
(`anthropic-api-key` + `fleet-ado-pat`); there is no install-time credential at all.
app-backend and the board stay on Azure DevOps; only squadra's *distribution* moved
to PyPI.

## Addendum — the Attempt's Workspace, its commits and the push (SQ7g, 2026-12-04)

Ledger notes N41–N43 (board-writes) found that decision 2's linked worktree fused
two Resources with opposite owners: the agent's place to work and `FLEET_HOME`'s
repository. Under the agent's mount git in `/work` could not find its git dir, and
with `FLEET_HOME/.git` reachable one `git config` there rewrote `FLEET_HOME`'s
config. Rich ruled Juval's proposal (options 3 + 2) on 2026-10-28 and its transport
(2b, a bundle the agent writes) on 2026-12-03. This addendum restates three
decisions; SQ7g1 builds §2, SQ7g2 §3, SQ7g3 §1.

**§2, restated: host-side git is `FLEET_HOME`'s; the Workspace is the agent's.**
Everything git does on the host side is host-owned: `FLEET_HOME`, the quarantine
ref, the import, the push. Each Attempt gets its own **Workspace** (GLOSSARY): a
standalone repository the host makes at the claim and the agent owns from launch
on. The supervisor fetches the target remote, records the Attempt's base commit
(the commit `origin/<base_branch>` resolves to in `FLEET_HOME`) under
`fleet_root/<item>/base-commit`, then makes the workspace with `git init`,
fetches that one commit into it from `FLEET_HOME` (no tags, no `FETCH_HEAD`) and
checks out the Attempt's branch at it. No remote is ever added, and the create
fails closed unless `HEAD` is the base commit and the Attempt's branch is the
only ref: `FLEET_HOME`'s local branches and tags are a human's state, and an
unpushed commit on a local `main` would pass the import's verification as the
agent's own (Juval, ledger N45). The fetch copies objects through git's
transport, so no file shares an inode with `FLEET_HOME` (a plain local clone
hardlinks its object files, which would let the agent rewrite them). In that
order, so a workspace exists only if its base commit was recorded first. Those pre-launch steps are the only
host-side git ever run with the workspace as the working directory: inside
`WorkspaceAccess.create`, before the agent has it, on a repository the host just
made. After launch the host runs no git in it. Workspaces live outside
`FLEET_HOME`, by default in `<name>.workspaces` beside `FLEET_HOME`'s resolved
path (a symlinked `FLEET_HOME` puts them beside its target, on its volume), and an
absolute `[pipeline] workspace_dir` may move them, never overlapping `FLEET_HOME`
or `fleet_root`. Every exit short of finalize removes the workspace (without
following symlinks); nothing is archived. Each runs one resumable sequence
(board-writes SQ7g2b, ledger N57): the ending is decided and written into
`fleet_root/<item>/pending-exit.json`; then the sandbox is torn down, the
Attempt's commits are imported (§3), its exit record is written
(`fleet_root/<item>/exit-<n>.json`, which the tick never reads) and the
workspace is removed, each only after the one before it worked; the ending is
written to the board last. A step that fails leaves the pending exit, which
outranks every other fact on the next tick and resumes from the first
incomplete step. Realized by `WorkspaceAccess` (`BundleWorkspaceAccess`),
`CleanupAccess.remove_workspace` and the supervisor's `_run_exit`.

**§3, restated: the completion triple's commits are `base..tip` of the Attempt's
quarantine ref in `FLEET_HOME`, imported from the bundle its agent handed over.**
The agent hands its commits over as a git bundle of its branch from the base
commit, `.squadra/commits.bundle` in its workspace (2b, ledger N43). Once the
Attempt's container has exited, the supervisor imports it during fact-gathering
(`WorkspaceAccess.import_commits`, a write that the dry-run decorator absorbs), in
this order: it refuses to run as root; it copies the bundle to
`fleet_root/<item>/commits.bundle` without following a symlink at the workspace,
`.squadra` or the bundle, refusing anything but a regular file, so the agent can't
point the host at a host file or change the bundle while git reads it, and refusing
a bundle over a fixed size cap, so the agent can't fill the host's disk (ledger N53);
it makes a scratch repository, `fleet_root/<item>/import-scratch.git`, bare and
borrowing `FLEET_HOME`'s objects, has git check every object in the copy's pack
there (`git index-pack --fsck-objects`, which works on every git version tested,
unlike `fetch.fsckObjects` on a bundle, ledger N54), and fetches only
`refs/heads/<branch>` into it from the copy, whatever else the bundle lists, so a
bundle git rejects leaves nothing in `FLEET_HOME`, not even git's temporary pack
(ledger N55), and git is given that repository by `--git-dir`, never left to
discover it, so a broken one can't send git up into `FLEET_HOME`; it fetches that branch on into a scratch ref,
`refs/squadra/import/<item>/<attempt>`, in `FLEET_HOME` (no tags, no
`FETCH_HEAD`), as a pack of its own that borrows nothing; and only once the
scratch ref resolves to a commit does it point the Attempt's quarantine ref,
`refs/squadra/quarantine/<item>/<attempt>`, at it. The scratch repository, the copy
and the scratch ref are deleted whatever happened. The import never deletes a
quarantine ref, so a later tick's re-import can't destroy one an earlier tick
kept. An attempt number can be claimed more than once, and a ref left under it
must never verify as the new Attempt's, so the **claim** deletes it: after the
claim's fetch and before the base commit is recorded,
`CleanupAccess.delete_quarantine_ref(item, attempt)` deletes it, and a failed
delete claims nothing (Juval, ledger N52; this replaces the import's delete-first
step). No git runs with the
workspace as its working directory or as a repository argument: the host reads
the bundle as a file, so the workspace's config, hooks and alternates never come
into play. The result is `CommitsKept`: the `QuarantinedTip`, or `NoCommitsKept`
with a closed, host-written cause (no bundle handed over, bundle refused, bundle
too large, import refused, import failed). The commits are then counted in `FLEET_HOME` against the
recorded base commit, never against the base ref: the tip must descend from the
base commit and `base_commit..tip` must be non-empty (a pure Engine,
`verify_quarantined_tip`). No bundle, a refusal, a failed import or no recorded
base commit all read as no commits. A dry run copies the bundle into a temporary
directory, lists its heads read-only and approximates the verdict as "the bundle
lists the branch and its tip is not the base commit". Finalize deletes every
quarantine ref of the Increment; otherwise they stay until a human deletes them.

**§1 (SQ7g3):** the push runs from `FLEET_HOME` to the `ResolvedRemote`, from the
verified quarantine ref, under the tick lock.
