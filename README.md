<picture align="center">
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/rinman24/squadra/main/docs/assets/logos/squadra_white.svg">
  <img alt="squadra logo" src="https://raw.githubusercontent.com/rinman24/squadra/main/docs/assets/logos/squadra.svg">
</picture>

-----------------

# squadra

**Ships every increment. Unattended.**

| | |
| --- | --- |
| Testing | [![CI - Lint + Typecheck + Test](https://github.com/rinman24/squadra/actions/workflows/ci.yml/badge.svg)](https://github.com/rinman24/squadra/actions/workflows/ci.yml) [![Coverage](https://codecov.io/github/rinman24/squadra/coverage.svg?branch=main)](https://codecov.io/gh/rinman24/squadra) |
| Package | [![PyPI Latest Release](https://img.shields.io/pypi/v/squadra.svg)](https://pypi.org/project/squadra/) |
| Meta | [![License - MIT](https://img.shields.io/pypi/l/squadra.svg)](https://github.com/rinman24/squadra/blob/main/LICENSE) [![Last commit](https://img.shields.io/github/last-commit/rinman24/squadra.svg)](https://github.com/rinman24/squadra/commits/main) [![Commit activity](https://img.shields.io/github/commit-activity/m/rinman24/squadra.svg)](https://github.com/rinman24/squadra/graphs/commit-activity) |

squadra is deterministic supervisor and per-increment runner machinery for an
unattended, board-driven Claude implementation fleet. It runs the implementation
phase (`/tdd` → `/qa`) across many increments at once, hands-off, with board
work-item state as the single source of truth at every tier. squadra speaks a
provider-neutral 4-bucket `Lifecycle` (queued / active / done / withdrawn); a `BoardAccess`
adapter translates that to a concrete board's native semantics at the boundary.
Provider-neutral by design — Azure DevOps (the `az` CLI) ships today; GitHub and
GitLab are next, tracked backlog adapters the same contract-test suite will
validate. Every fleet process is stateless or short-lived and reconstructs its
view from the board on each run.

squadra is the packaged, reusable extraction of a fleet originally built inside
a private backend project. Its provider-neutral seam is
[ADR-0001](docs/adr/adr-0001-board-provider-seam.md) and its
[design note](docs/design/board-provider-seam.md). The package ships the
**deterministic machinery + its tests + scaffolding** — the agent-side skills
(`/afk-increment-runner`, `/tdd`, `/qa`, `/cleanup-merged-branches`) are
consumer-owned and live in the consuming repo. squadra *scaffolds* genericized
templates for the ones it drives (`squadra init`), then invokes them only by
**skill name** through `claude`: scaffolding the template is not owning it, so the
runtime boundary is unchanged.

> squadra operates *on* a target repository, identified by `FLEET_HOME` (the
> current working directory by default). The installed package is never the
> working repo; the shell glue it drives ships as package data and is resolved
> via `importlib.resources`.

## Install

squadra is built with [uv](https://docs.astral.sh/uv/) + Hatchling (PEP 621,
src layout). It has **no third-party runtime dependencies** (pure standard
library); `tmux`, `git`, the board provider's CLI (the `az` CLI for the ADO
adapter, the `gh` CLI for the GitHub adapter), and the `claude` CLI must be available on the host that
runs the fleet.

```bash
# From a clone (development):
uv sync                      # create .venv, install squadra + dev tools

# As a dependency of another project (consumer):
#   editable path dep while iterating, or a git+HTTPS pin once stable
uv pip install -e /path/to/squadra
```

A single unified `squadra` CLI is installed (the API / composition root):

| Command | Role |
|---|---|
| `squadra init [--provider P] [--check]` | scaffold an annotated `squadra.toml`; `--check` validates it against the live board |
| `squadra tick [--dry-run]` | run one supervisor tick in-process |
| `squadra {start\|stop\|status\|log}` | hands-on ticker control (shells to the packaged `fleetctl.sh`) |
| `squadra increment {init\|update\|heartbeat\|show}` | the per-increment status-file ops (used by the runner wrapper) |
| `squadra board {queue\|withdraw\|origins\|scope\|partial-items}` | the increment verbs an outside planner calls (JSON on stdout, exit 0/1/2/3; [`verb-contract.md`](docs/board-writes/verb-contract.md)). `scope --parent ID` is a read: whether a parent is inside the claim scope, by the same rule that refuses `queue`. `partial-items --requests-file PATH\|-` is a read: every partial item a stopped create left, each with whether `queue` would finish it or refuse it for the proposed request naming its Origin (predecessors by Origin), by the same rule `queue` applies |

`python -m squadra.supervisor` (one tick) and `python -m squadra.status` (the
status-file CLI) remain as internal module entry points. The deprecated
`squadra-status` console script has been dropped — use `squadra increment` instead.

## Configuration

squadra reads a `squadra.toml` in the target repo (the *what* — which board,
which states, which skills) and layers it under environment + flag overrides. The
precedence, lowest to highest:

```
built-in defaults  <  squadra.toml  <  FLEET_* env  <  CLI flag
```

`squadra.toml` describes the *target* (like a kubeconfig context) and defaults the
*how* wherever it can. Schema:

| Section / key | Default | Meaning |
|---|---|---|
| `[fleet].name` | — | **REQUIRED, no default, no env or flag override.** The fleet's name and identity: 1–24 lowercase letters, digits or hyphens, starting with a letter or digit. The systemd units (`squadra-<name>.service` / `.timer`), sandbox compose projects (`squadra-<name>-increment-<id>`), the tmux ticker (`squadra-<name>-ticker`) and the default `tag_prefix` derive from it. See [Scoping](#scoping). |
| `[board].provider` | `ado` | `ado` \| `fake` \| `github` \| `gitlab`. Selects the `BoardAccess` adapter (registry in `squadra.board.PROVIDERS`). ADO ships today. `github` ships its reads, the tick's writes and `squadra board queue` / `withdraw` / `origins` / `scope` / `partial-items` over the `gh` CLI (one repository's issues on one Projects v2 board, `[board.github]`). A queue is 5 + n ordered `gh` writes, committed last by the `squadra:committed` label, and reads its Status back once: the project's "Item added to project" workflow must be off or set a queued Status ([ADR-0006](docs/adr/adr-0006-github-native-state.md)). A withdraw closes the issue as not planned. `origins` lists every issue of the repository that carries an Origin, on the project or not. GitLab is a tracked backlog adapter. `fake` is a local board in `<FLEET_HOME>/.squadra/fake-board.json` (a missing file is an empty board) for tests and end-to-end runs without a live board; it needs `[board.states]`, and its file format is documented in `squadra.fake_board`. |
| `[board].base_branch` | `main` | The branch an increment PR must complete against for finalize-eligibility. |
| `[board].tag_prefix` | `<[fleet].name>:` | Configurable namespace for the fleet's tags; detection is prefix-based (`startswith`). The five suffixes are fixed (see [Tag vocabulary](#tag-vocabulary)). Set it explicitly (or `FLEET_TAG_PREFIX`) to keep a prefix that differs from the name. |
| `[board].claim_scope` | — | **REQUIRED, no default, no env override.** `"parents"` (claim only increments under `parent_scope_ids`) or `"whole-board"` (claim every queued increment). Loading fails until it is declared; see [Scoping](#scoping). |
| `[board].parent_scope_ids` | `[]` | The parent work-item ids `"parents"` claims under. Must be non-empty for `"parents"` and empty for `"whole-board"`. |
| `[board.github].repository` / `.project_owner` / `.project_number` | — | **REQUIRED for `github`**, ignored otherwise: the `owner/name` repository whose issues are the board's items, and the owner and number of the Projects v2 board holding their `Status`. Auth is `gh`'s own. A missing key fails loading, naming it. A `project_owner` other than the repository's owner (case-insensitive) is a different trust domain: `squadra init --check` and `squadra board` refuse it, and the tick refuses claims but still reaps, finalizes and tears down what is in flight. |
| `[board.states].queued` / `.active` / `.done` / `.withdrawn` | — | Lists of the board's *native* state names mapped onto the neutral `Lifecycle` buckets (many-native→one-neutral allowed; a native name in two buckets is refused). **REQUIRED** unless the provider is ADO-Basic, which defaults to `["To Do"]` / `["Doing"]` / `["Done"]`. GitHub/GitLab statuses are user-defined, so they must be declared. On GitHub a native state is computed: `closed:completed` / `closed:not_planned` / `closed:duplicate` / `closed:` once the issue is closed (closure wins over Status), else the project Status option name; `squadra init --provider github` scaffolds the default map and [ADR-0006](docs/adr/adr-0006-github-native-state.md) gives the rules. `withdrawn` is optional (ADO-Basic has no such state). Every state on the board must be mapped: an unmapped state fails `validate_config`, it is never defaulted to a bucket. |
| `[pipeline].branch_template` | `feat/increment-{id}-{slug}` | Increment branch naming. squadra owns the `-a{attempt}` retry suffix (fixed rule, not templated). |
| `[pipeline].workspace_dir` | `<FLEET_HOME>.workspaces`, beside `FLEET_HOME`'s resolved path (a symlinked `FLEET_HOME` puts them beside its target) | Where each Attempt's workspace is made (created on first use). Absolute. Must not overlap `FLEET_HOME` or `fleet_root`. No env or flag layer. A toml that still sets the retired `worktree_dir` is refused: delete that line. |
| `[pipeline].runner_skill` | `/afk-increment-runner` | Skill the runner wrapper invokes per increment. |
| `[pipeline].tdd_skill` | `/tdd` | TDD skill name, threaded into the runner prompt. |
| `[pipeline].qa_skill` | `/qa` | QA skill name, threaded into the runner prompt. |
| `[pipeline].cleanup_skill` | `/cleanup-merged-branches` | Skill the finalize pass runs headlessly per merged branch. |

```toml
[fleet]
name             = "widgets"      # REQUIRED, no default: the fleet's identity

[board]
provider         = "ado"          # ado | fake | github | gitlab   (REQUIRED)
base_branch      = "main"
# tag_prefix     = "widgets:"     # defaults to "<[fleet].name>:"
claim_scope      = "parents"      # "parents" | "whole-board"   (REQUIRED, no default)
parent_scope_ids = [105]          # non-empty iff claim_scope = "parents"

[board.states]                    # REQUIRED unless provider is ADO-Basic; many-native→one allowed
queued = ["To Do"]
active = ["Doing"]
done   = ["Done"]
# withdrawn = ["Removed"]         # optional; every board state must map to some bucket

[pipeline]
branch_template = "feat/increment-{id}-{slug}"
# workspace_dir = "/abs/path"     # optional; default <FLEET_HOME>.workspaces (resolved path)
runner_skill    = "/afk-increment-runner"
tdd_skill       = "/tdd"
qa_skill        = "/qa"
cleanup_skill   = "/cleanup-merged-branches"
```

**Upgrading from before SQ7g:** each Attempt's workspace is now a standalone
repository in `<FLEET_HOME>.workspaces` (beside `FLEET_HOME`'s resolved path),
outside `FLEET_HOME`, not a linked worktree under `.claude/worktrees`. `squadra init` used to write
`worktree_dir = ".claude/worktrees"` into every `squadra.toml`; loading now refuses
that key, so delete the line (don't rename it). A `status.json` from before SQ7g
(it has `worktree`, not `workspace`) is refused per item, and the rest of the
tick goes on: a claimed Increment with one is left alone, logged every tick,
until you clean it up by hand; any other item with one is skipped, logged every
tick, until you delete that `status.json`. Linked worktrees an older squadra
left in `FLEET_HOME` are not pruned for you: run `git worktree prune` there once
they're gone. A consumer compose file that bind-mounts `${FLEET_WORKTREE:-..}`
still works (its `..` resolves to the workspace); squadra now sets
`FLEET_WORKSPACE`, so rename the variable to the required form
`${FLEET_WORKSPACE:?…}`. That rename is the whole consumer change for now.
squadra sets the variable on `compose up` only: `up` is the one call that reads
the compose file, and every later call (`ps`, `logs`, `down`, `exec`) is scoped
by project name alone, from `/`, so an agent that edits the file can't affect
them. `runner-wrap.sh` now requires `FLEET_WORKSPACE`, the absolute path of the
Attempt's workspace, but nothing runs it inside the container yet, so there is
nothing to forward to the agent service; how the per-Attempt facts reach the
in-container runner is settled when it's wired.

Operational and secret knobs stay **env-only** with the defaults in
[Constants](#constants): `FLEET_MAX_RUNNERS`, the intervals
(`FLEET_TICK_INTERVAL_SECONDS`, `FLEET_HEARTBEAT_INTERVAL_SECONDS`,
`FLEET_STALENESS_THRESHOLD_SECONDS`), `FLEET_MAX_ATTEMPTS`,
`FLEET_MODEL`/`FLEET_EFFORT`, `FLEET_HOME`/`FLEET_ROOT`/`FLEET_PYTHON`, and the
credentials (the ADO PAT in `AZURE_DEVOPS_EXT_PAT`, gh's `GH_TOKEN`).
These are not in `squadra.toml`.

Safety is **validate-against-board, not mandatory typing**, with one deliberate
exception: `[board].claim_scope` must be declared, because a forgotten scope line
would otherwise make every queued item on the board claimable. `validate_config()`
resolves the configured state names, tag prefix, and base branch against the
*live* board — at startup of every tick and on `squadra init --check` — and fails
loud on any mismatch (e.g. "configured active state 'Doing' not found among this
project's states"). A typo can't silently strand or mis-claim increments.

### Scaffolding (`squadra init`)

`squadra init [--provider ado]` makes adoption one command plus a few edits. It
emits:

- a complete, **annotated** `squadra.toml` — every key written with its default
  and `provider` taken from `--provider`, except `claim_scope`, written empty
  (`claim_scope = ""`) so the first load fails naming both options until you
  choose one; and
- the genericized, **consumer-owned** runner-skill and cleanup-skill templates.

The skill templates are provider/repo-agnostic (a neutral lifecycle: claim-verify
→ worktree → seams → tdd → qa → park) with clearly-marked fill-in sections (e.g.
`## Gates`, shared-seam conventions) that work out of the box. squadra copies
them out, then drives them only by skill name through `claude` — copying the
template is not owning it, so the "machinery + tests + scaffolding" runtime
boundary holds. `squadra init --check` runs `validate_config()` against the live
board without writing anything.

> The unified `squadra init` CLI surface lands with the PR2 core; the scaffolding
> engine itself ships on this branch.

## Status file + heartbeat convention

Each in-flight increment has one status file — the *micro view* of its runner:

```
$FLEET_HOME/.claude/fleet/<issue-id>/status.json
```

The fleet root defaults under the target repo's `.claude/fleet`; on a
bind-mounted checkout it survives container restart. Exclude it from the target
repo's git (`**/.claude/fleet/`).

### Schema

| Field | Type | Meaning |
|---|---|---|
| `issue_id` | int | The increment's board work-item id |
| `runner_id` | str | Unique id of the runner attempt (e.g. `runner-41-a1-…`) |
| `branch` | str | Increment branch (`feat/increment-<id>-<kebab>`) |
| `workspace` | str | Absolute host path of the Attempt's workspace, as `runner-wrap.sh` received it in `FLEET_WORKSPACE`. Written by `squadra increment init` when the runner starts, not at the claim. Nothing runs `runner-wrap.sh` in the contained flow yet, so a contained claim has no `status.json`, and the per-Increment location refusal has nothing to check. The fleet never deletes this path: the exits remove `workspace_dir/<branch>`, and the field is only checked against `workspace_dir`. Branch, workspace and Attempt move to the host's claim record in SQ10. A `status.json` from before SQ7g (with `worktree`) is refused, not mapped |
| `pr_url` | str \| null | The increment's PR once opened |
| `phase` | enum | `claiming` → `seams` → `tdd` → `qa` → `parked` → `done` |
| `parked_state` | enum \| null | `needs-decision`, `qa-ready`, `awaiting-pr-approval`, `failed`, `withdrawn` (set by the fleet only, when it relinquishes a claim; an agent's `outcome.json` cannot declare it) — non-null iff `phase` is `parked` |
| `worker_roster` | list[str] | Worker sub-agents the runner fanned out |
| `started_at` | str | ISO 8601 UTC, set at init |
| `last_heartbeat` | str | ISO 8601 UTC, stamped every heartbeat interval while the runner process is alive |
| `attempt` | int | 1-based attempt counter (transient failures retry up to 3) |
| `last_error` | str \| null | Last recorded failure diagnostic |

### Concurrency contract

Two writers touch the file: the runner wrapper's deterministic heartbeat loop
(liveness = *process alive*, independent of what the agent is doing) and the
agent updating `phase`/`parked_state`/`worker_roster` at transitions. Every
read-modify-write therefore happens under a sidecar `flock`
(`<issue-id>/.status.lock`) and lands atomically via tmp-file + rename. Readers
never see partial JSON; interleaved writers never lose fields.

### CLI

Shell callers (the runner wrapper, skills) use the status CLI:

```bash
squadra increment init \
  --issue-id 41 --runner-id runner-41-a1 \
  --branch feat/increment-41-example \
  --workspace "/opt/squadra/app-backend.workspaces/feat+increment-41-example"

squadra increment update --issue-id 41 --phase tdd
squadra increment update --issue-id 41 \
  --phase parked --parked-state awaiting-pr-approval --pr-url <url>
squadra increment update --issue-id 41 --phase tdd --parked-state none
squadra increment heartbeat --issue-id 41
squadra increment show --issue-id 41
```

`--fleet-root` overrides the location (used by tests; defaults to
`$FLEET_HOME/.claude/fleet`). `python -m squadra.status …` is equivalent.

## Constants

All addendum constants live in `squadra/constants.py` and are env-tunable
(read at process start — every fleet process is fresh per fire):

| Constant | Default | Env override |
|---|---|---|
| Fleet home (target repo) | current working directory | `FLEET_HOME` |
| Fleet root | `$FLEET_HOME/.claude/fleet` | `FLEET_ROOT` |
| Interpreter for the fleet | the supervisor's `sys.executable` (shell default `python3`) | `FLEET_PYTHON` |
| Max parallel runners (the *claim budget* — 0 stops new claims only, it is not a safety lever) | 2 | `FLEET_MAX_RUNNERS` |
| Dry-run tick (plan + report, suppress every side effect) | off | `FLEET_DRY_RUN` |
| Heartbeat interval | 60s | `FLEET_HEARTBEAT_INTERVAL_SECONDS` |
| Staleness threshold | 600s | `FLEET_STALENESS_THRESHOLD_SECONDS` |
| Max attempts | 3 | `FLEET_MAX_ATTEMPTS` |
| Model | `claude-opus-4-8` | `FLEET_MODEL` |
| Reasoning effort | `high` | `FLEET_EFFORT` |
| Extra host variables every docker call inherits, comma-separated (non-secret only: a compose file's `AGENT_UID`, a credential helper's `DBUS_SESSION_BUS_ADDRESS`; a credential-looking name, a name holding `URL` or `PROXY` or ending in `URI` (its userinfo can carry a password), or a `COMPOSE_*`, `DOCKER_*` or allowlisted name refuses claims, and docker then gets no passthrough at all; lives in `sandbox.py`. On the fleet host, set it with `install-units --docker-env-passthrough` and give each name its value with `--docker-env NAME=VALUE`: the unit is the tick's only environment, so both are rendered into it, each value as `FLEET_DOCKER_VALUE_<NAME>` so it reaches docker's calls and never the tick's own git, az or gh, and a name with no value refuses the install) | none | `FLEET_DOCKER_ENV_PASSTHROUGH` |

Upgrading from before SQ13a: docker calls no longer inherit the host's
environment. If your compose file interpolates host variables (gswa-backend's
`AGENT_UID`, `AGENT_GID`, `CLAUDE_VERSION`), list them in
`FLEET_DOCKER_ENV_PASSTHROUGH`. On the fleet host, set
`FLEET_DOCKER_ENV_PASSTHROUGH` in `fleet-host.env` together with a line giving
each name its value (`AGENT_UID=1000`), then re-run `fleet-host-activate.sh`. It
passes the list to `install-units --docker-env-passthrough` and each value as
`--docker-env NAME=VALUE`, and the unit carries both: a systemd unit's
environment holds nothing else, so a name without a value would never reach
docker. Each value is carried as `FLEET_DOCKER_VALUE_<NAME>`, which only docker's
calls read (under `NAME`), so a name like `XDG_CONFIG_HOME` never redirects the
tick's own git, az or gh. Elsewhere a `${AGENT_UID:-1000}` without its variable falls back to its
default without an error.

The compute tier (`FLEET_MODEL` / `FLEET_EFFORT`) is pinned in `constants.py` and
applied as explicit `claude --model … --effort …` flags to **every** model-backed
fleet call — the increment runner, the cleanup pass, and the auth probe (the probe
pins `--model` only, since it does no reasoning). This is deliberate: a headless
`claude -p` otherwise inherits whatever `model` an interactive session's
`settings.json` happens to pin, so the fleet's tier would be an ambient side
effect rather than a choice. Effort accepts the CLI levels
`low|medium|high|xhigh|max` (model-dependent). To run hotter or cheaper, export
`FLEET_MODEL` / `FLEET_EFFORT` — it flows through autostart → ticker → supervisor
→ runner panes by environment inheritance.

`FLEET_PYTHON` must point at an interpreter that has `squadra` installed; the
supervisor injects its own `sys.executable` into each runner pane so the runner
reaches `squadra.*` regardless of what `python3` resolves to on PATH.

<a id="tag-vocabulary"></a>
Tag vocabulary (parked sub-states are **tags**, not states — the ADO Basic
process has only To Do / Doing / Done). The five suffixes —
`claimed`, `failed`, `needs-decision`, `qa-ready`, `awaiting-pr-approval` — are
fixed canonical vocabulary, carried under a **configurable namespace prefix**
(default `fleet:`, set via `[board].tag_prefix` / `FLEET_TAG_PREFIX`), so the
shipping defaults read `fleet:claimed`, `fleet:failed`, `fleet:needs-decision`,
`fleet:qa-ready`, `fleet:awaiting-pr-approval`. Fleet-tag detection is
prefix-based (`startswith(prefix)`), not a hardcoded literal set.

The neutral comment the fleet attaches at each transition is emitted by core as a
structured event and rendered to the board's native markup at the adapter
boundary (ADO → HTML, GitHub → Markdown) — core itself emits no markup.

Tuning path for the cap (addendum §1): raise as cores/headroom grow; back off on
CPU saturation or 429s.

## Increment runners

A runner is one short-lived, headless Claude session driving one increment. The
supervisor launches each into its own per-increment ephemeral Docker compose project
via `SandboxAccess` (ADR-0002 §5): the compose `agent` service's command *is* the
deterministic wrapper (`squadra/_scripts/runner-wrap.sh`, resolved from the
installed package and invoked as `runner-wrap.sh <issue-id> <branch> [attempt]`),
so container lifecycle == agent lifecycle and `docker inspect .State.ExitCode`
*is* the agent exit code.

The wrapper owns everything that must not depend on an LLM:

- seeds `status.json` (`init`), records the `runner.pid` / `pane-id` /
  `heartbeat.pid` sidecars, and appends all output to `<issue-id>/runner.log`;
- runs the **heartbeat loop** — `last_heartbeat` advances every heartbeat
  interval for exactly as long as the wrapper process lives, so liveness means
  *process alive*, independent of how long the agent's current tool call runs;
- invokes the headless session, threading the **configured** skill names into the
  prompt: `claude -p "<runner_skill> issue-id=… branch=… attempt=… tdd-skill=…
  qa-skill=…" --dangerously-skip-permissions --model "$FLEET_MODEL" --effort
  "$FLEET_EFFORT"`. Because the runner/tdd/qa skill names are config (not
  hardcoded), the runner skill no longer hardcodes `/tdd`,`/qa` — it runs whatever
  names it is handed;
- **backstops** an unexpected death: a healthy runner always exits `parked` (or
  `done`); if the session exits in any other phase, the wrapper stamps
  `parked_state=failed` + `last_error` and propagates the non-zero exit.

The `afk-increment-runner` skill (in the consuming repo) is the agent side of the
contract: verify the claim, enter the increment worktree, write the shared seams
before any fan-out, execute the configured tdd then qa skills **unchanged**,
update `phase`/`pr_url`/`worker_roster` at transitions, park with the matching
fleet tag + comment, exit. Parked states are never a hung session — they are queryable board
state plus the status file.

Runner wrapper env knobs: `FLEET_HOME`, `FLEET_ROOT`,
`FLEET_HEARTBEAT_INTERVAL_SECONDS`, `FLEET_MODEL`, `FLEET_EFFORT`,
`FLEET_RUNNER_SKILL`, `FLEET_TDD_SKILL`, `FLEET_QA_SKILL` (the supervisor injects
these into the pane env; when any is unset — e.g. a manual run — the wrapper
resolves the default from `squadra.config` / `squadra.constants`, the single
source of truth, the same fallback pattern as `FLEET_MODEL`/`FLEET_EFFORT`/the
interval), `FLEET_PYTHON`, `FLEET_CLAUDE_CMD` (stubbed in the hermetic tests).

## Supervisor

`squadra/supervisor.py` is the deterministic, token-free tick: no LLM anywhere,
so it cannot hallucinate a board mutation, and it is unit-tested against in-memory
fakes (including a divergent GitHub-shaped fake, which catches any hardcoded
native-state leak and proves the core is provider-blind). It speaks the neutral
`Lifecycle` throughout; the `BoardAccess` adapter maps to native states at the
boundary. Each tick runs three ordered passes under one lock — **finalize → reap →
claim** — so cap accounting is fresh before anything new launches (addendum §5).
The native state names below (`To Do`/`Doing`/`Done`) are the **ADO-Basic
mapping** of the neutral `queued`/`active`/`done` `Lifecycle` buckets; under
another provider the adapter substitutes that board's configured names.

1. **Serialize** — take a non-blocking `flock` on `<fleet-root>/supervisor.lock`;
   a tick that cannot get the lock exits 0 without touching the board.
2. **Count inflight** — Issues in `Doing` carrying `fleet:claimed`. A human's
   manually-moved `Doing` Issue is invisible to the fleet (no tag): never
   counted, never reaped.
3. **Claim** up to `FLEET_MAX_RUNNERS − inflight` *available* Issues, lowest id
   first. *Available* = `To Do`, no `fleet:*` tag, every Predecessor-linked Issue
   `Done`. Claim = `To Do → Doing` + tag `fleet:claimed` + a stamped comment,
   plus a local `claimed-at` marker for the watchdog. The branch is derived
   deterministically: `feat/increment-<id>-<kebab-of-title>` (suffix `-aN` on
   retries).
4. **Launch** — one `runner-wrap.sh <issue-id> <branch> <attempt>` per claimed
   increment, as the `agent`-service command of its own per-increment ephemeral Docker
   compose project via `SandboxAccess` (build + `compose up -d`, non-blocking;
   `docker compose logs` against the increment project is the live view). A failed
   launch rolls the claim back (tag removed, `Doing → To Do`, comment), so no
   increment is stranded.

Only **claim/launch** depends on credentials beyond the board reads: working git
auth to the target remote (claiming an increment does host-side git remote ops —
the fetch the Attempt's workspace is made from, then push) and a working `claude` (the
contained runner is the fleet's single LLM call — finalize and reap are
deterministic).

The git credential follows the **target remote's host**, never `[board].provider`
(an ADO board over a GitHub repository is a valid fleet). `squadra.remote_auth`
is the one boundary every host-side clone, fetch and ls-remote (and, when wired,
push) goes through:

| Target remote | Credential |
|---|---|
| `https://dev.azure.com/…`, `https://<org>.visualstudio.com/…` | the ADO PAT in `AZURE_DEVOPS_EXT_PAT`, via an env-var credential helper (never in argv or `.git/config`) |
| `https://github.com/…` | the gh CLI's own (`gh auth git-credential`: `GH_TOKEN`/`GITHUB_TOKEN`, else the `gh auth login` session), the auth the GitHub board adapter already uses |
| SSH to `github.com`, `ssh.dev.azure.com`, `vs-ssh.visualstudio.com` | the host's ssh key (ssh-agent / `~/.ssh`); credential helpers do not apply to SSH |
| anything else (another host, plain `http`, a local path) | none: fail closed |

**Upgrading from before SQ7:** as of SQ7, squadra refuses SSH remotes to any host
other than `github.com`, `ssh.dev.azure.com` and `vs-ssh.visualstudio.com`
(including ssh-config aliases such as `git@github-work:o/r`), and plain `http`
remotes. Before SQ7 an SSH remote to any host passed on the host's ssh key, and a
plain `http` ADO remote got the PAT in clear. A fleet on one of those remotes
stops claiming on upgrade: every tick with claim work logs
`no git credential for the target remote (host: <host>)`, makes no claims and
runs the reap pass only. Point `origin` (or `FLEET_APP_REPO_URL`) at a supported
remote.

Both HTTPS credentials reset inherited helpers first, so a keychain cannot answer
in their place. A tick with claim work pending runs **four checks** first, in
order, and short-circuits on the first failure. Checks 0 and 1 are the *pure*
claim preconditions: they read only the process's own configuration and
environment, run no process, and live in one list
(`supervisor.pure_claim_refusals`). The tick logs each one that fails on
**every** tick, claim work or not, as `claim precondition refused: …`, since
the host doesn't fix itself. Checks 2 and 3 are *probes*: each runs a process.

0. **Docker passthrough** — `FLEET_DOCKER_ENV_PASSTHROUGH` names no refused
   variable. On a refused list every docker call gets no passthrough at all
   (never the names that passed).
1. **Agent credential** — the agent's secrets (what `compose up` hands the
   agent: Key Vault's key on `fleet-tick`, the supervisor's own
   `ANTHROPIC_API_KEY` on `squadra tick` and `squadra start`) must hold a
   non-empty `ANTHROPIC_API_KEY`. The claude preflight below
   can't stand in for it: it runs on the host, where a stored `claude` login
   passes without the key the agent's container needs. `ANTHROPIC_API_KEY` is
   the only agent credential squadra supports: not `CLAUDE_CODE_OAUTH_TOKEN`
   (docker never inherits it, and `FLEET_DOCKER_ENV_PASSTHROUGH` refuses it)
   and not a mounted `~/.claude`. On failure the reason is `no agent credential
   (ANTHROPIC_API_KEY absent or empty in the agent's secrets; it is the only
   agent credential squadra supports)`.
2. **Remote preflight** — `git ls-remote` against the target remote (the live
   checkout's `origin`, else `FLEET_APP_REPO_URL`) with that remote's credential,
   non-interactively (`GIT_TERMINAL_PROMPT=0`) with a 30s timeout. The claim's
   fetch resolves the same remote and credential through the same
   `TargetRemote`, so the probe cannot pass while the claim's fetch authenticates
   another way. A rejected/expired/wrong-scope credential, a remote with no
   credential, an unreachable remote, a timeout, or no `git` all read as a failure.
3. **claude preflight** — a throwaway
   `claude -p 'reply READY' --dangerously-skip-permissions --model "$FLEET_MODEL"`
   probe with a 120s hard timeout, passing only on exit 0 plus `READY` in stdout
   (dead auth, a transient API outage, and an unavailable model read identically).

On any failed check the tick **degrades to the reap pass only** and exits 0 — every
claim/launch decision is dropped (no increment is claimed, no `To Do → Doing`, no
`fleet:claimed`), while in-flight finalize and reap still proceed — and retries
next tick. The remote failure logs one actionable line naming the credential it
tried: for an ADO remote, the `fleet-ado-pat` Key Vault secret and the rotation
runbook (the consuming repo's `docs/contributing/afk-fleet.md` → *Key Vault
secrets & PAT rotation*); for github.com over HTTPS, `gh auth status` and
`GH_TOKEN`/`gh auth login`; for SSH, the host's ssh key; for any other remote,
that it has no credential. The remote probe runs first, so a dead credential
never pays to spawn `claude`. Idle, saturated, and finalize-only ticks run
neither probe. A `--dry-run` tick assumes all four pass so the plan shows what
would be claimed, then checks the pure preconditions itself (below).

The tick's exit status: **1** means it did not run its non-claim duties (a
config it can't load, a fleet-stamp refusal, an invalid board, or a board or
status-file failure that stopped it); **0** means it did, whether or not claims
were refused. Under `--dry-run` only, **3** means the tick planned but a pure
claim precondition would refuse every claim, whatever the board holds; each
failing one is logged as `[dry-run] claims would be refused: …`. The probes are
not certified by a dry run. Its one reader is goss's install gate, so exit 0
there certifies the host, not the board.

On the fleet host, `squadra fleet-tick` syncs `FLEET_HOME` before the tick,
and that sync's `git fetch origin` is what certifies the remote: the same
remote and credential (`TargetRemote`) the claim's probe and fetch use, run
non-interactively with a 120s timeout. Nothing certifies write access; the
probe is read-only too. The sync's outcomes:

| Outcome | `fleet-tick` |
|---|---|
| synced | ticks |
| `FLEET_HOME` unset, or `FLEET_APP_REPO_URL` unset with no checkout | exits **2**, no tick: a fleet host always syncs |
| `FLEET_APP_REPO_URL` unset, but a checkout exists | nothing is fetched; ticks with claims refused (`FLEET_APP_REPO_URL not set …`, logged every tick); reap, finalize and teardown still run. A dry run exits **3** |
| no checkout and the clone failed, or the fetch succeeded but `reset --hard` failed | exits **1**, no tick |
| the remote unavailable: no credential, or the fetch failed or timed out | ticks with claims refused (`FLEET_HOME's remote is unavailable (…)`, logged every tick); reap, finalize and teardown need no remote and still run. A dry run exits **3** |

If the host-side push is ever wired, this changes: a duty that pushes needs
the remote too.

A fetch that hits its timeout gets SIGTERM, then SIGKILL 10s later, so git can
remove its `.lock` files. A fetch blocked by a stale lock names the lock in the
reason; remove it by hand once no git process is running in `FLEET_HOME`.

Upgrading a fleet host from before N58: a unit rendered with an empty
`FLEET_APP_REPO_URL` now refuses every claim. Re-run `fleet-host-activate.sh`
(or `install-units`), which fills the URL in from `fleet-host.env` or the
checkout's origin, then `systemctl daemon-reload`. `install-units` refuses a
clone URL with userinfo that could be a credential, and doubles each `%` so
systemd reads a percent-encoded URL back unchanged.

**Finalize** retires increments that are truly done: Issue `Done` *and* a completed
PR for the increment branch. For each, it runs the consuming repo's
`/cleanup-merged-branches` skill headlessly for that branch, drops every `fleet:*`
tag, comments the PR link, and sets the status phase to `done`. A failed cleanup
is retried next tick.

**Reap (watchdog)** recovers from dead runners, with two independent guards
before it acts: *stale* (best liveness evidence older than the staleness
threshold) **and** *dead* (the `runner.pid` sidecar process no longer exists). A
stale-but-alive runner is always left alone. A **failed park**
(`parked_state=failed` with no parked tag) is positive failure evidence and skips
the staleness wait — reaped immediately once the pid is confirmed dead.
Deliberately parked runners are never reaped. Reaping tears the sandbox down,
imports the Attempt's handed-over commits into its quarantine ref, writes its
exit record and removes the workspace (nothing is archived), then records the
reap, drops `fleet:claimed`, and moves `Doing → To Do`; the next claim runs
attempt+1, and once the attempt budget is exhausted the Attempt is escalated to
`fleet:failed` instead.

**The exit** — every exit short of finalize (reaped, escalated, relinquished)
runs the same steps in order: tear the sandbox down, import the commits, write
the exit record, remove the workspace, and only then write the ending to the
board, naming Attempt n and what was kept ("commits kept in quarantine ref …"
or "no commits kept: <cause>"). The decided ending is first written to
`fleet_root/<item>/pending-exit.json`; if a step fails, that file stays, the
item stays claimed (and counts against the runner cap), the tick reports it
`pending-exit`, and the next tick resumes from the step that failed. A pending
exit whose item has left every board listing (deleted, or moved off the
project) still counts against the runner cap and is reported every tick; tear
its containers down and delete the file by hand. Each
finished exit leaves `fleet_root/<item>/exit-<n>.json` for a human to triage:
the ending, the edge, the attempt budget, what the import kept (a quarantined
tip's sha survives the next claim's delete of its ref) and what the host read of
`outcome.json`. The tick never reads it, and nothing deletes it. `grep -l "no
bundle handed over" <fleet_root>/*/exit-*.json` finds the exits that kept no
commits because the agent handed none over.

**Dry run** — `squadra tick --dry-run` (or `FLEET_DRY_RUN=1`, or
`python -m squadra.supervisor --dry-run`) runs the same three passes' read+plan logic
and reports the would-be actions, with every side effect suppressed at the
`TickSeams` boundary (`dry_run_seams`): board writes become logged
`[dry-run] WOULD …` no-ops, no runner pane launches, neither preflight probe runs
(no `git ls-remote` for the remote, no `claude` spawn for auth), no workspace is
made or removed, no local status/marker file is written. Safety is the wrapped boundary,
not a flag inside the passes, so a future pass cannot forget to honor it. Only the
tick lock and the supervisor log are still written — coordination artifacts,
not fleet state.

### Scoping

Nothing on a board is claimable until `squadra.toml` says what is.
`[board].claim_scope` is required and has no default:

- `"parents"` — only `queued` work items whose parent is in
  `[board].parent_scope_ids` are eligible (the list must be non-empty);
- `"whole-board"` — every `queued` work item is eligible (`parent_scope_ids`
  must be empty).

Loading fails with a `ConfigError` (and `squadra tick` / `squadra init --check`
exit 1) when `claim_scope` is missing or empty, when `"parents"` has no ids, or
when `"whole-board"` has ids. There is no env override: the legacy
`FLEET_EPIC_IDS` / `FLEET_PARENT_SCOPE_IDS` are no longer read, and the systemd
unit carries no scope.

**One fleet per repository.** A fleet is the named claimant one
`squadra.toml` configures: one board, delivering into one repository
(`FLEET_HOME`), under one tag prefix and one `fleet_root`. A second board is a
second fleet: its own `FLEET_HOME`, `squadra.toml` and `[fleet].name`. There is
no `[[boards]]`. Every local artifact of a tick (`fleet_root/<id>/`, the sandbox
project, the branch) is keyed by the bare item id, so two boards in one fleet
would share them; and on GitHub the board's issues and the pushed branches must
be one repository anyway, so every board needing a fleet lives in a repository
of its own. For `provider = "github"`, `validate_config()` (each tick, and
`squadra init --check`) fails closed unless `[board.github].repository` is
`FLEET_HOME`'s `origin` (falling back to `FLEET_APP_REPO_URL` before the first
clone). ADO has no such check: an ADO board can name any repository, and the
operator keeps it consistent.

**The fleet name.** `[fleet].name` is required and has no env or flag layer:
the name is the fleet's identity, so a different name is a different fleet.
Every name that is global on a fleet host derives from it, so two fleets on one
host never collide:

| Host-global name | Derived as |
|---|---|
| systemd units | `squadra-<name>.service` / `squadra-<name>.timer` |
| sandbox compose project | `squadra-<name>-increment-<id>` |
| tmux ticker (`squadra start`) | `squadra-<name>-ticker` |
| board tag prefix | `<name>:` unless `[board].tag_prefix` is set |

`squadra install-units --fleet-name NAME` installs the units under the name,
refuses a `--fleet-name` that the checkout's `squadra.toml` contradicts, and
refuses to overwrite a unit file that runs a different `FLEET_HOME` (another
fleet's). It also refuses, writing nothing, a fleet whose repository another
fleet's service on the host already serves, the unnamed `squadra.service` from
before names included: issue numbers are per repository, so two fleets on one
repository would claim the same issues. Each fleet's repository is its
`FLEET_HOME`'s `origin`, else its clone URL (the unit's `FLEET_APP_REPO_URL`,
or `--app-repo-url` for the fleet being installed), compared by repository, not
by URL: GitHub `owner/name` and Azure DevOps `org/project/repo`, ignoring
transport, credentials, `.git` and case. A repository that can't be resolved
(no checkout, no clone URL, or a remote of another shape) refuses while another
fleet is installed; pass `--app-repo-url` or clone first. Two hosts on one
repository are out of reach of this check. The service carries the name it was
installed for (`FLEET_INSTALLED_NAME`), and `squadra fleet-tick` refuses
(exit 2), after syncing the checkout, when its `squadra.toml` names another
fleet: on a fresh host the flag is given before the toml is cloned. The check
never sets the name. The fleet name and the tag prefix stay two settings. A fleet that
keeps the prefix its claims already carry looks like this:

```toml
[fleet]
name = "gswa-backend"

[board]
tag_prefix = "gs:"        # not "gswa-backend:"
```

The tick stamps the name into `fleet_root/fleet-name` and refuses to tick, with
increment dirs (`fleet_root/<id>/`) present, when the stamp names another fleet
(a rename, or two units sharing one `fleet_root`) or when there is no stamp and
`tag_prefix` is defaulted. The second case is an upgrade from before names
existed: those claims carry the old default `fleet:`, which the new default
`<name>:` would read as a human's. Set `tag_prefix = "fleet:"` to keep them, or
finish and move aside the increment dirs. With no increment dirs any name may
stamp the root. A dry run checks the stamp but never writes it.

The board adapter answers the scope question (`BoardAccess.in_claim_scope`),
scoped from `[board]` when `build_board` constructs it, so the supervisor never
reads how a provider expresses scope. Every adapter today answers from the
item's parent link, through the same predicate as `squadra board scope` and
`queue`'s scope refusal.

A `queued` item outside the scope is reported `out-of-scope` (terminal for the
fleet, never claimed), distinct from `blocked` (in scope, predecessors not all
done). Scope gates the `queued` bucket only: an in-flight item later reparented
out of scope still finalizes or is reaped. The tick's `states={…}` log line
shows each item's state, so a dry run shows exactly what the scope admits.

### Withdrawn increments

`withdrawn` is the terminal `Lifecycle` bucket for an increment that will never be
delivered ([ADR-0004](docs/adr/adr-0004-withdrawn-lifecycle-bucket.md)). A
withdrawn item is never claimed and never counts as done, so an in-scope `queued`
item behind a withdrawn predecessor can never become claimable: the tick reports
it `predecessor-withdrawn`, distinct from `blocked` (a predecessor still in
flight). Only re-planning on the board clears it. Withdrawal is reachable from
`queued` only: a `done` increment is never withdrawn, and `squadra board
withdraw` refuses an `active` one.

Someone else can still withdraw an increment the fleet holds in flight: a human
closes the GitHub issue as not planned, or a withdrawal races a claim. The next
tick reports it `withdrawn-in-flight` and **relinquishes** the claim: it tears
the sandbox down, imports the Attempt's handed-over commits into its quarantine
ref, writes its exit record, removes the workspace, parks `status.json` as
`withdrawn`, removes the fleet's tags, posts one comment and drops `claimed`
last. It writes no lifecycle state, and keeps the branch, any PR and the status
file (whose attempt count holds the attempt budget if the item is reopened). From then on the
item is unclaimed and the tick leaves it out. An in-flight item a human moves to
`done` by hand (on GitHub, closed as completed) instead stays `awaiting-pr` with
its sandbox stopped, and finalizes when its PR merges, unless its Attempt ended
Escalated, which hands the item and its quarantine refs to a human.

### Host-side git hardening (sandbox-escape control)

The increment agent runs in a sandbox with the increment worktree bind-mounted as
`/work`, and it commits there — so a prompt-injected or misbehaving agent can
plant a git hook (`pre-push`, `post-checkout`, …) or set `core.hooksPath` to an
agent-controlled directory inside the worktree. Host-side git ops later run
against that same worktree in the **supervisor** context, which holds the git
credential (the ADO PAT, or gh's token) and the VM managed identity. A hook firing there would be a sandbox escape into
the credential-holding host.

squadra closes this by routing **every** host-side git invocation through
`squadra.git_host`, which:

- pins `-c core.hooksPath=/dev/null` on the argv (a command-line `-c` outranks any
  config the agent set, so neither a planted hook file nor an agent-set
  `core.hooksPath` can execute); and
- on a checkout op, adds `-c safe.directory=<that exact path>` to clear git's
  dubious-ownership refusal when the op runs as a different OS user than the
  `FLEET_HOME`/worktree owner — **scoped to the path, never `safe.directory=*`**
  (a wildcard would trust every repo on the host and, paired with a planted hook,
  reopen the escape).

Both are transient command-line overrides — never written to `.git/config`, so the
agent cannot strip them. The worktree create/archive/prune, branch delete, the
`base..HEAD` commit count, and the app-repo bootstrap all inherit this automatically
by going through the builder. The host-side **push** of an increment's commits — the
credential-holding op the agent does not perform — is not yet wired in code (the
deferred write-tail in the supervisor's `_handoff`); when it is, it must be built as
`remote_git_argv(credential, "push", "origin", branch, work_dir=worktree)`
(`squadra.remote_auth`, which wraps `host_git_argv`), with the credential from
`TargetRemote.credential()`. `tests/test_git_host.py` already proves the builder
neutralizes a planted `pre-push` hook (with a bare-push control), and
`tests/test_remote_auth.py` that `remote_git_argv` keeps the hooks guard first, so a
push that bypasses the builder is a reviewable regression rather than a silent escape.

**Manual operator pushes** against a fleet worktree must carry the same guard —
run e.g. `git -c core.hooksPath=/dev/null -c safe.directory="$PWD" push …` (or
export `GIT_CONFIG_PARAMETERS`) rather than a bare `git push`, so an operator's
hands-on op cannot trip a planted hook either.

## Activation (manual, opt-in)

Nothing starts the fleet automatically, and nothing loads until
`[board].claim_scope` is declared (see [Scoping](#scoping)). Two levers compose:

- **A dry run first** (the safest first step): `squadra tick --dry-run` (or
  `FLEET_DRY_RUN=1`) runs the full finalize/reap/claim read+plan logic and logs
  every action a real tick WOULD take, but cannot mutate — board writes, runner
  launches, the preflight probes (the remote `git ls-remote` and the `claude` auth
  spawn), and local fleet-state writes are all suppressed at the seams. Ticks log to
  `$FLEET_ROOT/supervisor.log`, so review the plan with `squadra log`.
- **One tick by hand**: `squadra tick` — logs to `$FLEET_ROOT/supervisor.log`.
  Note that `FLEET_MAX_RUNNERS=0` is **not** a read-only tick: it only zeroes
  the *claim budget*; finalize and reap still mutate the board (drop fleet tags,
  comment PR links, run the headless cleanup, move `Doing → To Do`). For a tick
  that cannot mutate, use `--dry-run`.
- **The fleet-host (production): systemd.** The dedicated fleet-host VM schedules
  ticks with systemd, not tmux (ADR-0002 §11): a `squadra-<name>.timer` fires a
  oneshot `squadra-<name>.service` running `squadra fleet-tick`, which fetches the PAT +
  `ANTHROPIC_API_KEY` from Key Vault via the VM managed identity, syncs the app
  repo, and runs one tick. Render + install the units with `squadra install-units
  --key-vault <kv> --fleet-name <name> --fleet-home <checkout> [--app-repo-url <remote>]`;
  this does **not** enable the timer. Without `--app-repo-url` the units take the
  fleet home's `origin`, unless it carries userinfo that could be a credential
  (any password, or a user on an HTTP(S) remote); with neither, it refuses
  (exit 2), since `fleet-tick` would refuse every tick. Provisioning, the on-host acceptance (`goss`), and activation
  (`systemctl enable --now squadra-<name>.timer`) live in
  [`docs/fleet-host/`](docs/fleet-host/SMOKE.md).
- **Local / dev on demand: tmux.** `squadra {start|stop|status|log}` drives a
  detached `squadra-<name>-ticker` tmux session (from `[fleet].name`) whose loop fires one tick every
  `FLEET_TICK_INTERVAL_SECONDS` (default 180): `start` is idempotent, `stop` kills
  it (in-flight increments keep running in their sandboxes), `status`
  reports + tails, `log` tails (`-f` to follow). This is for hands-on local runs;
  the fleet-host uses systemd, above. (The boot-time `fleet-autostart.sh` / cron
  autostart paths have been retired in favor of systemd.)

Each fire is a fresh supervisor process under the same lock (the timer is only the
schedule, so crash-only semantics are preserved). In-flight increment state is
reconstructed from the board plus the bind-mounted `.claude/fleet/` status files,
so a re-started ticker resumes cleanly.

Watch the fleet: `squadra status` (is-it-running + recent log), `squadra log
-f` (follow the supervisor log live), the board (`fleet:*` tags) is the macro
view, per-increment `status.json` is the micro view, `docker compose logs` against an
increment's compose project is the live agent view.

## Development

```bash
uv sync                        # env + deps
uv run ruff check .            # lint
uv run ruff format --check .   # format
uv run pyright                 # strict type check
uv run pytest                  # unit + hermetic shell tests
```

The shell glue (`runner-wrap.sh`, `fleet-tick.sh`, `fleetctl.sh`) ships as package
data under `src/squadra/_scripts/`. Anything that needs to invoke it — the
supervisor's `SandboxAccess` launch, the `squadra` dispatcher, the tick entry
point — resolves it via `squadra._resources.resolve_script(...)` (`importlib.resources` +
`chmod +x`), never a path relative to `FLEET_HOME`. The fleet-host systemd unit
templates ship the same way under `src/squadra/_units/` (resolved via
`resolve_unit(...)`, rendered by `squadra.units`).
