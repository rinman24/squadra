"""The sandbox ResourceAccess seam (ADR-0002 decisions 1 & 5).

``SandboxAccess`` is the provider-neutral contract the supervisor's orchestration
(F4) depends on to run one increment's Claude agent in a per-increment ephemeral Docker
compose project — the **agent-as-command, one-shot, inspect-driven** model:
``launch`` does build + ``compose up -d`` and returns immediately (the
non-blocking tick is preserved), the container's lifecycle *is* the agent's
lifecycle, and ``inspect`` derives the agent's liveness/exit from ``docker
inspect``. The seam **replaces the old ``Launcher`` protocol** and absorbs its
``pid_alive`` liveness into ``inspect`` (the ``runner.pid`` sidecar is dropped).

The seam speaks the neutral :class:`~squadra.domain.SandboxStatus` /
:class:`~squadra.domain.ExecResult` vocabulary and takes a
:class:`~squadra.domain.SandboxSpec`; it never returns Docker-native strings.
``ComposeSandbox`` is the concrete compose-backed adapter (a later behavior in
this increment) and ``DryRunSandbox`` the write-blocking dry-run decorator (mirroring
:class:`squadra.supervisor.ReadOnlyBoard`).
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
import json
import os
import subprocess
from typing import Final, Protocol, cast

from squadra.domain import (
    ExecResult,
    SandboxAbsent,
    SandboxExited,
    SandboxRunning,
    SandboxSpec,
    SandboxStatus,
)


class SandboxAccess(Protocol):
    """The provider-neutral sandbox operations the orchestration depends on.

    Replaces the ``Launcher`` protocol. ``launch`` / ``teardown`` / ``exec`` are
    the mutations; ``inspect`` / ``logs`` are the reads (so the dry-run decorator
    blocks exactly the mutations). One adapter instance serves every concurrent
    increment. ``teardown`` takes only the project name, a host-held identity: the
    compose file lives in the agent-writable workspace, so no call after
    ``launch`` may depend on it (Juval, ledger N45), and the type keeps a later
    change from passing it back in.
    """

    def launch(self, spec: SandboxSpec) -> bool:
        """Build and start the increment's sandbox (``compose up -d``), non-blocking.

        Returns ``False`` when the build or the up failed (the ``build-failed``
        failure edge); ``True`` once the agent container has been created. The
        agent's *progress* is observed later via :meth:`inspect`, not awaited
        here — the tick stays non-blocking (ADR-0002 §5).
        """
        ...

    def inspect(self, spec: SandboxSpec) -> SandboxStatus:
        """Return the agent container's observed state (the agent's liveness).

        ``running`` / ``exited(code)`` / ``absent`` — derived from ``docker
        inspect``. In the agent-as-command model the exit code *is* the agent's
        exit code. This subsumes the old ``pid_alive`` liveness check.
        """
        ...

    def logs(self, spec: SandboxSpec) -> str:
        """Return the agent container's captured logs (``compose logs``)."""
        ...

    def teardown(self, project: str) -> bool:
        """Remove the whole compose ``project`` + volumes (``compose down -v``).

        Keyed by the project name alone, never a compose file: the one teardown
        verb, shared by the sandbox exits and finalize's cleanup. Returns
        ``False`` when teardown left resources behind (the ``teardown-failed``
        edge — an orthogonal, non-blocking leak).
        """
        ...

    def exec(self, spec: SandboxSpec, command: tuple[str, ...]) -> ExecResult:
        """Run a one-off ``command`` in the running agent container (``docker exec``)."""
        ...


# --- docker inspect → SandboxStatus derivation --------------------------------

_RUNNING_STATUS: str = "running"


def status_from_inspect(state: object) -> SandboxStatus:
    """Project a ``docker inspect`` ``.State`` object onto a neutral status.

    ``state`` is the parsed ``.State`` mapping (``{"Status": "...", "ExitCode":
    n, ...}``); ``None`` (no such container) projects to
    :class:`~squadra.domain.SandboxAbsent`. A ``running`` status is
    :class:`~squadra.domain.SandboxRunning`; any other status (``exited`` /
    ``dead`` / ``created`` after the one-shot finishes) is treated as an exit and
    carries the ``.State.ExitCode`` as :class:`~squadra.domain.SandboxExited`
    (defaulting to ``0`` only when the field is genuinely absent).
    """
    if not isinstance(state, dict):
        return SandboxAbsent()
    fields: dict[str, object] = cast("dict[str, object]", state)
    status: object = fields.get("Status")
    if status == _RUNNING_STATUS:
        return SandboxRunning()
    exit_code: object = fields.get("ExitCode")
    return SandboxExited(exit_code=exit_code if isinstance(exit_code, int) else 0)


# --- compose-backed adapter ---------------------------------------------------

# The command-runner seam type: a docker argv and the *whole* environment docker
# runs with in, the completed process out. The adapter builds the environment
# above the seam (:meth:`ComposeSandbox._environ`), so a test's runner sees exactly
# what docker would inherit. The adapter needs both the exit code (launch/teardown
# success, exec status) and the captured stdout (inspect JSON, logs, exec output),
# so the seam returns the whole ``CompletedProcess`` (cf. the auth-probe runner in
# ``supervisor.py``).
DockerRun = Callable[[Sequence[str], Mapping[str, str]], "subprocess.CompletedProcess[str]"]

# The variable a consumer's compose file bind-mounts as ``/work``: the absolute
# host path of the Attempt's workspace. Set on ``up`` only: ``launch`` is the one
# call that reads the compose file, so it is the one call that interpolates it.
WORKSPACE_ENV: Final[str] = "FLEET_WORKSPACE"

# The host variables the docker client may inherit (SQ13 (b)), and no others: an
# allowlist, not a strip list, so a credential the host exports under any name
# (``GH_TOKEN``, ``AZURE_DEVOPS_EXT_PAT``, ``ANTHROPIC_API_KEY``) never reaches a
# compose file's interpolation. Every ``COMPOSE_*`` variable is dropped, so a
# project-scoped call can't be pointed at a compose file by ``COMPOSE_FILE``.
# Taken from the docker CLI's reference, not yet from a run (SQ10's VM start
# checks it; a missing one fails ``up`` safe, a claim rollback, but fails
# ``down -v`` as a non-blocking leak). ``DOCKER_CUSTOM_HEADERS`` stays out: it can
# carry a credential. The agent's own secrets reach ``up`` only, injected as
# ``agent_env`` (ADR-0002 §11), never through this list.
DOCKER_ENV_ALLOWLIST: Final[frozenset[str]] = frozenset(
    {
        "PATH",
        "HOME",  # docker's config, contexts and CLI plugins live under it
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_CONFIG",
        "DOCKER_CERT_PATH",
        "DOCKER_TLS",
        "DOCKER_TLS_VERIFY",
        "DOCKER_API_VERSION",
        "DOCKER_DEFAULT_PLATFORM",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
    }
)

# Every docker call runs from the filesystem root. Without ``-f``, compose looks
# for a compose file in the working directory and its parents; ``/`` has none,
# so a project-scoped call can't pick up ``FLEET_HOME``'s. With ``-f`` (``up``),
# relative paths resolve against the compose file's directory, not the cwd.
_DOCKER_CWD: Final[str] = "/"


def docker_environ(host: Mapping[str, str]) -> dict[str, str]:
    """Return the part of ``host`` the docker client may inherit: the allowlist's keys."""
    return {key: value for key, value in host.items() if key in DOCKER_ENV_ALLOWLIST}


def compose_project_argv(project: str, *args: str) -> list[str]:
    """Return the argv of a compose call scoped by project name alone, with no ``-f``.

    Every compose call after ``launch`` (``ps``, ``logs``, ``down``, ``exec``)
    uses this form, so none reads the compose file the agent can write.
    """
    return ["compose", "-p", project, *args]


def _run_docker(args: Sequence[str], env: Mapping[str, str]) -> "subprocess.CompletedProcess[str]":
    """Run a ``docker`` command, capturing output; never raises on a non-zero exit.

    ``env`` is docker's whole environment, built by the adapter; nothing is
    inherited from this process. The call runs from ``/`` (see ``_DOCKER_CWD``).
    Non-zero is information the adapter needs (a failed build, a leaked teardown,
    an exec exit status), not an exception — the engine classifies the failure
    edge from the returned code, so ``check=False`` is deliberate.
    """
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        check=False,
        env=dict(env),
        cwd=_DOCKER_CWD,
    )


class ComposeSandbox:
    """``SandboxAccess`` backed by ``docker compose`` (the agent-as-command model).

    ``launch`` is the only call that reads the compose file (``docker compose
    -p <project> -f <compose_file> up``, the target-repo-owned ``.squadra/``
    compose, ADR-0002 §15): it builds + ``up -d`` the project (the agent
    service's command *is* the runner, so bringing it up *is* starting the
    agent) and returns immediately. Every later call is scoped by the project
    name alone (:func:`compose_project_argv`): the file sits in the
    agent-writable workspace, so an agent that edits or deletes it can't hide
    its container from ``inspect`` or survive ``teardown``. ``inspect`` derives
    the agent's liveness/exit from ``docker inspect`` of the agent container;
    ``teardown`` removes the whole project with its volumes. The command runner
    is injected (the DI seam, like ``AzCliAdo``'s ``run``) so unit tests use a
    canned runner — no live Docker.

    Every call's environment is :func:`docker_environ` of the host's. ``up``
    alone adds ``FLEET_WORKSPACE`` and ``agent_env``, the secrets the agent may
    see (``secrets.agent_environ``, ADR-0002 §11), so a consumer's compose file can
    interpolate those and nothing else the host holds.
    """

    def __init__(
        self,
        run: DockerRun = _run_docker,
        *,
        agent_env: Mapping[str, str] | None = None,
        host_env: Mapping[str, str] | None = None,
    ) -> None:
        """Wire the adapter to its docker runner, the agent's secrets and the host env.

        ``host_env`` defaults to this process's environment, read at each call;
        only its allowlisted keys pass (:func:`docker_environ`).
        """
        self._run = run
        self._agent_env: dict[str, str] = dict(agent_env or {})
        self._host_env = host_env

    def _environ(self, launch: Mapping[str, str] | None = None) -> dict[str, str]:
        """Return one docker call's whole environment; ``launch`` is ``up``'s additions."""
        host: Mapping[str, str] = os.environ if self._host_env is None else self._host_env
        return {**docker_environ(host), **(launch or {})}

    def _run_project(self, project: str, *args: str) -> "subprocess.CompletedProcess[str]":
        """Run one compose call scoped by project name alone (no file, no workspace env)."""
        return self._run(compose_project_argv(project, *args), self._environ())

    def launch(self, spec: SandboxSpec) -> bool:
        """Build + ``compose up -d`` the project; ``False`` if the build/up failed.

        The one call that reads the compose file, with ``FLEET_WORKSPACE`` set
        to the Attempt's workspace and the agent's secrets for its interpolation.
        """
        argv: list[str] = [
            "compose",
            "-p",
            spec.project,
            "-f",
            str(spec.compose_file),
            "up",
            "-d",
            "--build",
        ]
        completed = self._run(
            argv, self._environ({**self._agent_env, WORKSPACE_ENV: str(spec.workspace)})
        )
        return completed.returncode == 0

    def inspect(self, spec: SandboxSpec) -> SandboxStatus:
        """Project the agent container's ``docker inspect .State`` onto a status.

        Two reads: ``compose ps -q <agent>`` resolves the container id (empty →
        :class:`~squadra.domain.SandboxAbsent`, i.e. never launched or torn
        down), then ``docker inspect <id>`` yields ``[0].State`` for
        :func:`status_from_inspect`.
        """
        ps = self._run_project(spec.project, "ps", "-q", spec.agent_service)
        container_id: str = ps.stdout.strip()
        if not container_id:
            return SandboxAbsent()
        inspected = self._run(["inspect", container_id], self._environ())
        return status_from_inspect(_first_state(inspected.stdout))

    def logs(self, spec: SandboxSpec) -> str:
        """Return ``compose logs <agent>`` stdout (the contained run's output)."""
        completed = self._run_project(spec.project, "logs", spec.agent_service)
        return completed.stdout

    def teardown(self, project: str) -> bool:
        """``compose -p <project> down -v``, no file; ``False`` on a leaked teardown."""
        completed = self._run_project(project, "down", "-v")
        return completed.returncode == 0

    def exec(self, spec: SandboxSpec, command: tuple[str, ...]) -> ExecResult:
        """Run ``command`` in the running agent container (``compose exec -T``)."""
        completed = self._run_project(spec.project, "exec", "-T", spec.agent_service, *command)
        return ExecResult(exit_code=completed.returncode, stdout=completed.stdout)


def _first_state(payload: str) -> object:
    """Extract ``[0].State`` from a ``docker inspect`` JSON array, or ``None``.

    ``docker inspect`` returns a one-element array; an empty/garbage payload (no
    such container, or a transient blank read) yields ``None`` →
    :class:`~squadra.domain.SandboxAbsent`, never a crash.
    """
    if not payload.strip():
        return None
    raw: object = json.loads(payload)
    if not isinstance(raw, list) or not raw:
        return None
    first: object = cast("list[object]", raw)[0]
    if not isinstance(first, dict):
        return None
    return cast("dict[str, object]", first).get("State")


# --- dry-run boundary ----------------------------------------------------------


def _log(message: str) -> None:
    """Emit one timestamped sandbox log line (matches the supervisor's format)."""
    stamp: str = datetime.now(UTC).isoformat(timespec="seconds")
    print(f"[{stamp}] sandbox: {message}")


class DryRunSandbox:
    """``SandboxAccess`` decorator that physically cannot mutate any sandbox.

    The exact write-blocking discipline of :class:`squadra.supervisor.ReadOnlyBoard`,
    applied to the sandbox seam: the reads (``inspect`` / ``logs``) delegate to the
    wrapped adapter, while the mutations (``launch`` / ``teardown`` / ``exec``) log
    the action a real tick WOULD have performed and do nothing — the call never
    reaches the wrapped adapter, so a dry-run tick cannot build, tear down, or exec
    into a container. ``launch`` / ``teardown`` report success and ``exec`` returns
    a benign empty result so the planning logic continues unperturbed (mirroring
    :class:`squadra.supervisor.DryRunLauncher`).
    """

    def __init__(self, inner: SandboxAccess) -> None:
        """Wrap ``inner``, passing its reads through and absorbing its mutations."""
        self._inner = inner

    def inspect(self, spec: SandboxSpec) -> SandboxStatus:
        """Pass the read through to the wrapped adapter."""
        return self._inner.inspect(spec)

    def logs(self, spec: SandboxSpec) -> str:
        """Pass the read through to the wrapped adapter."""
        return self._inner.logs(spec)

    def launch(self, spec: SandboxSpec) -> bool:
        """Absorb the mutation, logging the would-be sandbox launch."""
        _log(f"[dry-run] WOULD launch sandbox {spec.project} for #{spec.item_id}")
        return True

    def teardown(self, project: str) -> bool:
        """Absorb the mutation, logging the would-be teardown."""
        _log(f"[dry-run] WOULD tear down sandbox {project} (compose down -v)")
        return True

    def exec(self, spec: SandboxSpec, command: tuple[str, ...]) -> ExecResult:
        """Absorb the mutation, logging the would-be exec and returning an empty result."""
        _log(f"[dry-run] WOULD exec {list(command)} in sandbox {spec.project}")
        return ExecResult(exit_code=0, stdout="")
