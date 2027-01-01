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
import re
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
# carry a credential. The proxy variables come in both cases, since Go reads
# both and many Linux hosts set only the lowercase ones; their userinfo is
# stripped (:func:`docker_environ`). The agent's own secrets reach ``up`` only,
# injected as ``agent_env`` (ADR-0002 §11), never through this list.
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
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    }
)

# The proxy variables whose values are URLs that may carry ``user:pass@``.
_PROXY_URL_KEYS: Final[frozenset[str]] = frozenset(
    {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"}
)

# The ssh agent's socket passes only when ``DOCKER_HOST`` is an ``ssh://`` host,
# the one case the docker client needs it: anywhere else a compose file could
# bind ``${SSH_AUTH_SOCK}`` and hand the agent the host's keys. A docker context
# that reaches its daemon over ssh needs ``DOCKER_HOST=ssh://…`` set explicitly.
SSH_AUTH_SOCK_ENV: Final[str] = "SSH_AUTH_SOCK"
_SSH_DOCKER_HOST: Final[str] = "ssh://"

# The host's names for further non-secret variables docker calls may inherit,
# comma-separated: a consumer's compose interpolation (gswa-backend's
# ``AGENT_UID``, ``AGENT_GID``, ``CLAUDE_VERSION``) or a credential helper's
# (``DBUS_SESSION_BUS_ADDRESS``, ``GNUPGHOME``). An environment variable on the
# host, not a ``squadra.toml`` key: that file lives in the repository agents
# write (SQ13 (f)). :func:`passthrough_refusal` refuses names that look like a
# credential, a heuristic over the name, not a guarantee about the value.
DOCKER_ENV_PASSTHROUGH_ENV: Final[str] = "FLEET_DOCKER_ENV_PASSTHROUGH"

# Where the fleet host's unit puts a passthrough name's value: under this prefix,
# never under the name itself. The unit's environment is the whole tick's, so a
# value under its own name would reach the tick's git, az, gh and python too
# (``XDG_CONFIG_HOME``, ``AZURE_CONFIG_DIR``, ``SSL_CERT_FILE``, ``BASH_ENV``…),
# and no denylist names them all. Under the prefix nothing but
# :class:`ComposeSandbox` reads it, and docker gets it under the name.
DOCKER_ENV_VALUE_PREFIX: Final[str] = "FLEET_DOCKER_VALUE_"

_ENV_NAME: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# Whole ``_``-separated words that mark a credential, and fragments that mark
# one anywhere in the name (``GHTOKEN``, ``DB_PASSWD``). A URL-valued name
# counts too: ``DATABASE_URL``, ``REPOURL``, ``MONGO_URI`` and any proxy
# (``FTP_PROXY``, ``SOCKS_PROXY``, ``npm_config_https_proxy``) commonly carry a
# password or token in their userinfo, and only the allowlist's proxy URLs pass
# through :func:`strip_userinfo`. ``URL`` and ``PROXY`` match anywhere in the
# name; ``URI`` only as a word or at the end (``REDISURI``), since as a fragment
# it would refuse ``SECURITY_*``. ``PASS`` is likewise a word or the end
# (``SSHPASS``, ``MYSQLPASS``), never a fragment (``PASSENGER``, ``COMPASS_*``);
# ``WEBHOOK`` URLs carry their token in the path, and ``KUBECONFIG`` names a
# file of cluster credentials.
_CREDENTIAL_WORDS: Final[frozenset[str]] = frozenset(
    {
        "AUTH",
        "BEARER",
        "COOKIE",
        "CREDS",
        "DSN",
        "JWT",
        "KEY",
        "KEYS",
        "PASS",
        "PAT",
        "PRIVATE",
        "PWD",
        "SAS",
        "SECRET",
        "SECRETS",
        "SIGNATURE",
        "TOKEN",
        "TOKENS",
        "URI",
        "URIS",
    }
)
_CREDENTIAL_FRAGMENTS: Final[tuple[str, ...]] = (
    "APIKEY",
    "CONNECTION_STRING",
    "CONNSTR",
    "CREDENTIAL",
    "PASSPHRASE",
    "PASSW",
    "KUBECONFIG",
    "PROXY",
    "SECRET",
    "TOKEN",
    "URL",
    "WEBHOOK",
)
_CREDENTIAL_SUFFIXES: Final[tuple[str, ...]] = ("PASS", "URI", "URIS")

# Names squadra, the loader, the interpreter, git or systemd own. Refused on
# every path that reads FLEET_DOCKER_ENV_PASSTHROUGH (``squadra tick``,
# ``start`` and ``install-units`` alike): docker's client and compose's builds
# would read them (``LD_PRELOAD``, ``GIT_SSH_COMMAND``, ``PYTHONPATH``). On the
# fleet host a value sits under :func:`docker_env_value_name`, so the tick
# itself never sees it; there this is defence in depth.
_TICK_OWNED_PREFIXES: Final[tuple[str, ...]] = ("FLEET_", "SQUADRA_", "LD_", "PYTHON", "GIT_")
_TICK_OWNED_NAMES: Final[frozenset[str]] = frozenset(
    {"USER", "LOGNAME", "SHELL", "INVOCATION_ID", "JOURNAL_STREAM", "TERM", "LANG"}
)


class DockerEnvConfigError(ValueError):
    """``FLEET_DOCKER_ENV_PASSTHROUGH`` names a variable docker may not inherit."""


# Every docker call runs from the filesystem root. Without ``-f``, compose looks
# for a compose file in the working directory and its parents; ``/`` has none,
# so a project-scoped call can't pick up ``FLEET_HOME``'s. With ``-f`` (``up``),
# relative paths resolve against the compose file's directory, not the cwd.
_DOCKER_CWD: Final[str] = "/"


def strip_userinfo(url: str) -> str:
    """Return a proxy URL without its ``user:pass@``; any other value unchanged.

    Handles a bare ``host:port`` as well as ``scheme://``. Docker's client
    reaches a remote daemon through the proxy; an authenticating proxy needs
    its credential in docker's own configuration, never in this environment,
    which a compose file can interpolate.

    Everything up to the last ``@`` goes, not just up to the first ``/``: a
    password may hold an unencoded ``/`` (``bob:pa/ss@proxy``), and an ``@`` in
    a proxy URL's path is too rare to keep at that risk. No ``@`` survives.
    """
    scheme, sep, rest = url.partition("://")
    if not sep:
        scheme, rest = "", url
    _, at, host = rest.rpartition("@")
    if not at:
        return url
    return f"{scheme}{sep}{host}"


def docker_environ(host: Mapping[str, str]) -> dict[str, str]:
    """Return the part of ``host`` the docker client may inherit.

    The allowlist's keys, proxy URLs without userinfo, and ``SSH_AUTH_SOCK``
    only when ``DOCKER_HOST`` is an ``ssh://`` host.
    """
    environ: dict[str, str] = {
        key: strip_userinfo(value) if key in _PROXY_URL_KEYS else value
        for key, value in host.items()
        if key in DOCKER_ENV_ALLOWLIST
    }
    sock: str | None = host.get(SSH_AUTH_SOCK_ENV)
    if sock is not None and host.get("DOCKER_HOST", "").startswith(_SSH_DOCKER_HOST):
        environ[SSH_AUTH_SOCK_ENV] = sock
    return environ


def tick_owned_refusal(name: str) -> str | None:
    """Why ``name`` is squadra's, the loader's, the interpreter's, git's or systemd's, or ``None``."""
    upper: str = name.upper()
    if upper.startswith(_TICK_OWNED_PREFIXES) or upper in _TICK_OWNED_NAMES:
        return (
            f"{name!r} is owned by squadra, the loader, the interpreter, git or systemd; "
            "docker's client and compose's builds would read it, so it is never passed through"
        )
    return None


def passthrough_refusal(name: str) -> str | None:
    """Why ``name`` may not pass through to docker, or ``None`` if it may.

    Refused: a malformed name; ``COMPOSE_*`` (a project-scoped call must not
    find a compose file) and ``DOCKER_*`` (the allowlist owns docker's own,
    and ``DOCKER_CUSTOM_HEADERS`` stays out); ``FLEET_WORKSPACE`` (``up`` sets
    it); ``SSH_AUTH_SOCK`` and the allowlist's own names (:func:`docker_environ`
    owns them, and a passthrough would carry a proxy URL's userinfo past
    :func:`strip_userinfo`); a name the tick owns (:func:`tick_owned_refusal`);
    and any name that looks like a credential.
    """
    if not _ENV_NAME.match(name):
        return f"{name!r} is not an environment variable name"
    upper: str = name.upper()
    if upper.startswith(("COMPOSE_", "DOCKER_")):
        return f"{name!r}: COMPOSE_* and DOCKER_* variables are never passed through"
    if upper in (WORKSPACE_ENV, SSH_AUTH_SOCK_ENV):
        return f"{name!r} is set by squadra, never passed through"
    if name in DOCKER_ENV_ALLOWLIST or upper in DOCKER_ENV_ALLOWLIST:
        return f"{name!r} is on docker's allowlist already, never passed through"
    words: set[str] = set(upper.split("_"))
    if (
        words & _CREDENTIAL_WORDS
        or any(part in upper for part in _CREDENTIAL_FRAGMENTS)
        or upper.endswith(_CREDENTIAL_SUFFIXES)
    ):
        return f"{name!r} looks like a credential, or a URL that can carry one; docker never inherits one"
    return tick_owned_refusal(name)


def docker_passthrough(environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Read ``FLEET_DOCKER_ENV_PASSTHROUGH``: the extra names docker calls may inherit.

    Raises :class:`DockerEnvConfigError` naming every refused name, never a
    part of the list. The supervisor then passes no names at all and refuses
    claims; the non-claim decisions still run (N58).
    """
    env: Mapping[str, str] = os.environ if environ is None else environ
    raw: str = env.get(DOCKER_ENV_PASSTHROUGH_ENV, "")
    names: tuple[str, ...] = tuple(
        dict.fromkeys(part.strip() for part in raw.split(",") if part.strip())
    )
    refusals: list[str] = [
        refusal for refusal in map(passthrough_refusal, names) if refusal is not None
    ]
    if refusals:
        raise DockerEnvConfigError(f"{DOCKER_ENV_PASSTHROUGH_ENV}: " + "; ".join(refusals))
    return names


def docker_env_value_name(name: str) -> str:
    """Return the variable the fleet host's unit holds passthrough ``name``'s value in."""
    return f"{DOCKER_ENV_VALUE_PREFIX}{name}"


def passthrough_values(host: Mapping[str, str], names: Sequence[str]) -> dict[str, str]:
    """Return each passthrough name's value for docker, keyed by the name itself.

    The prefixed variable (:func:`docker_env_value_name`, the fleet host's unit)
    wins; else the host's variable of that name (``squadra tick`` on a host
    that exports it); a name with neither is left out.
    """
    values: dict[str, str] = {}
    for name in names:
        value: str | None = host.get(docker_env_value_name(name), host.get(name))
        if value is not None:
            values[name] = value
    return values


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

    Every call's environment is :func:`docker_environ` of the host's, plus the
    host's values for the ``passthrough`` names (:func:`docker_passthrough`,
    checked by :func:`passthrough_refusal`; read by :func:`passthrough_values`,
    so the fleet host's unit can hold them under a prefix). ``up`` alone adds
    ``FLEET_WORKSPACE`` and ``agent_env``, the secrets the agent may see
    (``secrets.agent_environ``, ADR-0002 §11), so a consumer's compose file can
    interpolate those and nothing else the host holds.
    """

    def __init__(
        self,
        run: DockerRun = _run_docker,
        *,
        agent_env: Mapping[str, str] | None = None,
        host_env: Mapping[str, str] | None = None,
        passthrough: Sequence[str] = (),
    ) -> None:
        """Wire the adapter to its docker runner, the agent's secrets and the host env.

        ``host_env`` defaults to this process's environment, read at each call;
        only its allowlisted keys pass (:func:`docker_environ`), and the
        ``passthrough`` names. A refused passthrough name raises
        :class:`DockerEnvConfigError`.
        """
        refusals: list[str] = [
            refusal for refusal in map(passthrough_refusal, passthrough) if refusal is not None
        ]
        if refusals:
            raise DockerEnvConfigError("; ".join(refusals))
        self._run = run
        self._agent_env: dict[str, str] = dict(agent_env or {})
        self._host_env = host_env
        self._passthrough: tuple[str, ...] = tuple(passthrough)

    def _environ(self, launch: Mapping[str, str] | None = None) -> dict[str, str]:
        """Return one docker call's whole environment; ``launch`` is ``up``'s additions."""
        host: Mapping[str, str] = os.environ if self._host_env is None else self._host_env
        passed: dict[str, str] = passthrough_values(host, self._passthrough)
        # The allowlist's values win: a passthrough never undoes their stripping.
        return {**passed, **docker_environ(host), **(launch or {})}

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
