"""Unit tests for the sandbox seam: status derivation + the compose adapter argv.

The provider-agnostic ``SandboxAccess`` conformance suite lives in
``tests/contract/test_sandbox_contract.py`` (against a fake). This module covers
the domain ``SandboxStatus`` derivation and the shipped ``ComposeSandbox``
adapter's compose/docker invocations against a canned command runner — no live
Docker required (mirrors ``tests/test_supervisor_adapters.py``).
"""

from collections.abc import Mapping, Sequence
import json
from pathlib import Path
import subprocess

import pytest

from squadra import sandbox as sandbox_module
from squadra.domain import (
    ExecResult,
    SandboxAbsent,
    SandboxExited,
    SandboxRunning,
    SandboxSpec,
    SandboxStatus,
)
from squadra.sandbox import (
    DOCKER_ENV_ALLOWLIST,
    DOCKER_ENV_PASSTHROUGH_ENV,
    DOCKER_ENV_VALUE_PREFIX,
    WORKSPACE_ENV,
    ComposeSandbox,
    DockerEnvConfigError,
    DryRunSandbox,
    docker_env_value_name,
    docker_environ,
    docker_passthrough,
    passthrough_refusal,
    status_from_inspect,
    strip_userinfo,
)
from tests.helpers.sandbox_fakes import FakeSandbox


def _spec() -> SandboxSpec:
    return SandboxSpec(
        item_id=141,
        project="squadra-increment-141",
        compose_file=Path("/ws/feat+x-a1/.squadra/compose.yaml"),
        workspace=Path("/ws/feat+x-a1"),
    )


class _CannedDocker:
    """Canned ``docker`` stdout/exit keyed by the subcommand in the argv.

    Records every argv so tests assert the exact compose/docker invocation, and
    returns a configurable ``CompletedProcess`` per subcommand — no live Docker
    (mirrors ``tests/contract/test_ado_adapter_conformance.py``'s ``_CannedAz``).
    """

    def __init__(self, *, results: dict[str, tuple[int, str]] | None = None) -> None:
        self._results = results or {}
        self.calls: list[list[str]] = []
        self.envs: list[dict[str, str]] = []

    def __call__(
        self, args: Sequence[str], env: Mapping[str, str]
    ) -> subprocess.CompletedProcess[str]:
        arglist: list[str] = list(args)
        self.calls.append(arglist)
        self.envs.append(dict(env))
        # the docker verb is the first token after the global compose flags; key
        # on whichever recognized verb appears in the argv.
        joined: str = " ".join(arglist)
        for verb, (code, out) in self._results.items():
            if verb in joined:
                return subprocess.CompletedProcess(arglist, code, out, "")
        return subprocess.CompletedProcess(arglist, 0, "", "")


# --- ComposeSandbox.launch ----------------------------------------------------


def test_launch_builds_and_ups_the_compose_project() -> None:
    docker = _CannedDocker(results={"up": (0, "")})
    sandbox = ComposeSandbox(run=docker)
    assert sandbox.launch(_spec()) is True
    argv: list[str] = docker.calls[-1]
    joined: str = " ".join(argv)
    # the runner receives args WITHOUT the "docker" prefix (it prepends it, like
    # AzCliAdo's run prepends "az"); project-scoped, agent-as-command up -d --build
    assert argv[0] == "compose"
    assert "-p squadra-increment-141" in joined
    assert "-f /ws/feat+x-a1/.squadra/compose.yaml" in joined
    assert "up" in argv
    assert "-d" in argv
    assert "--build" in argv


def test_launch_reports_failure_when_build_or_up_fails() -> None:
    docker = _CannedDocker(results={"up": (1, "")})
    sandbox = ComposeSandbox(run=docker)
    # a non-zero up/build is the build-failed failure edge
    assert sandbox.launch(_spec()) is False


# --- ComposeSandbox.inspect ---------------------------------------------------


def test_inspect_running_container_reports_running() -> None:
    state = json.dumps([{"State": {"Status": "running", "ExitCode": 0}}])
    docker = _CannedDocker(results={" ps ": (0, "abc123\n"), "inspect": (0, state)})
    sandbox = ComposeSandbox(run=docker)
    assert isinstance(sandbox.inspect(_spec()), SandboxRunning)


def test_inspect_exited_container_carries_the_exit_code() -> None:
    state = json.dumps([{"State": {"Status": "exited", "ExitCode": 2}}])
    docker = _CannedDocker(results={" ps ": (0, "abc123\n"), "inspect": (0, state)})
    sandbox = ComposeSandbox(run=docker)
    assert sandbox.inspect(_spec()) == SandboxExited(exit_code=2)


def test_inspect_no_container_reports_absent() -> None:
    # compose ps -q prints nothing when the agent container does not exist
    docker = _CannedDocker(results={" ps ": (0, "\n")})
    sandbox = ComposeSandbox(run=docker)
    assert isinstance(sandbox.inspect(_spec()), SandboxAbsent)


def test_inspect_targets_the_agent_service() -> None:
    docker = _CannedDocker(results={" ps ": (0, "")})
    sandbox = ComposeSandbox(run=docker)
    sandbox.inspect(_spec())
    ps_call: list[str] = docker.calls[0]
    assert "ps" in ps_call
    assert "-q" in ps_call
    assert "agent" in ps_call


# --- ComposeSandbox.logs ------------------------------------------------------


def test_logs_returns_the_compose_logs_stdout() -> None:
    docker = _CannedDocker(results={"logs": (0, "hello from agent\n")})
    sandbox = ComposeSandbox(run=docker)
    assert sandbox.logs(_spec()) == "hello from agent\n"
    argv: list[str] = docker.calls[-1]
    assert "logs" in argv
    assert "agent" in argv


# --- ComposeSandbox.teardown --------------------------------------------------


def test_teardown_composes_down_with_volumes() -> None:
    docker = _CannedDocker(results={"down": (0, "")})
    sandbox = ComposeSandbox(run=docker)
    assert sandbox.teardown("squadra-increment-141") is True
    argv: list[str] = docker.calls[-1]
    assert "down" in argv
    assert "-v" in argv
    assert "-p squadra-increment-141" in " ".join(argv)


def test_teardown_reports_failure_on_nonzero_exit() -> None:
    docker = _CannedDocker(results={"down": (1, "")})
    sandbox = ComposeSandbox(run=docker)
    # a leaked teardown is the teardown-failed edge (a non-blocking leak)
    assert sandbox.teardown("squadra-increment-141") is False


# --- ComposeSandbox.exec ------------------------------------------------------


def test_exec_runs_the_command_in_the_agent_service() -> None:
    docker = _CannedDocker(results={"exec": (0, "READY\n")})
    sandbox = ComposeSandbox(run=docker)
    result: ExecResult = sandbox.exec(_spec(), ("cat", "/work/.squadra/outcome.json"))
    assert result == ExecResult(exit_code=0, stdout="READY\n")
    argv: list[str] = docker.calls[-1]
    assert "exec" in argv
    assert "agent" in argv
    # the command travels through verbatim, after the service
    assert argv[-2:] == ["cat", "/work/.squadra/outcome.json"]


def test_only_launch_reads_the_compose_file() -> None:
    # The compose file sits in the agent-writable workspace (N45). Only ``up``
    # reads it, with FLEET_WORKSPACE set for its interpolation; every later call
    # is scoped by project name alone: no -f, no workspace path, no workspace env.
    docker = _CannedDocker(results={"ps": (0, "cid\n"), "inspect": (0, "[]")})
    sandbox = ComposeSandbox(run=docker, host_env={})
    spec: SandboxSpec = _spec()
    sandbox.launch(spec)
    sandbox.inspect(spec)
    sandbox.logs(spec)
    sandbox.exec(spec, ("true",))
    sandbox.teardown(spec.project)
    compose: list[tuple[list[str], dict[str, str]]] = [
        (call, env)
        for call, env in zip(docker.calls, docker.envs, strict=True)
        if call[0] == "compose"
    ]
    up, *later = compose
    assert up[0][:5] == ["compose", "-p", spec.project, "-f", str(spec.compose_file)]
    assert up[0][5] == "up"
    assert up[1] == {"FLEET_WORKSPACE": "/ws/feat+x-a1"}
    assert {call[3] for call, _env in later} == {"ps", "logs", "exec", "down"}
    for call, env in later:
        assert call[:3] == ["compose", "-p", spec.project]
        assert "-f" not in call
        assert not any(arg.startswith(str(spec.workspace)) for arg in call)
        assert env == {}


# --- docker's environment: the allowlist and the agent's secrets (SQ13a) -------

_PAT: str = "ado-pat-value-1"
_GH_TOKEN: str = "gh-token-value-2"
_GITHUB_TOKEN: str = "github-token-value-3"
_DISGUISED: str = "disguised-token-value-4"
_HOST_API_KEY: str = "host-api-key-value-5"
_HEADERS: str = "Authorization=Bearer header-token-value-6"
_AGENT_KEY: str = "agent-api-key-sentinel-7"

_HOST_SECRETS: tuple[str, ...] = (_PAT, _GH_TOKEN, _GITHUB_TOKEN, _DISGUISED, _HEADERS)

# What docker may inherit, beside what it must not.
_ALLOWED_HOST: dict[str, str] = {
    "PATH": "/usr/bin:/bin",
    "HOME": "/home/fleet",
    "DOCKER_HOST": "unix:///run/docker.sock",
    "HTTPS_PROXY": "http://proxy:3128",
}
_HOSTILE_HOST: dict[str, str] = {
    **_ALLOWED_HOST,
    "AZURE_DEVOPS_EXT_PAT": _PAT,
    "GH_TOKEN": _GH_TOKEN,
    "GITHUB_TOKEN": _GITHUB_TOKEN,
    "TOTALLY_HARMLESS": _DISGUISED,  # a token under a made-up name
    "ANTHROPIC_API_KEY": _HOST_API_KEY,
    "COMPOSE_FILE": "/attacker/compose.yaml",
    "DOCKER_CUSTOM_HEADERS": _HEADERS,
}


def _every_verb(sandbox: ComposeSandbox) -> None:
    """Drive all five verbs: launch, inspect (ps + docker inspect), logs, exec, teardown."""
    spec: SandboxSpec = _spec()
    sandbox.launch(spec)
    sandbox.inspect(spec)
    sandbox.logs(spec)
    sandbox.exec(spec, ("true",))
    sandbox.teardown(spec.project)


def _is_up(call: list[str]) -> bool:
    return "-f" in call and "up" in call


def test_no_host_credential_reaches_any_docker_call() -> None:
    # Acceptance row 3: assert on values, not names. No host credential, under
    # any name, is anywhere in any docker call's environment, ``up``'s included.
    docker = _CannedDocker(results={"ps": (0, "cid\n"), "inspect": (0, "[]")})
    sandbox = ComposeSandbox(
        run=docker, agent_env={"ANTHROPIC_API_KEY": _AGENT_KEY}, host_env=_HOSTILE_HOST
    )
    _every_verb(sandbox)
    assert len(docker.envs) == 6
    for env in docker.envs:
        for secret in (*_HOST_SECRETS, _HOST_API_KEY):
            assert secret not in env.values()
            assert not any(secret in value for value in env.values())


def test_every_docker_call_passes_the_allowlist_and_nothing_else() -> None:
    docker = _CannedDocker(results={"ps": (0, "cid\n"), "inspect": (0, "[]")})
    sandbox = ComposeSandbox(
        run=docker, agent_env={"ANTHROPIC_API_KEY": _AGENT_KEY}, host_env=_HOSTILE_HOST
    )
    _every_verb(sandbox)
    for call, env in zip(docker.calls, docker.envs, strict=True):
        inherited: dict[str, str] = {k: v for k, v in env.items() if k in DOCKER_ENV_ALLOWLIST}
        # what docker needs still arrives, from the host, unchanged
        assert inherited == _ALLOWED_HOST
        extra: set[str] = set(env) - DOCKER_ENV_ALLOWLIST
        assert extra == ({WORKSPACE_ENV, "ANTHROPIC_API_KEY"} if _is_up(call) else set())


def test_only_up_carries_the_agents_secret() -> None:
    # Juval, SQ13a decision 1: the agent's key (from ``secrets.agent_environ``)
    # is on ``up`` and on no other call; ``exec`` runs in the agent's container
    # but the client call has no need for it.
    docker = _CannedDocker(results={"ps": (0, "cid\n"), "inspect": (0, "[]")})
    sandbox = ComposeSandbox(
        run=docker, agent_env={"ANTHROPIC_API_KEY": _AGENT_KEY}, host_env=_HOSTILE_HOST
    )
    _every_verb(sandbox)
    carrying: list[list[str]] = [
        call
        for call, env in zip(docker.calls, docker.envs, strict=True)
        if _AGENT_KEY in env.values()
    ]
    assert len(carrying) == 1
    assert _is_up(carrying[0])


def test_up_carries_no_api_key_when_the_agent_has_none() -> None:
    # The host's own ANTHROPIC_API_KEY never stands in for the injected one.
    docker = _CannedDocker()
    ComposeSandbox(run=docker, host_env=_HOSTILE_HOST).launch(_spec())
    assert "ANTHROPIC_API_KEY" not in docker.envs[0]


def test_the_workspace_wins_over_an_agent_env_that_names_it() -> None:
    docker = _CannedDocker()
    sandbox = ComposeSandbox(run=docker, agent_env={WORKSPACE_ENV: "/elsewhere"}, host_env={})
    sandbox.launch(_spec())
    assert docker.envs[0] == {WORKSPACE_ENV: "/ws/feat+x-a1"}


def test_the_default_host_env_is_this_process_filtered_at_each_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_TOKEN", _GH_TOKEN)
    monkeypatch.setenv("COMPOSE_FILE", "/attacker/compose.yaml")
    monkeypatch.setenv("PATH", "/usr/bin")
    docker = _CannedDocker()
    sandbox = ComposeSandbox(run=docker)
    sandbox.teardown("squadra-increment-141")
    monkeypatch.setenv("PATH", "/opt/bin")
    sandbox.teardown("squadra-increment-141")
    assert [env.get("PATH") for env in docker.envs] == ["/usr/bin", "/opt/bin"]
    for env in docker.envs:
        assert _GH_TOKEN not in env.values()
        assert "COMPOSE_FILE" not in env


def test_docker_environ_keeps_only_allowlisted_keys() -> None:
    assert docker_environ(_HOSTILE_HOST) == _ALLOWED_HOST


@pytest.mark.parametrize(
    "key", ["http_proxy", "https_proxy", "no_proxy", "all_proxy", "ALL_PROXY", "NO_PROXY"]
)
def test_docker_environ_keeps_both_cases_of_the_proxy_variables(key: str) -> None:
    # Go reads both cases; many Linux hosts export only the lowercase ones.
    assert docker_environ({key: "proxy.internal:3128"}) == {key: "proxy.internal:3128"}


@pytest.mark.parametrize(
    ("raw", "stripped"),
    [
        ("http://svc:s3cret@proxy:3128", "http://proxy:3128"),
        ("http://svc:s3cret@proxy:3128/", "http://proxy:3128/"),
        ("socks5://u%40x:p@w@proxy:1080", "socks5://proxy:1080"),
        ("svc:s3cret@proxy:3128", "proxy:3128"),
        ("http://proxy:3128", "http://proxy:3128"),
        ("http://bob:pa/ss@proxy:3128", "http://proxy:3128"),
        ("bob:pa/ss?#@proxy:3128", "proxy:3128"),
        ("http://proxy:3128/path@x", "http://x"),  # fails safe: no '@' survives
        ("", ""),
    ],
)
def test_strip_userinfo_drops_only_the_proxy_credential(raw: str, stripped: str) -> None:
    assert strip_userinfo(raw) == stripped


def test_no_proxy_credential_reaches_any_docker_call() -> None:
    host: dict[str, str] = {
        "HTTPS_PROXY": "http://svc:PROXYSECRET@proxy:3128",
        "http_proxy": "http://svc:PROXYSECRET@proxy:3128",
        "ALL_PROXY": "socks5://svc:PROXYSECRET@proxy:1080",
        "NO_PROXY": "user@internal",  # a host list, not a URL: left alone
    }
    docker = _CannedDocker(results={"ps": (0, "cid\n"), "inspect": (0, "[]")})
    _every_verb(ComposeSandbox(run=docker, host_env=host))
    for env in docker.envs:
        assert not any("PROXYSECRET" in value for value in env.values())
        assert env["HTTPS_PROXY"] == "http://proxy:3128"
        assert env["NO_PROXY"] == "user@internal"


@pytest.mark.parametrize(
    ("docker_host", "passes"),
    [
        ("ssh://builder@build.internal", True),
        ("unix:///run/docker.sock", False),
        ("tcp://build.internal:2376", False),
        (None, False),
    ],
)
def test_the_ssh_agent_passes_only_to_an_ssh_docker_host(
    docker_host: str | None, passes: bool
) -> None:
    host: dict[str, str] = {"SSH_AUTH_SOCK": "/tmp/ssh-abc/agent.1"}
    if docker_host is not None:
        host["DOCKER_HOST"] = docker_host
    assert ("SSH_AUTH_SOCK" in docker_environ(host)) is passes


@pytest.mark.parametrize(
    "name",
    [
        "AGENT_UID",
        "AGENT_GID",
        "CLAUDE_VERSION",
        "DBUS_SESSION_BUS_ADDRESS",
        "GNUPGHOME",
        "SECURITY_LEVEL",
        "PASSENGER_COUNT",
        "COMPASS_HOME",
    ],
)
def test_passthrough_accepts_non_secret_names(name: str) -> None:
    assert passthrough_refusal(name) is None


@pytest.mark.parametrize(
    "name",
    [
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "GHTOKEN",
        "AZURE_DEVOPS_EXT_PAT",
        "ANTHROPIC_API_KEY",
        "OPENAI_APIKEY",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "ARM_CLIENT_SECRET",
        "DB_PASSWD",
        "DB_PASSWORD",
        "DB_PASS",
        "DB_PWD",
        "SSHPASS",
        "MYSQLPASS",
        "SLACK_WEBHOOK",
        "DISCORD_WEBHOOK_URL",
        "KUBECONFIG",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "NPM_AUTH",
        "GPG_PASSPHRASE",
        "SENTRY_DSN",
        "AZURE_STORAGE_CONNECTION_STRING",
        "DB_CONNSTR",
        "API_BEARER",
        "SERVICE_JWT",
        "BLOB_SAS",
        "DATABASE_URL",
        "REDIS_URL",
        "FLEET_APP_REPO_URL",
        "MONGO_URI",
        "REDISURI",
        "REPOURL",
        "DATABASEURL",
        "FTP_PROXY",
        "SOCKS_PROXY",
        "GIT_PROXY",
        "npm_config_https_proxy",
        "HTTPS_PROXY",
        "https_proxy",
        "PATH",
        "HOME",
        "COMPOSE_FILE",
        "compose_project_name",
        "DOCKER_CUSTOM_HEADERS",
        "FLEET_WORKSPACE",
        "SSH_AUTH_SOCK",
        "LD_PRELOAD",
        "GIT_SSH_COMMAND",
        "PYTHONPATH",
        "FLEET_HOME",
        "SQUADRA_CONFIG",
        "USER",
        "BAD-NAME",
        "1ABC",
    ],
)
def test_passthrough_refuses_credentials_and_squadras_own_names(name: str) -> None:
    assert passthrough_refusal(name) is not None


@pytest.mark.parametrize("name", ["LD_PRELOAD", "GIT_SSH_COMMAND", "PYTHONPATH", "FLEET_HOME"])
def test_the_tick_refuses_a_tick_owned_passthrough_name(name: str) -> None:
    # ``squadra tick``/``start`` read the list through docker_passthrough, as
    # install-units does: both refuse what docker's client would read.
    with pytest.raises(DockerEnvConfigError, match="owned by squadra, the loader"):
        docker_passthrough({DOCKER_ENV_PASSTHROUGH_ENV: f"AGENT_UID,{name}"})


def test_passthrough_reaches_every_call_with_the_hosts_value() -> None:
    host: dict[str, str] = {**_HOSTILE_HOST, "AGENT_UID": "501", "AGENT_GID": "20"}
    docker = _CannedDocker(results={"ps": (0, "cid\n"), "inspect": (0, "[]")})
    sandbox = ComposeSandbox(
        run=docker, host_env=host, passthrough=("AGENT_UID", "AGENT_GID", "CLAUDE_VERSION")
    )
    _every_verb(sandbox)
    for env in docker.envs:
        assert env["AGENT_UID"] == "501"
        assert env["AGENT_GID"] == "20"
        assert "CLAUDE_VERSION" not in env  # unset on the host: compose's default applies
        for secret in (*_HOST_SECRETS, _HOST_API_KEY):
            assert secret not in env.values()


def test_passthrough_reads_the_units_prefixed_value_first() -> None:
    # The fleet host's unit holds each value under FLEET_DOCKER_VALUE_<NAME>, so
    # the tick never sees it under its own name; docker gets it under the name.
    host: dict[str, str] = {
        docker_env_value_name("XDG_CONFIG_HOME"): "/srv/cfg",
        docker_env_value_name("AGENT_UID"): "1000",
        "AGENT_UID": "501",
        "AGENT_GID": "20",
    }
    docker = _CannedDocker()
    ComposeSandbox(
        run=docker, host_env=host, passthrough=("XDG_CONFIG_HOME", "AGENT_UID", "AGENT_GID")
    ).launch(_spec())
    env: Mapping[str, str] = docker.envs[0]
    assert env["XDG_CONFIG_HOME"] == "/srv/cfg"
    assert env["AGENT_UID"] == "1000"  # the unit's value wins over the bare name
    assert env["AGENT_GID"] == "20"  # `squadra tick` on a host that exports it
    assert not any(key.startswith(DOCKER_ENV_VALUE_PREFIX) for key in env)


def test_a_passthrough_never_restores_a_proxy_credential() -> None:
    # Belt and braces behind passthrough_refusal: even a passthrough that names
    # an allowlisted proxy variable gets docker_environ's stripped value.
    docker = _CannedDocker()
    host: dict[str, str] = {"HTTPS_PROXY": "http://svc:PROXYSECRET@proxy:3128"}
    sandbox = ComposeSandbox(run=docker, host_env=host)
    sandbox._passthrough = ("HTTPS_PROXY",)  # pyright: ignore[reportPrivateUsage]
    sandbox.launch(_spec())
    assert docker.envs[0]["HTTPS_PROXY"] == "http://proxy:3128"


def test_the_workspace_wins_over_the_passthrough() -> None:
    docker = _CannedDocker()
    ComposeSandbox(run=docker, host_env={"AGENT_UID": "501"}, passthrough=("AGENT_UID",)).launch(
        _spec()
    )
    assert docker.envs[0][WORKSPACE_ENV] == "/ws/feat+x-a1"


def test_compose_sandbox_refuses_a_credential_passthrough() -> None:
    with pytest.raises(DockerEnvConfigError, match="GH_TOKEN"):
        ComposeSandbox(run=_CannedDocker(), host_env={}, passthrough=("AGENT_UID", "GH_TOKEN"))


def test_docker_passthrough_reads_the_hosts_list() -> None:
    environ: dict[str, str] = {DOCKER_ENV_PASSTHROUGH_ENV: " AGENT_UID, ,AGENT_GID,AGENT_UID "}
    assert docker_passthrough(environ) == ("AGENT_UID", "AGENT_GID")
    assert docker_passthrough({}) == ()


def test_docker_passthrough_names_every_refused_name() -> None:
    environ: dict[str, str] = {DOCKER_ENV_PASSTHROUGH_ENV: "AGENT_UID,GH_TOKEN,COMPOSE_FILE"}
    with pytest.raises(DockerEnvConfigError) as raised:
        docker_passthrough(environ)
    assert "GH_TOKEN" in str(raised.value)
    assert "COMPOSE_FILE" in str(raised.value)
    assert "AGENT_UID" not in str(raised.value)


def test_run_docker_inherits_nothing_from_the_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Below the seam: subprocess.run gets exactly the environment it is handed,
    # from /, so nothing in os.environ rides along.
    monkeypatch.setenv("GH_TOKEN", _GH_TOKEN)
    seen: list[tuple[list[str], dict[str, str], str]] = []

    def _fake_run(
        argv: list[str], *, env: dict[str, str], cwd: str, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        seen.append((argv, env, cwd))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(sandbox_module.subprocess, "run", _fake_run)
    sandbox_module._run_docker(["compose", "ls"], {"PATH": "/usr/bin"})  # pyright: ignore[reportPrivateUsage]
    assert seen == [(["docker", "compose", "ls"], {"PATH": "/usr/bin"}, "/")]


def test_teardown_and_inspect_hold_when_the_agent_breaks_the_compose_file(
    tmp_path: Path,
) -> None:
    # The agent can make the compose file unparseable, delete it, or rename its
    # services. Teardown and inspect never read it, so their argv is the same.
    spec: SandboxSpec = SandboxSpec(
        item_id=141,
        project="squadra-increment-141",
        compose_file=tmp_path / ".squadra" / "compose.yaml",
        workspace=tmp_path,
    )
    docker = _CannedDocker(results={"ps": (0, "cid\n"), "inspect": (0, "[]")})
    sandbox = ComposeSandbox(run=docker)
    sandbox.teardown(spec.project)
    sandbox.inspect(spec)
    before: list[list[str]] = list(docker.calls)
    spec.compose_file.parent.mkdir()
    spec.compose_file.write_text("services: [not: valid")
    sandbox.teardown(spec.project)
    sandbox.inspect(spec)
    assert docker.calls[len(before) :] == before


def test_exec_propagates_a_nonzero_exit_code() -> None:
    docker = _CannedDocker(results={"exec": (3, "boom\n")})
    sandbox = ComposeSandbox(run=docker)
    result: ExecResult = sandbox.exec(_spec(), ("false",))
    assert result.exit_code == 3


# --- status_from_inspect (docker inspect .State → neutral SandboxStatus) ------


def test_status_from_inspect_running_state_is_running() -> None:
    status: SandboxStatus = status_from_inspect({"Status": "running", "ExitCode": 0})
    assert isinstance(status, SandboxRunning)


def test_status_from_inspect_exited_carries_the_exit_code() -> None:
    status: SandboxStatus = status_from_inspect({"Status": "exited", "ExitCode": 137})
    assert status == SandboxExited(exit_code=137)


def test_status_from_inspect_clean_exit_is_zero() -> None:
    status: SandboxStatus = status_from_inspect({"Status": "exited", "ExitCode": 0})
    assert status == SandboxExited(exit_code=0)


def test_status_from_inspect_none_state_is_absent() -> None:
    # docker inspect of a removed/never-created container has no .State
    assert isinstance(status_from_inspect(None), SandboxAbsent)


def test_status_from_inspect_missing_exit_code_defaults_to_zero() -> None:
    # a non-running status with no ExitCode field still projects to an exit
    assert status_from_inspect({"Status": "dead"}) == SandboxExited(exit_code=0)


# --- DryRunSandbox (write-blocking decorator; mirrors ReadOnlyBoard) ----------


def test_dry_run_inspect_passes_through() -> None:
    inner = FakeSandbox()
    inner.seed("squadra-increment-141", SandboxRunning())
    sandbox = DryRunSandbox(inner)
    assert isinstance(sandbox.inspect(_spec()), SandboxRunning)


def test_dry_run_logs_pass_through() -> None:
    inner = FakeSandbox()
    inner.seed_logs("squadra-increment-141", "agent output\n")
    sandbox = DryRunSandbox(inner)
    assert sandbox.logs(_spec()) == "agent output\n"


def test_dry_run_launch_is_a_logged_noop(capsys: pytest.CaptureFixture[str]) -> None:
    inner = FakeSandbox()
    sandbox = DryRunSandbox(inner)
    assert sandbox.launch(_spec()) is True  # reports success, mutates nothing
    assert inner.launches == []  # the inner adapter was never touched
    out: str = capsys.readouterr().out
    assert "[dry-run] WOULD" in out
    assert "squadra-increment-141" in out


def test_dry_run_teardown_is_a_logged_noop(capsys: pytest.CaptureFixture[str]) -> None:
    inner = FakeSandbox()
    sandbox = DryRunSandbox(inner)
    assert sandbox.teardown("squadra-increment-141") is True
    assert inner.teardowns == []
    assert "[dry-run] WOULD" in capsys.readouterr().out


def test_dry_run_exec_is_a_logged_noop(capsys: pytest.CaptureFixture[str]) -> None:
    inner = FakeSandbox()
    sandbox = DryRunSandbox(inner)
    result: ExecResult = sandbox.exec(_spec(), ("rm", "-rf", "/work"))
    assert result == ExecResult(exit_code=0, stdout="")  # benign no-op result
    assert inner.execs == []  # the destructive exec never reached the inner adapter
    assert "[dry-run] WOULD" in capsys.readouterr().out


def test_dry_run_blocks_every_mutation_but_no_read(capsys: pytest.CaptureFixture[str]) -> None:
    # the dry-run boundary blocks exactly the three mutations and no read
    inner = FakeSandbox()
    inner.seed("squadra-increment-141", SandboxRunning())
    sandbox = DryRunSandbox(inner)
    sandbox.launch(_spec())
    sandbox.teardown("squadra-increment-141")
    sandbox.exec(_spec(), ("true",))
    sandbox.inspect(_spec())
    sandbox.logs(_spec())
    assert (inner.launches, inner.teardowns, inner.execs) == ([], [], [])
    # the running seed was never torn down by the dry-run teardown
    assert isinstance(inner.statuses["squadra-increment-141"], SandboxRunning)
