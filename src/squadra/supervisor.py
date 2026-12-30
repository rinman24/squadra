"""Fleet supervisor tick — the facts→engine→execute orchestration (ADR-0002).

A deterministic, stateless, token-free scheduled script (no LLM in the tick
itself). Each tick reconstructs its entire view from observed reality and drives
one pure, subsuming FSM (:class:`squadra.engines.LifecycleEngine`, ADR-0002
decision 3) per increment:

1. **gather facts** — for every fleet-relevant increment (the fleet-claimed ACTIVE /
   DONE items and the QUEUED claim candidates) the orchestrator assembles a
   :class:`~squadra.domain.LifecycleFacts` host-side from board truth, the increment
   ``status.json`` breadcrumb, ``SandboxAccess.inspect`` (container liveness/exit,
   subsuming the old ``pid_alive``), the heartbeat age, the bind-mounted
   ``outcome.json`` manifest, the Attempt's commits (imported from its bundle into
   its quarantine ref, then counted in ``FLEET_HOME`` from the recorded base
   commit), the egress-proxy deny log, and the completed-PR query.
2. **decide** — ``LifecycleEngine.decide(facts)`` projects each increment onto one
   :class:`~squadra.domain.State` plus the ordered :data:`~squadra.domain.
   LifecycleAction` intents to run. This single engine subsumes the legacy
   finalize / reap / claim passes.
3. **execute** — the orchestrator maps each intent onto the ``BoardAccess`` /
   ``SandboxAccess`` / ``CleanupAccess`` / ``WorkspaceAccess`` seams. The claim
   **budget** is the one cross-increment constraint that stays orchestrator-side: the
   engine emits a per-increment :class:`~squadra.domain.SignalClaimable`; the
   orchestrator claims up to ``cap`` (``FLEET_MAX_RUNNERS=0`` suppresses claims
   only — finalize/reap still mutate; for a tick that cannot mutate, dry-run).

The supervisor is **provider-blind**: it speaks the neutral ``Lifecycle`` state
and emits structured ``CommentEvent`` values; the ``BoardAccess`` adapter maps to
native states and renders markup. State names, tag prefix, base branch, and skill
names are configuration.

Only the **claim/launch** path now needs a working ``claude`` (the contained
runner is the fleet's single LLM call — finalize cleanup is deterministic, ADR-
0002 decision 4) *and* working git auth to the target remote (claiming an increment
does host-side git remote ops — the fetch the workspace is made from, then push —
with the credential :mod:`squadra.remote_auth` resolves from the remote's host,
not from the board provider). A tick with claim work pending preflights both
before it claims: the remote via a ``git ls-remote`` with that same credential,
then claude via a throwaway prompt. On a failed probe (a rejected/expired
credential, a remote with no credential, dead claude auth, or a transient outage
all read identically) the tick degrades to the non-claim decisions — the finalize
+ reap pass, which never claim and so never touch that auth — and retries next
tick. The remote probe runs first and short-circuits, so a dead credential does
not pay to spawn claude.

Overlapping ticks serialize via a non-blocking ``flock`` on
``<fleet-root>/supervisor.lock`` — the losing tick exits cleanly without touching
the board.

A tick can be a **dry run** (``--dry-run`` / ``FLEET_DRY_RUN=1``): the full
fact-gather + decide logic runs and reports what a real tick WOULD do, but every
side effect — board writes, sandbox launch/teardown/exec, deterministic cleanup,
workspace create and removal, increment-context injection, the remote + claude
auth probes, and local status/marker writes — is suppressed at the ``TickSeams`` boundary
(``dry_run_seams``), so the tick physically cannot mutate. ``FLEET_MAX_RUNNERS=0``
is *not* a safe smoke: it only zeroes the claim budget. Use a dry run.

Run one tick: ``python -m squadra.supervisor`` (normally via ``squadra tick``).
"""

import argparse
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
import fcntl
from functools import partial
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from typing import Final

from squadra.board import (
    BoardAccess,
    BoardValidationError,
    StateWriteRefusedError,
    TagWriteError,
    build_board,
)
from squadra.cleanup import CleanupAccess, DeterministicCleanup
from squadra.config import ConfigError, SquadraConfig, load_config
from squadra.constants import FLEET_DRY_RUN, FLEET_MODEL
from squadra.domain import (
    AttemptBudgetExhausted,
    AwaitAgent,
    Claimed,
    CommentEvent,
    Ending,
    Escalated,
    EscalateEgressDenied,
    EscalateExhausted,
    ExitStep,
    FailureEdge,
    FinalizeCleanup,
    Finalized,
    HandoffAgentDone,
    IncrementContext,
    IncrementRequest,
    LaunchSandbox,
    Lifecycle,
    LifecycleAction,
    LifecycleDecision,
    LifecycleFacts,
    NoAction,
    OriginRecord,
    ParkNeedsDecision,
    PendingExit,
    PendingExitError,
    Reaped,
    RelinquishClaim,
    Relinquished,
    ResumeExit,
    RetryIncrement,
    RolledBack,
    SandboxAbsent,
    SandboxExited,
    SandboxRunning,
    SandboxSpec,
    SandboxStatus,
    SignalClaimable,
    StopContainer,
    Tags,
    WorkItem,
    WorkItemLinks,
    commits_clause,
    commits_kept_as_json,
    evidence_of,
    pending_exit_as_json,
    pending_exit_from_json,
)
from squadra.dry_run import DryRunCleanup, DryRunWorkspace
from squadra.engines import (
    LifecycleEngine,
    fleet_stamp_refusal,
    increment_branch,
    requeue_refusal,
    verify_quarantined_tip,
    workspace_record_refusal,
)
from squadra.git_host import FleetHome, host_git_argv
from squadra.manifest import (
    ManifestRead,
    manifest_read_as_json,
    read_manifest,
    write_increment_context,
)
from squadra.remote_auth import CredentialKind, RemoteAuthProbe, RemoteCredential
from squadra.repo import TargetRemote
from squadra.sandbox import (
    ComposeSandbox,
    DockerEnvConfigError,
    DryRunSandbox,
    SandboxAccess,
    docker_passthrough,
)
from squadra.secrets import agent_credential_present, agent_environ_from_host, secret_names_from_env
from squadra.status import (
    FleetStatus,
    FleetStatusError,
    ParkedState,
    StatusUpdate,
    load_or_none,
    update,
)
from squadra.workspace import (
    BaseCommit,
    BundleWorkspaceAccess,
    CommitsKept,
    QuarantinedTip,
    WorkspaceAccess,
    quarantine_ref,
)

CLAIMED_AT_FILENAME: Final[str] = "claimed-at"
# ``fleet_root/<item>/base-commit``: the base commit, one full SHA line. The
# commit ``origin/<base_branch>`` resolved to in ``FLEET_HOME`` at the claim's
# fetch. The Attempt's workspace is made at it, and the Attempt's commits are
# ``base_commit..tip``. One per Attempt; each claim records its own. Not the base
# ref, which is a name that moves.
BASE_COMMIT_FILENAME: Final[str] = "base-commit"
# ``fleet_root/<item>/pending-exit.json``: the pending exit (:class:`PendingExit`),
# present exactly while an exit decided on an earlier tick is unfinished.
PENDING_EXIT_FILENAME: Final[str] = "pending-exit.json"
# The tick reads a pending exit back, so its read is bounded; a well-formed one
# is a few hundred bytes. The host writes it; nothing the agent wrote is in it.
PENDING_EXIT_SIZE_CAP_BYTES: Final[int] = 64 * 1024
# ``fleet_root/fleet-name``: the ``[fleet] name`` this root belongs to (N34).
FLEET_STAMP_FILENAME: Final[str] = "fleet-name"
COMPOSE_FILENAME: Final[str] = "compose.yaml"
AGENT_SERVICE: Final[str] = "agent"
AUTH_PROBE_TIMEOUT_SECONDS: Final[float] = 120.0


# --- auth probe (now guards the claim/launch path only, ADR-0002 decision 4) --


def _auth_probe_command(model: str) -> tuple[str, ...]:
    """Build the throwaway probe argv, pinned to the fleet model.

    The probe exercises the same ``--model`` the runner uses, so a
    misconfigured/unavailable FLEET_MODEL fails the preflight here rather than
    silently failing every claimed runner. No ``--effort`` — the probe does no
    reasoning, so the runner's effort tier is irrelevant to it.
    """
    return ("claude", "-p", "reply READY", "--dangerously-skip-permissions", "--model", model)


def _run_auth_probe(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run the throwaway claude probe with a hard timeout."""
    return subprocess.run(
        list(args),
        capture_output=True,
        text=True,
        check=False,
        timeout=AUTH_PROBE_TIMEOUT_SECONDS,
    )


def _claude_auth_ok(
    run: Callable[[Sequence[str]], subprocess.CompletedProcess[str]] = _run_auth_probe,
    model: str = FLEET_MODEL,
) -> bool:
    """Actively probe claude auth with a throwaway prompt.

    Any failure mode (dead auth, transient API outage, missing binary, timeout,
    unavailable model) reads as unavailable — the tick degrades to the non-claim
    decisions either way and retries next tick.
    """
    try:
        completed: subprocess.CompletedProcess[str] = run(list(_auth_probe_command(model)))
    except (subprocess.TimeoutExpired, OSError):
        return False
    return completed.returncode == 0 and "READY" in completed.stdout


# --- remote auth probe (guards the claim/launch path's host-side git remote ops) ---


def _resolve_fleet_home() -> Path:
    """Resolve ``FLEET_HOME`` for the default probe (the repo squadra operates on)."""
    raw: str | None = os.environ.get("FLEET_HOME")
    return Path(raw) if raw is not None and raw.strip() else Path.cwd()


def _remote_auth_probe(fleet_home: Path | None = None) -> RemoteAuthProbe:
    """Actively probe git auth to the target remote on the path the fleet's claims use.

    :meth:`squadra.repo.TargetRemote.probe`: resolves the target remote from
    ``FLEET_HOME``'s ``origin`` (else ``FLEET_APP_REPO_URL``) and runs ``git
    ls-remote`` with the credential the claim's fetch uses, so it cannot
    pass while the claim's fetch authenticates another way. A missing remote, a
    host with no credential, a rejected/expired/wrong-scope credential, a timeout,
    or no ``git`` all read as unavailable; the tick degrades to the non-claim
    decisions and retries.
    """
    home: Path = fleet_home if fleet_home is not None else _resolve_fleet_home()
    return TargetRemote(home).probe()


_SKIPPED_CLAIM: Final[str] = (
    "skipped the claim/launch decisions; running the non-claim decisions only, retrying next tick."
)

# The agent's own credential (SQ13a, Juval, N58). The claude probe runs on the
# host with the host's login; the agent gets only ``agent_environ``'s
# projection, so only that projection can say it has a key.
_NO_AGENT_CREDENTIAL: Final[str] = (
    "no agent credential (ANTHROPIC_API_KEY absent or empty in the agent's secrets; "
    "it is the only agent credential squadra supports)"
)

_CLAIMS_REFUSED: Final[str] = "claim preconditions refused — " + _SKIPPED_CLAIM

# A dry run's exit status when it planned but the host's pure claim
# preconditions would refuse every claim (N58, Juval's option C). Not 1 (the
# tick didn't run its non-claim duties) and not 2 (argparse's usage errors).
DRY_RUN_CLAIMS_REFUSED_EXIT: Final[int] = 3


def _docker_env_refused(reason: str) -> str:
    return (
        f"FLEET_DOCKER_ENV_PASSTHROUGH refused ({reason}); docker calls get no passthrough at all"
    )


def pure_claim_refusals(
    agent_env: Mapping[str, str],
    docker_env_refusal: str | None,
    remote_refusal: str | None = None,
    trust_domain_refusal: str | None = None,
) -> tuple[str, ...]:
    """Return every pure claim precondition this host fails, in check order; ``()`` if none.

    The one list of them (N58, Juval's option C). A *pure* claim precondition
    reads only the process's own configuration and environment and has no side
    effect; a *probe* (the remote ``git ls-remote``, the spawned ``claude -p``)
    has one and is not on this list. The real tick refuses claims on the first
    reason; a dry run checks them all whatever the board holds and exits
    :data:`DRY_RUN_CLAIMS_REFUSED_EXIT` if any fails, so goss's install gate
    certifies the host, not the board. A new pure precondition goes here only.

    - ``FLEET_DOCKER_ENV_PASSTHROUGH`` refused: only ``up`` reads the compose
      file the list feeds, so the non-claim decisions still run, with no
      passthrough at all.
    - No agent credential in the agent's secrets.
    - ``FLEET_HOME``'s remote unavailable: ``fleet-tick``'s sync already ran the
      network op, so reporting its result costs nothing, the reason pure checks
      report every tick (N58, Juval). Only a claim needs the remote.
    - The repository and the board in different trust domains
      (:meth:`SquadraConfig.trust_domain_refusal`): a fleet upgraded in that
      state still reaps, finalizes and tears down what it has in flight.
    """
    reasons: list[str] = []
    if docker_env_refusal is not None:
        reasons.append(_docker_env_refused(docker_env_refusal))
    if not agent_credential_present(agent_env):
        reasons.append(_NO_AGENT_CREDENTIAL)
    if remote_refusal is not None:
        reasons.append(remote_refusal)
    if trust_domain_refusal is not None:
        reasons.append(trust_domain_refusal)
    return tuple(reasons)


def _unwired_claim_preconditions() -> tuple[str, ...]:
    """Refuse claims: the fail-closed default for a ``TickSeams`` built without the check."""
    return (_NO_AGENT_CREDENTIAL,)


def _remote_auth_rejected_message(probe: RemoteAuthProbe) -> str:
    """Build the actionable one-line error for a failed remote preflight.

    Names the credential actually tried and how to fix that one; the Key Vault
    rotation text is for an Azure DevOps PAT only.
    """
    credential: RemoteCredential | None = probe.credential
    if credential is None:
        host: str = probe.host if probe.host is not None else "unresolved"
        return (
            f"no git credential for the target remote (host: {host}) — {_SKIPPED_CLAIM} "
            "squadra authenticates host-side git to Azure DevOps and github.com only, "
            "over HTTPS or SSH: point FLEET_HOME's origin (or FLEET_APP_REPO_URL) at one."
        )
    rejected: str = "rejected on the git auth path (git ls-remote against the target remote failed)"
    match credential.kind:
        case CredentialKind.ADO_PAT:
            secret: str = secret_names_from_env().ado_pat
            return (
                f"ado PAT {rejected} — {_SKIPPED_CLAIM} Rotate the {secret!r} Key Vault "
                "secret (it is expired or lacks Code (Read & Write)): see the README "
                "'Supervisor' section and the consuming repo's runbook "
                "docs/contributing/afk-fleet.md -> 'Key Vault secrets & PAT rotation'."
            )
        case CredentialKind.GITHUB_GH:
            return (
                f"{credential.host} token from the gh CLI {rejected} — {_SKIPPED_CLAIM} "
                "Run `gh auth status` on this host, then set GH_TOKEN or re-run "
                "`gh auth login` with a token that can read and write the repository's "
                "contents."
            )
        case CredentialKind.SSH:
            return (
                f"ssh key for {credential.host} {rejected} — {_SKIPPED_CLAIM} Check this "
                f"host's ssh key for {credential.host} (`ssh -T git@{credential.host}`; "
                "is it loaded in ssh-agent?)."
            )


# --- fact-gathering read seams (host-side I/O; pass through in dry-run) --------


def _read_commits_present(fleet_home: FleetHome, base: BaseCommit, kept: CommitsKept) -> bool:
    """Whether the Attempt's import kept commits that verify against its base commit.

    The substance half of the completion triple (ADR-0002 §3): ``base_commit..tip``
    of the Attempt's quarantine ref, counted in ``FLEET_HOME``, never in the
    workspace (ledger N41 found the workspace's answer is the agent's). Reads two
    facts about the :class:`~squadra.workspace.QuarantinedTip` there, whether it
    descends from the recorded base commit and how many commits it adds, and
    returns :func:`~squadra.engines.verify_quarantined_tip`'s verdict. No commits
    kept, or a git failure, reads as "no commits", never a crash.
    """
    if not isinstance(kept, QuarantinedTip):
        return False
    ancestry: subprocess.CompletedProcess[str] = _run_git_quietly(
        host_git_argv("merge-base", "--is-ancestor", base.sha, kept.sha, work_dir=fleet_home)
    )
    if ancestry.returncode not in (0, 1):
        return False
    counted: subprocess.CompletedProcess[str] = _run_git_quietly(
        host_git_argv("rev-list", "--count", f"{base.sha}..{kept.sha}", work_dir=fleet_home)
    )
    count: str = counted.stdout.strip()
    if counted.returncode != 0 or not count.isdigit():
        return False
    return verify_quarantined_tip(
        descends_from_base=ancestry.returncode == 0, commits_since_base=int(count)
    )


def _run_git_quietly(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run a host-side git read, capturing output; never raises on a non-zero exit."""
    return subprocess.run(list(args), capture_output=True, text=True, check=False)


def _read_egress_denied_host(sandbox: SandboxAccess, spec: SandboxSpec) -> str | None:
    """Extract the host named in an egress-proxy CONNECT denial, or ``None``.

    Reads the proxy sidecar's captured logs via the sandbox seam and applies the
    deny-line regex resolved in the egress-proxy spike. A denial is a security
    signal the engine escalates immediately (ADR-0002 decisions 5–6).
    """
    return egress_denied_host_from_logs(sandbox.logs(spec))


_EGRESS_DENY_PATTERN: Final[str] = r'Proxying refused on filtered (?:domain|url) "([^"]+)"'


def egress_denied_host_from_logs(logs: str) -> str | None:
    """Return the first denied host named in proxy logs, or ``None``."""
    import re  # noqa: PLC0415 - local: the only egress-parse site

    match: re.Match[str] | None = re.search(_EGRESS_DENY_PATTERN, logs)
    return match.group(1) if match is not None else None


# --- the exit's host records: the pending exit and the exit record (SQ7g2b) ----


def exit_record_filename(attempt: int) -> str:
    """Return the exit record's filename for Attempt ``attempt`` (see :class:`ExitRecord`)."""
    return f"exit-{attempt}.json"


@dataclass(frozen=True, slots=True)
class ExitRecord:
    """The exit record: what an Attempt's exit leaves behind, ``fleet_root/<item>/exit-<n>.json``.

    Written once per exit, atomically, after teardown and the import and before
    the workspace is removed, so it never claims that removal or the board write
    happened. It holds Attempt n, the ending as decided, the failure edge (none
    for Relinquished; Escalated's cause is derived from it, never stored), the
    attempt budget, ``commits_kept`` as structured data (a quarantined tip's
    attempt, ref and sha, or no commits kept and its cause), and the manifest
    read: what the host read of the Attempt's ``outcome.json`` after teardown,
    never a copy of the file.

    For a human triaging an Attempt that ended short of delivery. Kept like
    ``status.json``: nothing deletes it, and a later Attempt with the same n
    overwrites it, as its import replaces ``<item>/<n>``. Once the next claim
    deletes that ref, the sha here is the host's only trace of what it held.
    A host record, never a board record. The tick never reads it: while an exit
    runs, the pending exit is its only source of truth, and once it ends, the
    board's ending is.
    """

    attempt: int
    ending: Ending
    edge: FailureEdge | None
    attempt_budget: int
    commits_kept: CommitsKept
    manifest_read: ManifestRead


def exit_record_as_json(record: ExitRecord) -> dict[str, object]:
    """Return an exit record as the JSON data its file holds."""
    return {
        "attempt": record.attempt,
        "ending": record.ending.value,
        "edge": record.edge.value if record.edge is not None else None,
        "attempt_budget": record.attempt_budget,
        "commits_kept": commits_kept_as_json(record.commits_kept),
        "manifest_read": manifest_read_as_json(record.manifest_read),
    }


def _write_json_atomically(path: Path, data: dict[str, object]) -> None:
    """Write ``data`` to ``path`` through a temporary file and a rename.

    A reader sees the old file or the new one, never a torn write.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _write_pending_exit(item_id: int, fleet_root: Path, pending: PendingExit) -> None:
    """Write the pending exit of ``item_id``, replacing any earlier one atomically."""
    _write_json_atomically(
        fleet_root / str(item_id) / PENDING_EXIT_FILENAME, pending_exit_as_json(pending)
    )


def _read_pending_exit(item_id: int, fleet_root: Path) -> PendingExit | None:
    """Return the pending exit of ``item_id``, or ``None`` when there is none.

    Raises :class:`PendingExitError` for one the tick can't read (not a regular
    file, over its size cap, not JSON, or not a pending exit): the gather sets
    that Increment aside and the rest of the tick goes on.
    """
    path: Path = fleet_root / str(item_id) / PENDING_EXIT_FILENAME
    try:
        fd: int = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PendingExitError(f"{path} could not be opened: {exc}") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise PendingExitError(f"{path} is not a regular file")
        raw: bytes = os.read(fd, PENDING_EXIT_SIZE_CAP_BYTES + 1)
    except OSError as exc:
        raise PendingExitError(f"{path} could not be read: {exc}") from exc
    finally:
        os.close(fd)
    if len(raw) > PENDING_EXIT_SIZE_CAP_BYTES:
        raise PendingExitError(f"{path} is over its size cap")
    try:
        data: object = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise PendingExitError(f"{path} is not JSON: {exc}") from exc
    return pending_exit_from_json(data)


def _has_pending_exit_file(item_id: int, config: SquadraConfig) -> bool:
    """Whether anything sits at the pending exit's path (read, and judged, in the gather)."""
    return os.path.lexists(config.fleet_root / str(item_id) / PENDING_EXIT_FILENAME)


def _delete_pending_exit(item_id: int, fleet_root: Path) -> None:
    """Delete the pending exit of ``item_id``: its exit has written its ending."""
    (fleet_root / str(item_id) / PENDING_EXIT_FILENAME).unlink(missing_ok=True)


def _write_exit_record(item_id: int, fleet_root: Path, record: ExitRecord) -> None:
    """Write an Attempt's exit record (see :class:`ExitRecord`); never read back by the tick."""
    _write_json_atomically(
        fleet_root / str(item_id) / exit_record_filename(record.attempt),
        exit_record_as_json(record),
    )


def _write_fleet_stamp(fleet_root: Path, fleet_name: str) -> None:
    """Stamp ``fleet_root`` with the fleet's name, so a later rename is seen."""
    (fleet_root / FLEET_STAMP_FILENAME).write_text(fleet_name + "\n", encoding="utf-8")


def _read_fleet_stamp(fleet_root: Path) -> str | None:
    """Return the name ``fleet_root`` is stamped with, or ``None`` when unstamped."""
    path: Path = fleet_root / FLEET_STAMP_FILENAME
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8").strip() or None


def _has_increment_dirs(fleet_root: Path) -> bool:
    """Whether ``fleet_root`` holds any per-increment ``<id>/`` directory."""
    return any(child.is_dir() and child.name.isdigit() for child in fleet_root.iterdir())


def _write_base_commit(item_id: int, fleet_root: Path, sha: str) -> None:
    """Record the Attempt's base commit, before its workspace is made."""
    directory: Path = fleet_root / str(item_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / BASE_COMMIT_FILENAME).write_text(sha + "\n", encoding="utf-8")


def _remove_base_commit(item_id: int, fleet_root: Path) -> None:
    """Remove the recorded base commit, when a claim is undone before its launch held."""
    (fleet_root / str(item_id) / BASE_COMMIT_FILENAME).unlink(missing_ok=True)


def _read_base_commit(item_id: int, fleet_root: Path) -> BaseCommit | None:
    """Return the recorded base commit, or ``None`` when absent or malformed."""
    path: Path = fleet_root / str(item_id) / BASE_COMMIT_FILENAME
    if not path.is_file():
        return None
    try:
        return BaseCommit(path.read_text(encoding="utf-8").strip())
    except ValueError:
        return None


def _write_claimed_at(item_id: int, fleet_root: Path, timestamp: str) -> None:
    """Record the claim time so a never-started claim can be aged out and reaped."""
    directory: Path = fleet_root / str(item_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / CLAIMED_AT_FILENAME).write_text(timestamp + "\n", encoding="utf-8")


@dataclass(frozen=True, slots=True)
class TickSeams:
    """The tick's seams, injectable for tests.

    The **mutating** seams are what ``dry_run_seams`` must wrap so a dry-run tick
    physically cannot write: board writes via ``board``; sandbox launch/teardown/
    exec via ``sandbox``; deterministic cleanup and workspace removal via
    ``cleanup`` (and the claim's delete of a quarantine ref an earlier claim
    left under its number, ``cleanup.delete_quarantine_ref``); the claim's
    fetch and workspace create, and the import of an
    exited Attempt's bundle into its quarantine ref (``workspace.import_commits``,
    a write that runs during fact-gathering and again in the exit), via
    ``workspace``; the remote
    probe via ``remote_auth`` and the claude auth probe via ``auth_ok`` (each
    spawns a process and so is itself a side effect a dry run must not
    perform); increment-context injection via ``write_context``; the local
    fleet-state writes via ``update_status`` / ``write_base_commit`` /
    ``remove_base_commit`` / ``write_claimed_at`` / ``write_fleet_stamp``, and
    the exit's host records via ``write_pending_exit`` / ``delete_pending_exit``
    / ``write_exit_record``.
    Keeping this exhaustive is what makes ``dry_run_seams`` a write-blocking
    boundary rather than a flag — never add a side effect without routing it
    through a seam.

    ``claim_preconditions`` returns every pure claim precondition the host fails
    (:func:`pure_claim_refusals`), read once per tick; any reason refuses the
    claims. It defaults to a refusal, so a ``TickSeams`` built without it skips
    claims rather than widening them.

    The **read** seams (``inspect`` / ``read_logs`` / ``read_manifest``,
    ``read_pending_exit`` and ``workspace.read_base``) gather facts and pass through unchanged under
    dry-run; they perform no mutation, so they are real even in a dry run (the
    plan is meaningless without them, exactly as ``pid_alive`` was).
    ``commits_present`` is a read too, but of the quarantine ref the import
    writes: under dry-run the import is absorbed and no ref exists, so it is
    replaced by the dry-run approximation (the bundle lists the branch and its
    tip is not the base commit).
    """

    board: BoardAccess
    sandbox: SandboxAccess
    cleanup: CleanupAccess
    workspace: WorkspaceAccess
    claim_preconditions: Callable[[], tuple[str, ...]] = field(default=_unwired_claim_preconditions)
    remote_auth: Callable[[], RemoteAuthProbe] = field(default=_remote_auth_probe)
    auth_ok: Callable[[], bool] = field(default=_claude_auth_ok)
    write_context: Callable[..., object] = field(default=write_increment_context)
    read_manifest: Callable[[Path], ManifestRead] = field(default=read_manifest)
    commits_present: Callable[[FleetHome, BaseCommit, CommitsKept], bool] = field(
        default=_read_commits_present
    )
    update_status: Callable[[int, StatusUpdate, Path], object] = field(default=update)
    write_base_commit: Callable[[int, Path, str], None] = field(default=_write_base_commit)
    remove_base_commit: Callable[[int, Path], None] = field(default=_remove_base_commit)
    write_claimed_at: Callable[[int, Path, str], None] = field(default=_write_claimed_at)
    write_fleet_stamp: Callable[[Path, str], None] = field(default=_write_fleet_stamp)
    read_pending_exit: Callable[[int, Path], PendingExit | None] = field(default=_read_pending_exit)
    write_pending_exit: Callable[[int, Path, PendingExit], None] = field(
        default=_write_pending_exit
    )
    delete_pending_exit: Callable[[int, Path], None] = field(default=_delete_pending_exit)
    write_exit_record: Callable[[int, Path, ExitRecord], None] = field(default=_write_exit_record)


@contextmanager
def supervisor_lock(fleet_root: Path) -> Generator[bool, None, None]:
    """Try to take the tick lock; yield whether this tick may proceed."""
    fleet_root.mkdir(parents=True, exist_ok=True)
    with (fleet_root / "supervisor.lock").open("w", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


# --- an increment's gathered facts + its derived decision --------------------------


@dataclass(frozen=True, slots=True)
class IncrementView:
    """One increment's gathered view this tick.

    Carries the board item, the bucket it was read from, its ``status.json``
    breadcrumb, the gathered :class:`~squadra.domain.LifecycleFacts`, and the
    engine's decision.
    """

    item: WorkItem
    lifecycle: Lifecycle
    status: FleetStatus | None
    facts: LifecycleFacts
    decision: LifecycleDecision
    pending_exit: PendingExit | None = None
    # What the gather's import kept this tick, or ``None`` when the gather didn't
    # import (no exited container, or an exit already pending). Observed now,
    # never decided: only an exit begun this tick reads it, and only a
    # ``QuarantinedTip`` is carried into the pending exit. A resumed exit never
    # reads it; what is kept is already in its pending exit (Eric, N57).
    gather_import: CommitsKept | None = None

    def branch(self, config: SquadraConfig) -> str:
        """Return the increment's current branch (status fast-path, else derived)."""
        return _branch_for(self.item, self.status, config)


@dataclass(frozen=True, slots=True)
class RefusedIncrement:
    """An Increment the tick leaves alone: no facts, no decision, no action.

    A problem with one item stops at that item; only fleet-wide problems stop
    the tick (Juval, ledger N45). A refused item is logged every tick until a
    human fixes it, and a claimed ACTIVE one still counts against the claim
    budget, since its sandbox may still be running.
    """

    item: WorkItem
    lifecycle: Lifecycle
    reason: str


@dataclass(frozen=True, slots=True)
class TickGather:
    """The tick's gathered Increments: those it decides for, and those it leaves alone."""

    views: list[IncrementView]
    refused: list[RefusedIncrement]


def run_tick(seams: TickSeams, config: SquadraConfig) -> int:
    """Run one serialized supervisor tick (gather facts → decide → execute)."""
    with supervisor_lock(config.fleet_root) as acquired:
        if not acquired:
            _log("tick skipped — another tick holds the lock")
            return 0
        stamp: str | None = _read_fleet_stamp(config.fleet_root)
        refusal: str | None = fleet_stamp_refusal(
            stamp,
            config.fleet_name,
            has_increments=_has_increment_dirs(config.fleet_root),
            tag_prefix_explicit=config.tag_prefix_explicit,
        )
        if refusal is not None:
            _log(f"tick refused — {refusal}")
            return 1
        if stamp != config.fleet_name:
            seams.write_fleet_stamp(config.fleet_root, config.fleet_name)
        engine = LifecycleEngine()
        gathered: TickGather = _gather(seams, config, engine)
        views: list[IncrementView] = gathered.views
        for refused in gathered.refused:
            _log(f"#{refused.item.item_id} left alone this tick — {refused.reason}")
        orphans: tuple[int, ...] = _orphaned_pending_exits(gathered, config)
        for orphan in orphans:
            _log(
                f"#{orphan} has a pending exit but is in no board listing; its containers may "
                "still be up; counted against the runner cap. Tear it down and delete the "
                "file by hand"
            )
        held: tuple[int, ...] = _held_inflight(gathered.refused, config) + orphans
        # Read and logged every tick, claim work or not: a failed pure
        # precondition is the host's, persistent, and should be visible before
        # the next queued item.
        refusals: tuple[str, ...] = seams.claim_preconditions()
        for reason in refusals:
            _log(f"claim precondition refused: {reason}")
        if _claim_work_pending(views, config, held):
            skipped: str | None = _claim_preflight_refusal(seams, refusals)
            if skipped is not None:
                _log(skipped)
                _execute_non_claim(seams, config, views, held)
                return 0
        _execute(seams, config, views, held)
    return 0


def _claim_preflight_refusal(seams: TickSeams, refusals: tuple[str, ...]) -> str | None:
    """Return why the claim/launch decisions are skipped this tick, or ``None``.

    The pure preconditions (``refusals``) and both probes guard the
    claim/launch path only (finalize + reap never claim and never touch this
    auth). The pure ones come first; then the remote probe, which
    short-circuits, so a dead credential never pays to spawn the claude probe.
    """
    if refusals:
        return _CLAIMS_REFUSED
    remote: RemoteAuthProbe = seams.remote_auth()
    if not remote.ok:
        return _remote_auth_rejected_message(remote)
    if not seams.auth_ok():
        return (
            "claude auth-unavailable — skipped the claim/launch decisions; "
            "running the non-claim decisions only, retrying next tick"
        )
    return None


def _held_inflight(refused: Sequence[RefusedIncrement], config: SquadraConfig) -> tuple[int, ...]:
    """Return the refused Increments still counting against the claim budget.

    The same rule as a gathered view's (:func:`_may_be_up`), so a refusal never
    changes the count: an unreadable pending exit is refused before it is
    parsed, and its containers may still be up.
    """
    return tuple(r.item.item_id for r in refused if _may_be_up(r.item, r.lifecycle, config))


def _orphaned_pending_exits(gathered: TickGather, config: SquadraConfig) -> tuple[int, ...]:
    """Ids with a pending-exit file whose item is in no board listing this tick.

    A pending exit's containers may be up until its teardown has worked, so it
    counts against the runner cap whether or not its item is still listed
    (deleted, moved off the project, its state mapped away). Nothing else is
    done for it: the import and the removal need the branch, and the ending a
    board item; SQ10's claim record lets its exit finish host-side (Juval, N57,
    round three). Counting more only narrows claiming.
    """
    if not config.fleet_root.is_dir():
        return ()
    seen: set[int] = {v.item.item_id for v in gathered.views} | {
        r.item.item_id for r in gathered.refused
    }
    return tuple(
        sorted(
            int(child.name)
            for child in config.fleet_root.iterdir()
            if child.name.isdigit()
            and int(child.name) not in seen
            and os.path.lexists(child / PENDING_EXIT_FILENAME)
        )
    )


def _still_the_fleets(item: WorkItem, config: SquadraConfig) -> bool:
    """Whether the exits may still act on ``item``: claimed, or with an exit pending.

    A relinquish and a reap drop ``claimed`` before their pending exit is
    deleted, so a pending-exit file keeps an item the fleet's until its exit
    ends. The gather's WITHDRAWN filter and the workspace guard both key on
    this one rule (Juval, ledger N57).
    """
    return config.tags.claimed in item.tags or _has_pending_exit_file(item.item_id, config)


def _may_be_up(item: WorkItem, lifecycle: Lifecycle, config: SquadraConfig) -> bool:
    """Whether an Increment's containers may still be up, so it counts against the cap.

    Fleet-claimed and ACTIVE, or with a pending-exit file (readable or not):
    an exit's containers may be up until its teardown has worked.
    """
    if _has_pending_exit_file(item.item_id, config):
        return True
    return lifecycle is Lifecycle.ACTIVE and config.tags.claimed in item.tags


def _refusal_for(item: WorkItem, status: FleetStatus | None, config: SquadraConfig) -> str | None:
    """Why the tick leaves one of the fleet's Increments' records alone, or ``None``.

    Checks the path the exits would remove (from the recorded branch) as well
    as the recorded ``workspace`` field: the guard covers what is deleted. It
    runs for every item the exits may act on (:func:`_still_the_fleets`),
    claimed or with an exit pending (N45; Juval, N57).
    """
    if status is None or not _still_the_fleets(item, config):
        return None
    if "\x00" in status.branch or "\x00" in status.workspace:
        # Refused before any path is resolved: resolving a NUL raises, which
        # would end the tick for every Increment, not set this one aside (N45).
        return (
            f"#{item.item_id}'s recorded branch or workspace holds a NUL byte; nothing is "
            "removed for it. Clean the Increment up by hand"
        )
    workspace_dir: Path = config.workspace_dir.resolve()
    return workspace_record_refusal(
        item.item_id,
        status.branch,
        _workspace_for(status.branch, config).resolve(),
        Path(status.workspace).resolve(),
        workspace_dir,
    )


def _execute_non_claim(
    seams: TickSeams,
    config: SquadraConfig,
    views: Sequence[IncrementView],
    held: Sequence[int],
) -> None:
    """Run the finalize + reap decisions only — the degraded auth-probe path.

    Every claim/launch decision is dropped so no increment is claimed, but in-flight
    finalize and reap still proceed (they never claim and never touch that auth).
    """
    _execute(seams, config, [v for v in views if not _is_claim(v)], held)


def _gather(seams: TickSeams, config: SquadraConfig, engine: LifecycleEngine) -> TickGather:
    """Build the per-increment fact set + decision for every fleet-relevant increment.

    The fleet-relevant set is the union of the ACTIVE and DONE buckets (in-flight
    and finalize-eligible), the QUEUED bucket (claim candidates) and the
    WITHDRAWN items still the fleet's (:func:`_still_the_fleets`: claimed, so
    someone else withdrew them in flight and the engine relinquishes them,
    ADR-0004 decision 1; or with a pending exit to finish). Any other
    withdrawn item is not the fleet's and is left out. Each item is projected to
    facts host-side, then the engine decides. Items are sorted by id for
    deterministic ordering (the legacy passes' ordering).

    An item whose ``status.json`` or pending exit is refused (a pre-SQ7g file,
    or malformed), or whose claimed record names a workspace the exits must not
    touch, is set aside as a :class:`RefusedIncrement` instead: no facts are read for it and
    nothing is done to it, and the rest of the tick goes on.
    """
    items: dict[int, tuple[WorkItem, Lifecycle]] = {}
    for bucket in (Lifecycle.DONE, Lifecycle.ACTIVE, Lifecycle.QUEUED):
        for item in seams.board.items_in_state(bucket):
            items[item.item_id] = (item, bucket)
    for item in seams.board.items_in_state(Lifecycle.WITHDRAWN):
        if _still_the_fleets(item, config):
            items[item.item_id] = (item, Lifecycle.WITHDRAWN)
    views: list[IncrementView] = []
    refused: list[RefusedIncrement] = []
    for item_id in sorted(items):
        item, bucket = items[item_id]
        try:
            status: FleetStatus | None = load_or_none(item_id, config.fleet_root)
        except FleetStatusError as exc:
            refused.append(RefusedIncrement(item, bucket, f"status file refused: {exc}"))
            continue
        reason: str | None = _refusal_for(item, status, config)
        if reason is not None:
            refused.append(RefusedIncrement(item, bucket, reason))
            continue
        try:
            pending: PendingExit | None = seams.read_pending_exit(item_id, config.fleet_root)
        except PendingExitError as exc:
            refused.append(RefusedIncrement(item, bucket, f"pending exit refused: {exc}"))
            continue
        facts, gather_import = _build_facts(seams, config, item, bucket, status, pending)
        views.append(
            IncrementView(
                item=item,
                lifecycle=bucket,
                status=status,
                facts=facts,
                decision=engine.decide(facts),
                pending_exit=pending,
                gather_import=gather_import,
            )
        )
    return TickGather(views=views, refused=refused)


def _build_facts(  # noqa: PLR0913 - the gathered inputs, one per source
    seams: TickSeams,
    config: SquadraConfig,
    item: WorkItem,
    lifecycle: Lifecycle,
    status: FleetStatus | None,
    pending: PendingExit | None = None,
) -> tuple[LifecycleFacts, CommitsKept | None]:
    """Project one increment's observed reality onto the engine's ``LifecycleFacts``.

    Returns the facts and the gather's import (``None`` when it didn't import),
    which an exit begun this tick carries if it kept a tip. With a pending exit
    nothing is imported or read from the workspace: the engine only resumes that
    exit, which imports only if it carries no kept tip (Juval, N50, N57).
    """
    tags: Tags = config.tags
    is_claimed: bool = tags.claimed in item.tags
    branch: str = _branch_for(item, status, config)
    spec: SandboxSpec = _spec_for(item.item_id, branch, config)
    workspace: Path = _workspace_for(branch, config)
    gates: _QueuedGates = _queued_gates(seams, item, lifecycle)

    # Container liveness/exit — meaningful for a fleet-claimed increment in
    # flight, or in the done bucket (a hand-closed item whose sandbox may still
    # run). The egress log, manifest and commits matter in flight only; reading
    # them for any other bucket, or the container for queued, is pointless I/O.
    inflight: bool = lifecycle is Lifecycle.ACTIVE and is_claimed
    sandbox_status: SandboxStatus = (
        seams.sandbox.inspect(spec)
        if is_claimed and lifecycle in (Lifecycle.ACTIVE, Lifecycle.DONE)
        else SandboxAbsent()
    )
    present, running, exit_code = _container_facts(sandbox_status)
    egress_denied: str | None = (
        _read_egress_denied_host(seams.sandbox, spec) if inflight and present else None
    )
    exited: bool = inflight and present and not running and pending is None
    manifest: ManifestRead = seams.read_manifest(workspace) if exited else _absent_manifest()
    # The one source of the attempt number until SQ14 (N50): passed down, never re-read.
    attempt: int = status.attempt if status is not None else 1
    gather_import: CommitsKept | None = None
    commits: bool = False
    if exited:
        commits, gather_import = _import_and_verify(seams, config, item.item_id, attempt, branch)

    facts: LifecycleFacts = LifecycleFacts(
        lifecycle=lifecycle,
        is_fleet_claimed=is_claimed,
        predecessors_done=gates.predecessors_done,
        predecessor_withdrawn=gates.predecessor_withdrawn,
        in_claim_scope=gates.in_claim_scope,
        parked_tagged=any(tag in tags.parked for tag in item.tags),
        failed_tagged=tags.failed in item.tags,
        needs_decision_tagged=tags.needs_decision in item.tags,
        phase=status.phase if status is not None else None,
        parked_state=status.parked_state if status is not None else None,
        container_present=present,
        container_running=running,
        container_exit_code=exit_code,
        heartbeat_stale=_heartbeat_stale(item.item_id, status, config),
        manifest_present=manifest.present,
        manifest_valid=manifest.valid,
        manifest_needs_decision=manifest.needs_decision,
        commits_present=commits,
        completed_pr_url=(
            seams.board.completed_pr_url(branch)
            if lifecycle is Lifecycle.DONE and is_claimed
            else None
        ),
        build_failed=False,
        egress_denied_host=egress_denied,
        pending_exit=pending is not None,
        attempt=attempt,
        max_attempts=config.max_attempts,
    )
    return facts, gather_import


def _import_and_verify(
    seams: TickSeams,
    config: SquadraConfig,
    item_id: int,
    attempt: int,
    branch: str,
) -> tuple[bool, CommitsKept]:
    """Import an exited Attempt's bundle into its quarantine ref; return the verdict and it.

    The import only adds to the quarantine ref; the claim deleted whatever an
    earlier claim left under this number (Juval, ledger N52). The import logs
    what it kept itself: only the access knows whether a ref was written, so
    the tick states nothing about it (and so needs no dry-run case). With no
    recorded base commit nothing verifies (fail closed): the commits are never
    counted against anything else.
    """
    workspace: Path = _workspace_for(branch, config)
    kept: CommitsKept = seams.workspace.import_commits(item_id, attempt, branch, workspace)
    base: BaseCommit | None = _read_base_commit(item_id, config.fleet_root)
    if base is None:
        return False, kept
    return seams.commits_present(FleetHome(config.fleet_home), base, kept), kept


def _absent_manifest() -> ManifestRead:
    """Return a neutral "no manifest" read for an increment whose container isn't exited."""
    return ManifestRead(present=False, valid=False, needs_decision=False, manifest=None)


def _container_facts(status: SandboxStatus) -> tuple[bool, bool, int | None]:
    """Project a ``SandboxStatus`` onto ``(present, running, exit_code)`` facts."""
    if isinstance(status, SandboxRunning):
        return True, True, None
    if isinstance(status, SandboxExited):
        return True, False, status.exit_code
    return False, False, None


@dataclass(frozen=True, slots=True)
class _QueuedGates:
    """The board facts that gate a queued candidate's claim."""

    in_claim_scope: bool
    predecessors_done: bool
    predecessor_withdrawn: bool


_UNGATED: _QueuedGates = _QueuedGates(
    in_claim_scope=True, predecessors_done=True, predecessor_withdrawn=False
)


def _queued_gates(seams: TickSeams, item: WorkItem, lifecycle: Lifecycle) -> _QueuedGates:
    """Read the claim gates for a queued candidate.

    Only the queued bucket gates on these; for any other bucket they are moot
    (the engine ignores them) and nothing is read, so an in-flight item reparented
    out of scope still finalizes or reaps. Scope is the adapter's answer: the
    supervisor never reads how a provider expresses it (WSQ1, SQ5f). An
    out-of-scope item's predecessors are moot too (the engine reports it out of
    scope first), so they are not read. Each predecessor's state is read once: a
    withdrawn predecessor is never done, and is reported apart from one still in
    flight.
    """
    if lifecycle is not Lifecycle.QUEUED:
        return _UNGATED
    if not seams.board.in_claim_scope(item.item_id):
        return replace(_UNGATED, in_claim_scope=False)
    links: WorkItemLinks = seams.board.item_links(item.item_id)
    states: list[Lifecycle] = [seams.board.item_state(pred) for pred in links.predecessor_ids]
    return _QueuedGates(
        in_claim_scope=True,
        predecessors_done=all(state is Lifecycle.DONE for state in states),
        predecessor_withdrawn=Lifecycle.WITHDRAWN in states,
    )


def _heartbeat_stale(item_id: int, status: FleetStatus | None, config: SquadraConfig) -> bool:
    """Whether the best liveness evidence is older than the staleness threshold.

    Mirrors the legacy reap age check: the status heartbeat, else the claimed-at
    marker (a claim whose runner never started). No evidence at all reads as not
    stale here — a just-claimed increment with no breadcrumb is provisioning, not
    timed out (the engine routes that to PROVISIONING).
    """
    age: float | None = _liveness_age_seconds(item_id, status, config)
    return age is not None and age > config.staleness_threshold_seconds


def _liveness_age_seconds(
    item_id: int, status: FleetStatus | None, config: SquadraConfig
) -> float | None:
    """Age of the best liveness evidence; ``None`` when there is none at all."""
    raw: str | None = None
    if status is not None:
        raw = status.last_heartbeat
    else:
        marker: Path = config.fleet_root / str(item_id) / CLAIMED_AT_FILENAME
        if marker.is_file():
            raw = marker.read_text(encoding="utf-8").strip()
    if raw is None:
        return None
    try:
        stamped: datetime = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return (datetime.now(UTC) - stamped).total_seconds()


def _branch_for(item: WorkItem, status: FleetStatus | None, config: SquadraConfig) -> str:
    """Resolve the increment's current branch (status fast-path, else derived from id+title)."""
    if status is not None:
        return status.branch
    return increment_branch(item.item_id, item.title, 1, config.branch_template)


def _spec_for(item_id: int, branch: str, config: SquadraConfig) -> SandboxSpec:
    """Build the per-increment ephemeral sandbox spec for ``item_id`` on ``branch``."""
    workspace: Path = _workspace_for(branch, config)
    return SandboxSpec(
        item_id=item_id,
        project=f"squadra-{config.fleet_name}-increment-{item_id}",
        compose_file=workspace / ".squadra" / COMPOSE_FILENAME,
        workspace=workspace,
        agent_service=AGENT_SERVICE,
    )


def _workspace_for(branch: str, config: SquadraConfig) -> Path:
    """Return the Attempt's workspace, bind-mounted as the agent's ``/work``, for ``branch``.

    Under ``workspace_dir``, outside ``FLEET_HOME``; the branch names the Attempt
    (``-a<n>``), with ``/`` turned into ``+``.
    """
    return config.workspace_dir / branch.replace("/", "+")


# --- execution: map each engine intent onto the Access seams ------------------


def _execute(
    seams: TickSeams,
    config: SquadraConfig,
    views: Sequence[IncrementView],
    held: Sequence[int],
) -> None:
    """Run every increment's decided actions, enforcing the cross-increment claim budget.

    Non-claim actions run first (finalize, retry, escalate, handoff, teardown);
    the claim budget is then applied over the engine's ``SignalClaimable`` set so
    the orchestrator claims at most ``cap - inflight`` increments this tick.
    ``held`` are refused Increments still in flight: they count against the cap.
    """
    inflight: tuple[int, ...] = (
        *(v.item.item_id for v in views if _is_inflight(v, config)),
        *held,
    )
    claimable: list[IncrementView] = []
    for view in views:
        for action in view.decision.actions:
            if isinstance(action, SignalClaimable):
                claimable.append(view)
            else:
                _run_action(seams, config, view, action)
    _claim_up_to_budget(seams, config, claimable, inflight)
    _log(
        f"tick: inflight={list(inflight)} "
        f"claimable={[v.item.item_id for v in claimable]} "
        f"states={ {v.item.item_id: v.decision.state.value for v in views} }"
    )


def _run_action(
    seams: TickSeams, config: SquadraConfig, view: IncrementView, action: LifecycleAction
) -> None:
    """Dispatch one non-claim engine intent onto the Access seams."""
    match action:
        case NoAction() | AwaitAgent():
            return
        case FinalizeCleanup(pr_url=pr_url):
            _finalize(seams, config, view, pr_url)
        case HandoffAgentDone():
            _handoff(seams, config, view)
        case ParkNeedsDecision():
            _park_needs_decision(seams, config, view)
        case StopContainer():
            _teardown(seams, view.item.item_id, _spec(view, config).project)
        case RetryIncrement(edge=edge, attempt=attempt):
            _begin_exit(
                seams, config, view, PendingExit(Ending.REAPED, attempt, edge, config.max_attempts)
            )
        case EscalateExhausted(edge=edge, attempt=attempt, attempt_budget=budget):
            _begin_exit(seams, config, view, PendingExit(Ending.ESCALATED, attempt, edge, budget))
        case EscalateEgressDenied(denied_host=host):
            # The denied host is the agent's choice: logged, never put on the board.
            _log(f"escalate: #{view.item.item_id} egress-denied to {host} — security signal")
            _begin_exit(
                seams,
                config,
                view,
                PendingExit(
                    Ending.ESCALATED,
                    view.facts.attempt,
                    FailureEdge.EGRESS_DENIED,
                    config.max_attempts,
                ),
            )
        case ResumeExit():
            if view.pending_exit is not None:
                _run_exit(seams, config, view, view.pending_exit)
        case RelinquishClaim():
            _begin_exit(
                seams,
                config,
                view,
                PendingExit(Ending.RELINQUISHED, view.facts.attempt, None, config.max_attempts),
            )
        case SignalClaimable() | LaunchSandbox():
            return  # claim/launch handled in the budget pass


def _finalize(seams: TickSeams, config: SquadraConfig, view: IncrementView, pr_url: str) -> None:
    """Deterministically retire a merged increment: cleanup, drop fleet tags, status→done.

    Cleanup is LLM-free (ADR-0002 decision 4): the supervisor knows the merged
    Attempt, so it deletes every quarantine ref of the Increment (each Attempt's),
    removes the Attempt's workspace, and tears the compose project down via
    ``CleanupAccess``. It never deletes a branch
    in ``FLEET_HOME``: the Attempt's branch only ever lived in its workspace. The board lifecycle proceeds even
    on a partial cleanup result (a leftover artifact is retried next tick, not a
    blocker), exactly as the legacy finalize retried — except a *failed* cleanup
    keeps the fleet tags so the next tick retries it.
    """
    branch: str = view.branch(config)
    spec: SandboxSpec = _spec(view, config)
    result = seams.cleanup.finalize(view.item.item_id, spec.workspace, spec.project)
    if not (result.quarantine_deleted and result.workspace_removed and result.compose_down):
        _log(f"finalize: cleanup partial for #{view.item.item_id} ({branch}); will retry")
        return
    for tag in view.item.tags:
        if config.tags.is_fleet_tag(tag):
            seams.board.remove_tag(view.item.item_id, tag)
    seams.board.add_comment(view.item.item_id, Finalized(pr_url=pr_url, branch=branch))
    if view.status is not None:
        seams.update_status(
            view.item.item_id,
            StatusUpdate(phase="done", parked_state=None, pr_url=pr_url),
            config.fleet_root,
        )


def _handoff(seams: TickSeams, config: SquadraConfig, view: IncrementView) -> None:
    """Park a cleanly-finished agent run awaiting its PR + tear the sandbox down.

    The agent committed and wrote a valid handoff manifest; the supervisor parks
    the increment ``awaiting-pr-approval`` (a deliberate park, never reaped) and tears
    the project down. The push + PR open + QA Task + work-item links the agent
    used to do itself are the remaining host-side write-tail consumed by G2 (the
    PR title/body travel in the manifest); F4 wires the park + teardown that
    bracket them so the increment lifecycle is correct end-to-end.
    """
    seams.board.add_tag(view.item.item_id, config.tags.awaiting_pr_approval)
    if view.status is not None:
        seams.update_status(
            view.item.item_id,
            StatusUpdate(phase="parked", parked_state="awaiting-pr-approval"),
            config.fleet_root,
        )
    _teardown(seams, view.item.item_id, _spec(view, config).project)


def _park_needs_decision(seams: TickSeams, config: SquadraConfig, view: IncrementView) -> None:
    """Park a ``needs-decision`` run for a human: tag it, no PR, tear the sandbox down."""
    seams.board.add_tag(view.item.item_id, config.tags.needs_decision)
    if view.status is not None:
        seams.update_status(
            view.item.item_id,
            StatusUpdate(phase="parked", parked_state="needs-decision"),
            config.fleet_root,
        )
    _teardown(seams, view.item.item_id, _spec(view, config).project)


def _begin_exit(
    seams: TickSeams, config: SquadraConfig, view: IncrementView, pending: PendingExit
) -> None:
    """Start an exit the engine decided this tick: write its pending exit, then run it.

    The four triggers (retry → Reaped, escalate and egress-escalate → Escalated,
    relinquish → Relinquished; a timeout reaches one of the first two) decide
    the ending and nothing else. If the pending exit can't be written the exit
    doesn't start: nothing is torn down, the item stays claimed, and the next
    tick decides again.

    A tip the gather's import kept this tick is carried into the pending exit,
    so the exit never re-imports and records less: what an exit records as kept
    is monotone, like the ref (Juval, N57). Only a tip: a no-commits result is
    retried by the exit's own import, which may still keep the commits.
    """
    if isinstance(view.gather_import, QuarantinedTip):
        pending = replace(pending, commits_kept=view.gather_import)
    try:
        seams.write_pending_exit(view.item.item_id, config.fleet_root, pending)
    except OSError as exc:
        _log(
            f"exit: could not write the pending exit of #{view.item.item_id} ({exc}); "
            "exit not started, the item stays claimed"
        )
        return
    _run_exit(seams, config, view, pending)


def _run_exit(
    seams: TickSeams, config: SquadraConfig, view: IncrementView, pending: PendingExit
) -> None:
    """Run an Attempt's exit from its pending exit.

    It runs the :class:`ExitStep`s the pending exit does not mark done, in
    order (tear down, import the commits, write the exit record, remove the
    workspace), each only after the one before it worked, recording each in the
    pending exit. Then it writes the ending through :func:`_end_claim` and
    deletes the pending exit. It takes nothing about why the Attempt is ending:
    the steps never read the ending, which only travels to the exit record and
    :func:`_end_claim`, so handoff (SQ20) and Rehosted (SQ14) can call it. A
    step that fails leaves the pending exit for the next tick to resume, with
    the same Attempt number.

    A resumed exit acts in a later tick than the one that decided it, so every
    read of the view here and in :func:`_end_claim` is either decided then
    (stored in the pending exit) or observed now, on purpose (Juval, N57):

    - the ending, n, the edge, the budget and what is kept: decided then, in
      the pending exit; never re-derived.
    - ``view.gather_import``: observed now, read only by :func:`_begin_exit`,
      in the tick that decided the exit.
    - ``view.branch(config)``: observed now. It comes from the status file where
      one exists. Without one (the contained flow until SQ10) it is derived
      from the item's title now, which a human can edit after the claim, so the
      import and the removal can miss the Attempt's workspace. SQ10's claim
      record closes this (Juval, N57, round three).
    - ``view.lifecycle``: observed now: the requeue is a transition from the
      bucket the item is in now, and DONE keeps ``claimed`` for finalize.
    - ``view.item.tags``: observed now: Relinquished drops the fleet tags the
      item carries now.
    - ``view.status``: observed now: ``last_error`` is written wherever a status
      file exists now.
    """
    item_id: int = view.item.item_id
    for step in ExitStep:
        if step in pending.completed:
            continue
        advanced: PendingExit | None = _run_exit_step(seams, config, view, pending, step)
        if advanced is None:
            _log(
                f"exit: #{item_id} Attempt {pending.attempt} stopped at {step.value}; "
                "its pending exit is kept and resumes next tick"
            )
            return
        pending = advanced
        try:
            seams.write_pending_exit(item_id, config.fleet_root, pending)
        except OSError as exc:
            _log(f"exit: could not record {step.value} for #{item_id} ({exc}); resumes next tick")
            return
    if not _end_claim(seams, config, view, pending):
        _log(
            f"exit: #{item_id} Attempt {pending.attempt}'s ending was not written; its pending "
            "exit is kept and next tick's bucket decides it"
        )
        return
    try:
        seams.delete_pending_exit(item_id, config.fleet_root)
    except OSError as exc:
        _log(f"exit: could not delete the pending exit of #{item_id} ({exc})")


def _run_exit_step(  # noqa: PLR0911 - one return per step and outcome
    seams: TickSeams,
    config: SquadraConfig,
    view: IncrementView,
    pending: PendingExit,
    step: ExitStep,
) -> PendingExit | None:
    """Run one exit step; return the pending exit with it done, or ``None`` if it failed."""
    item_id: int = view.item.item_id
    spec: SandboxSpec = _spec(view, config)
    done: tuple[ExitStep, ...] = (*pending.completed, step)
    match step:
        case ExitStep.TEAR_DOWN:
            if not _teardown(seams, item_id, spec.project):
                return None
            return replace(pending, completed=done)
        case ExitStep.IMPORT_COMMITS:
            if isinstance(pending.commits_kept, QuarantinedTip):
                return replace(pending, completed=done)  # kept already; never less
            kept: CommitsKept = seams.workspace.import_commits(
                item_id, pending.attempt, view.branch(config), spec.workspace
            )
            return replace(pending, completed=done, commits_kept=kept)
        case ExitStep.WRITE_EXIT_RECORD:
            if pending.commits_kept is None:
                return None
            record: ExitRecord = ExitRecord(
                attempt=pending.attempt,
                ending=pending.ending,
                edge=pending.edge,
                attempt_budget=pending.attempt_budget,
                commits_kept=pending.commits_kept,
                manifest_read=seams.read_manifest(spec.workspace),
            )
            try:
                seams.write_exit_record(item_id, config.fleet_root, record)
            except OSError as exc:
                _log(f"exit: could not write the exit record of #{item_id} ({exc})")
                return None
            return replace(pending, completed=done)
        case ExitStep.REMOVE_WORKSPACE:
            if not _remove_workspace(seams, item_id, spec.workspace):
                return None
            return replace(pending, completed=done)


EndingEvent = Reaped | Relinquished | Escalated


def _ending_event(pending: PendingExit, branch: str) -> EndingEvent:
    """Build the ending's board record from the pending exit, as decided."""
    kept: CommitsKept | None = pending.commits_kept
    if kept is None:  # unreachable: the import step runs before the ending
        raise ValueError("an ending is written only after the import")
    match pending.ending:
        case Ending.REAPED if pending.edge is not None:
            return Reaped(attempt=pending.attempt, edge=pending.edge, commits_kept=kept)
        case Ending.ESCALATED if pending.edge is not None:
            return Escalated(
                attempt=pending.attempt,
                edge=pending.edge,
                attempt_budget=pending.attempt_budget,
                commits_kept=kept,
            )
        case Ending.RELINQUISHED:
            return Relinquished(attempt=pending.attempt, branch=branch, commits_kept=kept)
        case _:
            raise ValueError(f"an exit never writes the ending {pending.ending.value!r}")


def last_error_of(event: EndingEvent) -> str:
    """Word the ending line in plain text, as ``last_error`` records it (Eric, N50)."""
    match event:
        case Reaped(attempt=attempt, edge=edge, commits_kept=kept):
            return f"reaped: Attempt {attempt} {evidence_of(edge)}; {commits_clause(kept)}"
        case Escalated(attempt=attempt, edge=edge, commits_kept=kept):
            return (
                f"escalated ({event.cause}): Attempt {attempt} {evidence_of(edge)}; "
                f"{commits_clause(kept)}"
            )
        case Relinquished(attempt=attempt, commits_kept=kept):
            return f"relinquished: Attempt {attempt} withdrawn in flight; {commits_clause(kept)}"


def _end_claim(
    seams: TickSeams, config: SquadraConfig, view: IncrementView, pending: PendingExit
) -> bool:
    """Write an exit's ending, as decided: the one function that writes an ending.

    Last in the exit, after the workspace is removed, because the texts state
    what the steps did. Today its body is the status line, the tags, the state
    and the comment; SQ14 swaps it for the board adapter's ``end_claim``. The
    stored ending (its kind, n, commits and charge) is written even if the board
    changed meanwhile, but its requeue is gated by the model from the item's
    bucket now (:func:`squadra.engines.requeue_refusal`): written only from
    ACTIVE or QUEUED. A requeue the model refuses gets no Reaped comment (its
    text says "Requeued."), and the refusal is reported for this item (N25;
    Juval, N57). The requeue is written before anything else: if the board
    refuses it, its bucket changed since the gather and the refusal doesn't say
    to what, so nothing more is written and this returns ``False``; the pending
    exit stays and next tick's bucket decides (Juval, N57, round three).

    The ending is written at least once: every write in it is idempotent except
    the comment, which repeats once per tick in which the pending exit's delete
    failed. SQ14's board-held claim makes it once.

    An ending drops ``claimed`` only when it hands the item to a successor: the
    queue (a written requeue), or a human (Escalated's ``failed`` tag and text;
    Relinquished's text). A Reaped ending on an item a human delivered by hand
    (DONE) has only finalize, so ``claimed`` stays and finalize runs when the
    PR merges (Juval, N57, round two).

    - Reaped: requeued (the item moved to QUEUED, then ``claimed`` dropped).
    - Escalated: tagged ``failed``, keeps its state, ``claimed`` dropped last.
    - Relinquished: writes no lifecycle state (ADR-0004); the other fleet tags
      dropped, ``claimed`` last. The branch, any PR and the status file stay.
    """
    item_id: int = view.item.item_id
    branch: str = view.branch(config)
    event: EndingEvent = _ending_event(pending, branch)
    match event:
        case Reaped():
            # The ending stays as decided; its requeue is a model-gated transition
            # from the item's bucket now, refused alike on every board, with no
            # Reaped comment, whose text says "Requeued." (Juval, N57).
            refusal: str | None = requeue_refusal(view.lifecycle)
            if view.lifecycle is Lifecycle.DONE:
                # Delivered by hand: finalize is the only successor, so the claim
                # passes to it and ``claimed`` stays. No ``failed`` park either: a
                # later DONE -> ACTIVE would read it as crash evidence and start a
                # second exit for this Attempt (Juval, N57, round two).
                _record_last_error(seams, config, view, event, parked_state=None)
                _log(f"requeue refused for #{item_id}: {refusal}; left to finalize")
                _log(f"exit: #{item_id} {last_error_of(event)}")
                return True
            if refusal is None and not _set_state_or_report(
                seams, item_id, Lifecycle.QUEUED, "requeue"
            ):
                # The board refused: its bucket changed since the gather, and the
                # refusal doesn't say to what. Write nothing more; next tick's
                # bucket decides (Juval, N57, round three).
                return False
            _record_last_error(seams, config, view, event, parked_state="failed")
            seams.board.remove_tag(item_id, config.tags.claimed)
            if refusal is not None:
                _log(f"requeue refused for #{item_id}: {refusal}; left as the board has it")
                _log(f"exit: #{item_id} {last_error_of(event)}")
                return True
            seams.board.add_comment(item_id, event)
        case Escalated():
            _record_last_error(seams, config, view, event, parked_state=None)
            seams.board.add_tag(item_id, config.tags.failed)
            seams.board.add_comment(item_id, event)
            seams.board.remove_tag(item_id, config.tags.claimed)
        case Relinquished():
            _record_last_error(seams, config, view, event, parked_state="withdrawn")
            for tag in view.item.tags:
                if config.tags.is_fleet_tag(tag) and tag != config.tags.claimed:
                    seams.board.remove_tag(item_id, tag)
            seams.board.add_comment(item_id, event)
            seams.board.remove_tag(item_id, config.tags.claimed)
    _log(f"exit: #{item_id} {last_error_of(event)}")
    return True


def _record_last_error(
    seams: TickSeams,
    config: SquadraConfig,
    view: IncrementView,
    event: EndingEvent,
    *,
    parked_state: ParkedState | None,
) -> None:
    """Write the ending's ``last_error`` (and park), wherever a status file exists.

    In the contained flow there is none until SQ10; the exit record and the
    board comment carry the same commits clause.
    """
    if view.status is None:
        return
    changes: StatusUpdate = (
        StatusUpdate(last_error=last_error_of(event))
        if parked_state is None
        else StatusUpdate(
            phase="parked", parked_state=parked_state, last_error=last_error_of(event)
        )
    )
    seams.update_status(view.item.item_id, changes, config.fleet_root)


def _teardown(seams: TickSeams, item_id: int, project: str) -> bool:
    """Tear ``project`` down through the shared verb, logging a failure.

    In an exit a failure leaves the pending exit for the next tick to resume
    (SQ7g2b); elsewhere (handoff, park) it is reported, not lost (Juval, N45).
    """
    torn_down: bool = seams.sandbox.teardown(project)
    if not torn_down:
        _log(
            f"teardown: compose down -v failed for #{item_id} ({project}); its "
            "containers, networks or volumes may be left running"
        )
    return torn_down


def _remove_workspace(seams: TickSeams, item_id: int, workspace: Path) -> bool:
    """Remove an Attempt's workspace, logging a failure (see :func:`_teardown`)."""
    removed: bool = seams.cleanup.remove_workspace(workspace)
    if not removed:
        _log(f"cleanup: could not remove #{item_id}'s workspace {workspace}; left on disk")
    return removed


def _claim_up_to_budget(
    seams: TickSeams,
    config: SquadraConfig,
    claimable: Sequence[IncrementView],
    inflight: Sequence[int],
) -> None:
    """Claim+launch at most ``cap - inflight`` increments from the engine's claimable set.

    The cross-increment claim budget stays orchestrator-side (the engine emits a
    per-increment ``SignalClaimable``; this is the single place the cap is applied).
    ``cap == 0`` claims nothing (claim-suppression only — the non-claim decisions
    already ran). Candidates are claimed in id order (deterministic).
    """
    budget: int = config.cap - len(inflight)
    for view in claimable:
        if budget <= 0:
            break
        attempt: int = _next_attempt(view.status)
        if attempt > config.max_attempts:
            _decline_claim(seams, config, view, attempt)
            continue
        if _claim_and_launch(seams, config, view, attempt):
            budget -= 1


def _next_attempt(status: FleetStatus | None) -> int:
    """1 for a first claim; the previous attempt + 1 when a prior status exists.

    The engine emits ``SignalClaimable`` without an attempt (claimability is
    attempt-blind); the orchestrator owns the retry numbering, so an increment with a
    reaped prior attempt (its status records that attempt) claims ``attempt + 1``
    from a fresh workspace — the legacy claim pass's accounting.
    """
    return 1 if status is None else status.attempt + 1


def _decline_claim(
    seams: TickSeams, config: SquadraConfig, view: IncrementView, attempt: int
) -> None:
    """Decline a claim whose Attempt ``attempt`` would exceed the attempt budget.

    Not an ending and not an Attempt (N47): no Attempt starts, so the record,
    :class:`AttemptBudgetExhausted`, names none and carries no commits. It
    fires only for a manually requeued item whose budget is spent (an exhausted
    exit tags ``failed``, which is never claimable); it must never claim past
    the budget. ``charged`` is the Attempts already charged, which until SQ14
    is the status file's attempt number, one less than the claim would take.
    """
    seams.board.add_tag(view.item.item_id, config.tags.failed)
    seams.board.add_comment(
        view.item.item_id,
        AttemptBudgetExhausted(charged=attempt - 1, attempt_budget=config.max_attempts),
    )


def _claim_and_launch(
    seams: TickSeams, config: SquadraConfig, view: IncrementView, attempt: int
) -> bool:
    """Run the claim protocol for one increment; roll back if create/launch fails.

    Protocol parity with the legacy claim pass plus the new commit-only setup: the
    supervisor fetches the target remote, deletes any quarantine ref an earlier
    claim left under the Attempt's number, records the Attempt's base commit, makes
    the Attempt's workspace at it (in that order, so a workspace exists only if its
    base commit was recorded first) and injects the read-only increment context
    *before* the launch (ADR-0002 §§1–2), then moves the board (state→active,
    claimed tag, ``Claimed`` comment, claimed-at marker) and launches the sandbox.
    The context's board reads run before any host write, so a board error that
    ends the tick (any but a refused state write) leaves nothing on disk. A
    failed fetch, or a failed delete, claims nothing. A failed create, a failed context write, a
    refused claim and a failed launch each undo what the claim set up (the
    project torn down after a launch, the workspace removed, the base commit's
    record removed), so the next claim of the same Attempt finds no workspace in
    its way; a failed launch also rolls the claim back to QUEUED. A board that refuses the claim's or the
    rollback's state write (the issue closed since the gather) is reported for
    this item, and the tick goes on.
    """
    item: WorkItem = view.item
    branch: str = increment_branch(item.item_id, item.title, attempt, config.branch_template)
    spec: SandboxSpec = _spec_for(item.item_id, branch, config)
    now: str = _utcnow_iso()
    runner_id: str = f"runner-{item.item_id}-a{attempt}"
    # Reads before writes: a board error here ends the tick before any host write
    # (Juval, ledger N45: finding 7 reopened by this path).
    context: IncrementContext = _increment_context(seams, item)

    base: BaseCommit | None = _fetch_base_and_delete_stale_ref(
        seams, config, item.item_id, branch, attempt
    )
    if base is None:
        return False
    seams.write_base_commit(item.item_id, config.fleet_root, base.sha)
    if not seams.workspace.create(branch, spec.workspace, base).created:
        _log(f"claim: workspace create failed for #{item.item_id} ({branch}); not claimed")
        seams.remove_base_commit(item.item_id, config.fleet_root)
        return False
    try:
        seams.write_context(spec.workspace, context)
    except OSError as exc:
        _log(
            f"claim: increment context write failed for #{item.item_id} ({branch}): {exc}; not claimed"
        )
        _undo_claim_setup(seams, config, item.item_id, spec, launched=False)
        return False

    if not _set_state_or_report(seams, item.item_id, Lifecycle.ACTIVE, "claim"):
        _undo_claim_setup(seams, config, item.item_id, spec, launched=False)
        return False
    seams.board.add_tag(item.item_id, config.tags.claimed)
    seams.board.add_comment(item.item_id, Claimed(runner_id=runner_id, branch=branch, when=now))
    seams.write_claimed_at(item.item_id, config.fleet_root, now)
    if seams.sandbox.launch(spec):
        return True
    _undo_claim_setup(seams, config, item.item_id, spec, launched=True)
    seams.board.remove_tag(item.item_id, config.tags.claimed)
    if _set_state_or_report(seams, item.item_id, Lifecycle.QUEUED, "rollback"):
        seams.board.add_comment(item.item_id, RolledBack(reason="sandbox launch failed"))
    return False


def _fetch_base_and_delete_stale_ref(
    seams: TickSeams, config: SquadraConfig, item_id: int, branch: str, attempt: int
) -> BaseCommit | None:
    """Fetch the claim's base commit, then delete the stale ref under the Attempt's number.

    ``None`` (logged) when either fails: nothing has been written yet, so
    nothing is claimed and there is nothing to undo. The claim is the one moment
    the host knows which attempt number it uses, so deleting a ref an earlier
    claim left under it happens here, once, and never at a later tick's import
    (Juval, ledger N52).
    """
    base: BaseCommit | None = seams.workspace.fetch_base(config.base_branch)
    if base is None:
        _log(
            f"claim: fetch of origin/{config.base_branch} failed for #{item_id} ({branch}); not claimed"
        )
        return None
    if not seams.cleanup.delete_quarantine_ref(item_id, attempt):
        _log(
            f"claim: deleting {quarantine_ref(item_id, attempt)} failed for #{item_id} "
            f"({branch}); not claimed"
        )
        return None
    return base


def _undo_claim_setup(
    seams: TickSeams, config: SquadraConfig, item_id: int, spec: SandboxSpec, *, launched: bool
) -> None:
    """Undo a claim's host-side setup: the project (if launched), workspace, base commit.

    Without this, the next claim of the item derives the same Attempt (no runner
    wrote a status), so the same workspace path, and ``create`` refuses an
    existing path every tick. A removal that fails is logged; the item then
    stays unclaimable until a human removes the workspace.
    """
    if launched:
        _teardown(seams, item_id, spec.project)
    _remove_workspace(seams, item_id, spec.workspace)
    seams.remove_base_commit(item_id, config.fleet_root)


def _set_state_or_report(seams: TickSeams, item_id: int, state: Lifecycle, what: str) -> bool:
    """Move one item into ``state``; report the board's refusal and return ``False``.

    Only ``StateWriteRefusedError`` is caught: the board refusing to move this
    item (ledger N20, ruling 6: a closed GitHub issue is never reopened). The
    tick reports it for the item and goes on; every other board error ends it.
    """
    try:
        seams.board.set_state(item_id, state)
    except StateWriteRefusedError as exc:
        _log(f"{what} refused for #{item_id}: {exc}; left as the board has it")
        return False
    return True


def _increment_context(seams: TickSeams, item: WorkItem) -> IncrementContext:
    """Read the increment's Issue + Tasks + predecessor states for the agent's context.

    The contained agent has no board, so the supervisor reads what the agent would
    have queried and injects it as ``increment.json``. The Tasks listing is left empty
    here — the board seam exposes links, not per-Task detail; G2's runner consumes
    the Issue + predecessor states, and the Task detail is a later seam extension.
    """
    links: WorkItemLinks = seams.board.item_links(item.item_id)
    predecessor_states: dict[int, str] = {
        predecessor: seams.board.item_state(predecessor).value
        for predecessor in links.predecessor_ids
    }
    return IncrementContext(
        issue_id=item.item_id,
        title=item.title,
        tasks=(),
        predecessor_states=predecessor_states,
    )


# --- claim-work gating for the auth probe (claim-only, ADR-0002 decision 4) ----


def _claim_work_pending(
    views: Sequence[IncrementView], config: SquadraConfig, held: Sequence[int]
) -> bool:
    """Whether this tick will try to claim+launch — the only claude-dependent work.

    Finalize cleanup is deterministic now, so only a claim within budget pays for
    the auth probe. Idle and saturated ticks never probe (budget <= 0 ⇒ no claim).
    """
    inflight: int = sum(1 for v in views if _is_inflight(v, config)) + len(held)
    if config.cap - inflight <= 0:
        return False
    return any(_is_claim(v) for v in views)


def _is_claim(view: IncrementView) -> bool:
    """Whether an increment's decision is to claim (emits ``SignalClaimable``)."""
    return any(isinstance(action, SignalClaimable) for action in view.decision.actions)


def _is_inflight(view: IncrementView, config: SquadraConfig) -> bool:
    """Whether an increment counts against the claim budget (:func:`_may_be_up`)."""
    return _may_be_up(view.item, view.lifecycle, config)


def _spec(view: IncrementView, config: SquadraConfig) -> SandboxSpec:
    """Build the sandbox spec for an increment's current branch."""
    return _spec_for(view.item.item_id, view.branch(config), config)


def _utcnow_iso() -> str:
    """Return the current UTC time in ISO 8601 form (seconds precision)."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def _log(message: str) -> None:
    """Emit one timestamped log line (fleet-tick.sh appends stdout to the log)."""
    print(f"[{_utcnow_iso()}] supervisor: {message}")


# --- dry-run boundary ----------------------------------------------------------


class ReadOnlyBoard:
    """``BoardAccess`` decorator that physically cannot write to the board.

    Reads delegate to the wrapped client; every write logs the action a real tick
    WOULD have performed and does nothing. Dry-run safety is this boundary, not a
    flag threaded through the tick — an execution path (present or future) that
    reaches ``seams.board`` with a write cannot mutate while dry-run is active.
    """

    def __init__(self, inner: BoardAccess) -> None:
        """Wrap ``inner``, passing its reads through and absorbing its writes."""
        self._inner = inner

    def items_in_state(self, state: Lifecycle) -> tuple[WorkItem, ...]:
        """Pass the read through to the wrapped client."""
        return self._inner.items_in_state(state)

    def completed_pr_url(self, branch: str) -> str | None:
        """Pass the read through to the wrapped client."""
        return self._inner.completed_pr_url(branch)

    def item_links(self, item_id: int) -> WorkItemLinks:
        """Pass the read through to the wrapped client."""
        return self._inner.item_links(item_id)

    def in_claim_scope(self, item_id: int) -> bool:
        """Pass the read through to the wrapped client."""
        return self._inner.in_claim_scope(item_id)

    def item_state(self, item_id: int) -> Lifecycle:
        """Pass the read through to the wrapped client."""
        return self._inner.item_state(item_id)

    def validate_config(self) -> None:
        """Pass the validation read through (a live-board read, no mutation)."""
        self._inner.validate_config()

    def set_state(self, item_id: int, state: Lifecycle) -> None:
        """Absorb the write, logging the would-be state transition."""
        _log(f"[dry-run] WOULD move #{item_id} to {state.value}")

    def add_tag(self, item_id: int, tag: str) -> None:
        """Absorb the write, logging the would-be tag addition."""
        _log(f"[dry-run] WOULD add tag '{tag}' to #{item_id}")

    def remove_tag(self, item_id: int, tag: str) -> None:
        """Absorb the write, logging the would-be tag removal."""
        _log(f"[dry-run] WOULD remove tag '{tag}' from #{item_id}")

    def add_comment(self, item_id: int, event: CommentEvent) -> None:
        """Absorb the write, logging the would-be discussion event."""
        _log(f"[dry-run] WOULD comment on #{item_id}: {event}")

    def items_with_origin(self) -> tuple[OriginRecord, ...]:
        """Pass the read through to the wrapped client."""
        return self._inner.items_with_origin()

    def create_increment(self, request: IncrementRequest, partial_item: int | None = None) -> int:
        """Absorb the write, logging it; return the item finished, else 0 (no board item)."""
        if partial_item is not None:
            _log(f"[dry-run] WOULD finish #{partial_item} for origin {request.origin!r}")
            return partial_item
        _log(f"[dry-run] WOULD queue origin {request.origin!r} under #{request.parent}")
        return 0


def _dry_run_remote_auth() -> RemoteAuthProbe:
    """Skip the remote preflight — a ``git ls-remote`` probe is itself a network side effect."""
    _log("[dry-run] WOULD run the git remote auth preflight; assuming it passes")
    return RemoteAuthProbe(ok=True)


def _dry_run_claim_preconditions() -> tuple[str, ...]:
    """Let the plan go on; ``main`` checks the pure preconditions and sets the exit."""
    return ()


def _dry_run_auth_ok() -> bool:
    """Skip the auth preflight — a spawned ``claude -p`` probe is itself a side effect."""
    _log("[dry-run] WOULD run the claude auth preflight; assuming it passes")
    return True


def _dry_run_write_context(workspace: Path, _context: object) -> Path:
    """Absorb the increment-context injection, logging it; return the would-be path."""
    from squadra.manifest import increment_context_path  # noqa: PLC0415

    path: Path = increment_context_path(workspace)
    _log(f"[dry-run] WOULD inject increment context at {path}")
    return path


def _dry_run_update_status(item_id: int, _changes: StatusUpdate, _fleet_root: Path) -> None:
    """Absorb the status-file write, logging it."""
    _log(f"[dry-run] WOULD update the status file of #{item_id}")


def _dry_run_write_base_commit(item_id: int, _fleet_root: Path, _sha: str) -> None:
    """Absorb the base-commit record, logging it."""
    _log(f"[dry-run] WOULD write the base commit of #{item_id}")


def _dry_run_remove_base_commit(item_id: int, _fleet_root: Path) -> None:
    """Absorb the base-commit removal, logging it."""
    _log(f"[dry-run] WOULD remove the base commit of #{item_id}")


def _dry_run_write_claimed_at(item_id: int, _fleet_root: Path, _timestamp: str) -> None:
    """Absorb the claimed-at marker write, logging it."""
    _log(f"[dry-run] WOULD write the claimed-at marker of #{item_id}")


def _dry_run_write_fleet_stamp(_fleet_root: Path, fleet_name: str) -> None:
    """Absorb the fleet-name stamp write, logging it."""
    _log(f"[dry-run] WOULD stamp fleet_root with fleet name {fleet_name!r}")


def _dry_run_write_pending_exit(item_id: int, _fleet_root: Path, _pending: PendingExit) -> None:
    """Absorb the pending exit's write, logging it."""
    _log(f"[dry-run] WOULD write the pending exit of #{item_id}")


def _dry_run_delete_pending_exit(item_id: int, _fleet_root: Path) -> None:
    """Absorb the pending exit's delete, logging it."""
    _log(f"[dry-run] WOULD delete the pending exit of #{item_id}")


def _dry_run_write_exit_record(item_id: int, _fleet_root: Path, _record: ExitRecord) -> None:
    """Absorb the exit record's write, logging it."""
    _log(f"[dry-run] WOULD write the exit record of #{item_id}")


def _dry_run_commits_present(_fleet_home: FleetHome, base: BaseCommit, kept: CommitsKept) -> bool:
    """Approximate the verdict: the bundle lists the branch and its tip is not the base commit.

    The dry-run import wrote no quarantine ref, so nothing can be counted in
    ``FLEET_HOME``; the bundle's listed tip stands in for it.
    """
    return isinstance(kept, QuarantinedTip) and kept.sha != base.sha


def dry_run_seams(seams: TickSeams) -> TickSeams:
    """Wrap every mutating seam so the tick cannot mutate anything.

    Reads pass through — the tick still gathers facts and decides, reporting the
    would-be actions — but every write (board, sandbox launch/teardown/exec,
    deterministic cleanup, the claim's fetch and workspace create and removal, the
    import of an exited Attempt's bundle, the remote + claude auth probes,
    increment-context injection, local status/marker/stamp/base-commit files,
    and the exit's pending exit and exit record)
    becomes a logged ``[dry-run] WOULD …`` no-op. The fact-gathering read seams
    (``sandbox.inspect`` / ``logs``, ``read_manifest``, ``read_pending_exit``,
    ``workspace.read_base``)
    stay real: they are pure reads and the plan is meaningless without them.
    ``commits_present`` reads the quarantine ref the absorbed import never wrote,
    so it becomes the dry-run approximation. The tick lock and supervisor log are
    still written — coordination artifacts, not fleet state.
    """
    return replace(
        seams,
        board=ReadOnlyBoard(seams.board),
        sandbox=DryRunSandbox(seams.sandbox),
        cleanup=DryRunCleanup(seams.cleanup),
        workspace=DryRunWorkspace(seams.workspace),
        commits_present=_dry_run_commits_present,
        claim_preconditions=_dry_run_claim_preconditions,
        remote_auth=_dry_run_remote_auth,
        auth_ok=_dry_run_auth_ok,
        write_context=_dry_run_write_context,
        update_status=_dry_run_update_status,
        write_base_commit=_dry_run_write_base_commit,
        remove_base_commit=_dry_run_remove_base_commit,
        write_claimed_at=_dry_run_write_claimed_at,
        write_fleet_stamp=_dry_run_write_fleet_stamp,
        write_pending_exit=_dry_run_write_pending_exit,
        delete_pending_exit=_dry_run_delete_pending_exit,
        write_exit_record=_dry_run_write_exit_record,
    )


def build_seams(  # noqa: PLR0913 - the composition root, one input per host fact
    config: SquadraConfig,
    *,
    dry_run: bool = False,
    agent_env: Mapping[str, str] | None = None,
    docker_env_passthrough: Sequence[str] = (),
    docker_env_refusal: str | None = None,
    remote_refusal: str | None = None,
) -> TickSeams:
    """Build the production seams; with ``dry_run``, wrap them so nothing can mutate.

    ``agent_env`` is the agent's secrets (``secrets.agent_environ``), handed to
    the sandbox's ``up`` and to no other call (ADR-0002 §11).
    ``docker_env_passthrough`` is the host's extra non-secret names for every
    docker call (``sandbox.docker_passthrough``); ``docker_env_refusal`` is why
    the host's list was refused, if it was, in which case the passthrough must
    be empty and the tick refuses claims.
    """
    if docker_env_refusal is not None and docker_env_passthrough:
        raise ValueError("a refused passthrough list must be passed as empty, never in part")
    remote: TargetRemote = TargetRemote(config.fleet_home)
    # One ComposeSandbox backs both: finalize's compose_down is the same
    # project-keyed teardown verb the exits use (N45).
    sandbox: ComposeSandbox = ComposeSandbox(
        agent_env=agent_env, passthrough=docker_env_passthrough
    )
    seams = TickSeams(
        board=build_board(config),
        sandbox=sandbox,
        cleanup=DeterministicCleanup(config.fleet_home, teardown=sandbox.teardown),
        # One TargetRemote backs both, so the probe runs the claim fetch's auth path.
        workspace=BundleWorkspaceAccess(
            config.fleet_home, credential=remote.credential, fleet_root=config.fleet_root
        ),
        claim_preconditions=partial(
            pure_claim_refusals,
            dict(agent_env or {}),
            docker_env_refusal,
            remote_refusal,
            config.trust_domain_refusal(),
        ),
        remote_auth=remote.probe,
    )
    if not dry_run:
        return seams
    _log(
        "DRY-RUN tick: reads and planning only — every board write, sandbox launch/"
        "teardown, deterministic cleanup, workspace change, remote + claude probe, increment-context "
        "injection, and local fleet-state write is suppressed and logged as '[dry-run] WOULD …'"
    )
    return dry_run_seams(seams)


def main(
    argv: Sequence[str] | None = None,
    *,
    agent_env: Mapping[str, str] | None = None,
    remote_refusal: str | None = None,
) -> int:
    """Run one supervisor tick against the configured board and sandbox substrate.

    ``agent_env`` is the agent's secrets, from ``fleet-tick``'s Key Vault fetch;
    ``None`` (``squadra tick``, the tmux ticker) projects them from this host's
    environment (:func:`squadra.secrets.agent_environ_from_host`).
    ``remote_refusal`` is why ``fleet-tick``'s sync couldn't reach the remote,
    if it couldn't: claims are refused, the non-claim duties still run.
    """
    parser = argparse.ArgumentParser(
        prog="squadra-supervisor",
        description="One AFK-fleet supervisor tick (ADR-0002 / ADR-0001).",
    )
    parser.add_argument("--fleet-root", type=Path, default=None)
    parser.add_argument("--fleet-home", type=Path, default=None)
    parser.add_argument("--provider", default=None, help="override the board provider")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="run the full tick fact-gather + plan logic but suppress every side "
        "effect (board writes, sandbox launch/teardown, deterministic cleanup, "
        "workspace changes, claude spawns, local fleet-state writes); "
        "FLEET_DRY_RUN=1 is equivalent",
    )
    args: argparse.Namespace = parser.parse_args(argv)
    try:
        config: SquadraConfig = load_config(
            fleet_root=args.fleet_root, fleet_home=args.fleet_home, provider=args.provider
        )
    except ConfigError as exc:
        print(f"supervisor: configuration invalid: {exc}", file=sys.stderr)
        return 1
    # A bad passthrough list refuses claims only, not the tick (N58, Juval): no
    # passthrough at all, never the names that passed, and run_tick refuses claims.
    passthrough: tuple[str, ...] = ()
    passthrough_refusal_reason: str | None = None
    try:
        passthrough = docker_passthrough()
    except DockerEnvConfigError as exc:
        passthrough_refusal_reason = str(exc)
    dry_run: bool = bool(args.dry_run) or FLEET_DRY_RUN
    agent_secrets: Mapping[str, str] = agent_environ_from_host() if agent_env is None else agent_env
    seams: TickSeams = build_seams(
        config,
        dry_run=dry_run,
        agent_env=agent_secrets,
        docker_env_passthrough=passthrough,
        docker_env_refusal=passthrough_refusal_reason,
        remote_refusal=remote_refusal,
    )
    rc: int = _validated_tick(seams, config)
    if dry_run and rc == 0:
        return _dry_run_exit(
            pure_claim_refusals(
                agent_secrets,
                passthrough_refusal_reason,
                remote_refusal,
                config.trust_domain_refusal(),
            )
        )
    return rc


def _validated_tick(seams: TickSeams, config: SquadraConfig) -> int:
    """Validate the board and run the tick; 1 on a failure that stopped it."""
    try:
        seams.board.validate_config()
        return run_tick(seams, config)
    except BoardValidationError as exc:
        print(f"supervisor: board configuration invalid: {exc}", file=sys.stderr)
        return 1
    except FleetStatusError as exc:
        print(f"supervisor: status file refused: {exc}", file=sys.stderr)
        return 1
    except TagWriteError as exc:
        print(f"supervisor: tag write failed verification: {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        stderr: str = exc.stderr if isinstance(exc.stderr, str) else ""
        print(f"supervisor: board call failed: {exc} {stderr}", file=sys.stderr)
        return 1


def _dry_run_exit(refusals: tuple[str, ...]) -> int:
    """Return a planned dry run's exit: 0, or 3 if the host could claim nothing.

    The dry run's exit has one reader, goss's install gate, so it certifies the
    host's pure claim preconditions whatever the board holds (N58, Juval's
    option C). The probes stay assumed: the gate does not certify them.
    """
    for reason in refusals:
        _log(f"[dry-run] claims would be refused: {reason}")
    return DRY_RUN_CLAIMS_REFUSED_EXIT if refusals else 0


if __name__ == "__main__":
    raise SystemExit(main())
