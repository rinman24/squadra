"""Unit tests for the unified ``squadra`` CLI (ADR-0001 decision 3).

These tests stub every outward effect — ``status.main``, ``resolve_script``,
and the lazily-imported ``supervisor`` — so no real tmux / az / claude /
supervisor ever runs. They also assert the one structural invariant the
mid-migration state demands: importing :mod:`squadra.cli` must NOT import
``squadra.supervisor`` (the tick handler imports it lazily).
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
import subprocess
import sys
import tomllib
from typing import cast

import pytest

from squadra import cli
import squadra.board as board_module
from squadra.config import SquadraConfig
import squadra.repo as repo_module
import squadra.secrets as secrets_module
import squadra.supervisor as real_supervisor


def test_importing_cli_does_not_import_supervisor() -> None:
    # The supervisor is mid-migration; cli.py must import it lazily (in the tick
    # handler) so importing cli — for collection, `squadra init`, or
    # `squadra increment` — never drags the supervisor in. Checked in a clean
    # subprocess so an unrelated test's import cannot mask a regression.
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import squadra.cli, sys; "
            "assert 'squadra.supervisor' not in sys.modules, 'cli imported supervisor'",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_init_writes_squadra_toml_and_skill_templates(tmp_path: Path) -> None:
    rc: int = cli.main(["init", "--fleet-home", str(tmp_path)])
    assert rc == 0
    config_path: Path = tmp_path / "squadra.toml"
    assert config_path.is_file()
    # init delegates to squadra.scaffold, which also drops the consumer-owned
    # runner/cleanup skill templates alongside the config.
    assert (tmp_path / "runner-skill.md").is_file()
    assert (tmp_path / "cleanup-skill.md").is_file()

    parsed: dict[str, object] = tomllib.loads(config_path.read_text(encoding="utf-8"))
    fleet: dict[str, object] = _table(parsed, "fleet")
    board: dict[str, object] = _table(parsed, "board")
    pipeline: dict[str, object] = _table(parsed, "pipeline")

    assert fleet == {"name": ""}  # unnamed until the operator names the fleet (N34)
    assert set(board) >= {
        "provider",
        "base_branch",
        "claim_scope",
        "parent_scope_ids",
    }
    assert "tag_prefix" not in board  # defaults from [fleet] name, so left commented
    assert board["provider"] == "ado"
    assert board["claim_scope"] == ""  # undeclared until the operator chooses
    assert set(pipeline) >= {
        "branch_template",
        "runner_skill",
        "tdd_skill",
        "qa_skill",
        "cleanup_skill",
    }
    # Workspaces default to <FLEET_HOME>.workspaces: neither key is written, so a
    # scaffolded toml loads (a written worktree_dir would be refused).
    assert "worktree_dir" not in pipeline
    assert "workspace_dir" not in pipeline
    assert "<FLEET_HOME>.workspaces" in (tmp_path / "squadra.toml").read_text(encoding="utf-8")


def test_init_provider_flag_lands_in_toml(tmp_path: Path) -> None:
    cli.main(["init", "--fleet-home", str(tmp_path), "--provider", "github"])
    parsed: dict[str, object] = tomllib.loads(
        (tmp_path / "squadra.toml").read_text(encoding="utf-8")
    )
    assert _table(parsed, "board")["provider"] == "github"


def test_init_skips_existing_without_force(tmp_path: Path) -> None:
    config_path: Path = tmp_path / "squadra.toml"
    config_path.write_text("# pre-existing\n", encoding="utf-8")

    # Skipping an existing file is re-runnable, not an error (the scaffolder's
    # contract): rc is 0 and the original content is left untouched.
    rc: int = cli.main(["init", "--fleet-home", str(tmp_path)])
    assert rc == 0
    assert config_path.read_text(encoding="utf-8") == "# pre-existing\n"


def test_init_force_overwrites(tmp_path: Path) -> None:
    config_path: Path = tmp_path / "squadra.toml"
    config_path.write_text("# pre-existing\n", encoding="utf-8")

    rc: int = cli.main(["init", "--fleet-home", str(tmp_path), "--force"])
    assert rc == 0
    assert "[board]" in config_path.read_text(encoding="utf-8")


def _declare_scope(fleet_home: Path) -> None:
    """Fill in the scaffold's empty ``claim_scope`` and ``[fleet] name``, as an operator would."""
    config_path: Path = fleet_home / "squadra.toml"
    text: str = config_path.read_text(encoding="utf-8")
    config_path.write_text(
        text.replace('claim_scope = ""', 'claim_scope = "whole-board"', 1).replace(
            'name = ""', 'name = "test-fleet"', 1
        ),
        encoding="utf-8",
    )


def test_init_check_fails_until_claim_scope_is_declared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    validated: list[bool] = []

    class _OkBoard:
        def validate_config(self) -> None:
            validated.append(True)

    def _build(_config: object) -> _OkBoard:
        return _OkBoard()

    monkeypatch.setattr(board_module, "build_board", _build)

    rc: int = cli.main(["init", "--fleet-home", str(tmp_path), "--check"])
    assert rc == 1
    err: str = capsys.readouterr().err
    assert "claim_scope" in err
    assert '"parents"' in err
    assert '"whole-board"' in err
    assert validated == []  # the board is never reached without a declared scope


def test_init_check_validates_against_board(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Stub the board seam so --check runs without a live az CLI.
    validated: list[bool] = []

    class _OkBoard:
        def validate_config(self) -> None:
            validated.append(True)

    def _build(_config: object) -> _OkBoard:
        return _OkBoard()

    monkeypatch.setattr(board_module, "build_board", _build)
    cli.main(["init", "--fleet-home", str(tmp_path)])
    _declare_scope(tmp_path)

    rc: int = cli.main(["init", "--fleet-home", str(tmp_path), "--check"])
    assert rc == 0
    assert validated == [True]


def test_init_check_reports_validation_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class _BadBoard:
        def validate_config(self) -> None:
            raise board_module.BoardValidationError("state 'Doing' not found")

    def _build(_config: object) -> _BadBoard:
        return _BadBoard()

    monkeypatch.setattr(board_module, "build_board", _build)
    cli.main(["init", "--fleet-home", str(tmp_path)])
    _declare_scope(tmp_path)

    rc: int = cli.main(["init", "--fleet-home", str(tmp_path), "--check"])
    assert rc != 0
    assert "not found" in capsys.readouterr().err


def _check_resolves_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, toml_provider: str, check_argv: list[str]
) -> list[str]:
    """Scaffold a ``toml_provider`` config, run ``init --check`` with ``check_argv``.

    Returns the providers the board seam was built with (stubbed, no live board).
    """
    built: list[str] = []

    class _OkBoard:
        def validate_config(self) -> None:
            pass

    def _build(config: SquadraConfig) -> _OkBoard:
        built.append(config.provider)
        return _OkBoard()

    monkeypatch.setattr(board_module, "build_board", _build)
    cli.main(["init", "--fleet-home", str(tmp_path), "--provider", toml_provider])
    _declare_scope(tmp_path)

    rc: int = cli.main(["init", "--fleet-home", str(tmp_path), "--check", *check_argv])
    assert rc == 0
    return built


def test_init_check_uses_the_toml_provider_without_a_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # DB5's finding: `--provider` defaulted to "ado" at the flag layer, so a
    # github squadra.toml was validated as ADO until `--provider github` was passed.
    monkeypatch.delenv("FLEET_PROVIDER", raising=False)
    assert _check_resolves_provider(tmp_path, monkeypatch, "github", []) == ["github"]


def test_init_check_env_provider_beats_the_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLEET_PROVIDER", "fake")
    assert _check_resolves_provider(tmp_path, monkeypatch, "github", []) == ["fake"]


def test_init_check_provider_flag_beats_env_and_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLEET_PROVIDER", "fake")
    built: list[str] = _check_resolves_provider(
        tmp_path, monkeypatch, "github", ["--provider", "ado"]
    )
    assert built == ["ado"]


def test_increment_show_delegates_to_status_main(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[Sequence[str] | None] = []

    def _fake_status_main(argv: Sequence[str] | None = None) -> int:
        recorded.append(argv)
        return 0

    monkeypatch.setattr(cli.status, "main", _fake_status_main)

    rc: int = cli.main(["increment", "show", "--issue-id", "5", "--fleet-root", "/tmp/x"])
    assert rc == 0
    assert recorded == [["show", "--issue-id", "5", "--fleet-root", "/tmp/x"]]


def test_increment_without_subcommand_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[Sequence[str] | None] = []

    def _fake_status_main(argv: Sequence[str] | None = None) -> int:
        called.append(argv)
        return 0

    monkeypatch.setattr(cli.status, "main", _fake_status_main)

    rc: int = cli.main(["increment"])
    assert rc != 0
    assert called == []


def test_tick_delegates_to_supervisor_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    # ``from squadra import supervisor`` binds the already-imported submodule
    # attribute, so stub ``supervisor.main`` on the real module rather than
    # swapping sys.modules — this also proves no real tick (and no az call) runs.
    recorded: list[list[str]] = []

    def _fake_main(
        argv: Sequence[str] | None = None,
        *,
        agent_env: Mapping[str, str] | None = None,
        remote_refusal: str | None = None,
    ) -> int:
        recorded.append(list(argv or []))
        return 0

    monkeypatch.setattr(real_supervisor, "main", _fake_main)

    rc: int = cli.main(["tick", "--dry-run", "--fleet-home", "/tmp/y"])
    assert rc == 0
    assert recorded == [["--dry-run", "--fleet-home", "/tmp/y"]]


def test_fleet_tick_bootstraps_secrets_then_ticks(monkeypatch: pytest.MonkeyPatch) -> None:
    # Stub the KV fetch + repo sync + supervisor so no real az / git / tick runs;
    # assert the bootstrap order and that --dry-run flows through to a no-clobber
    # sync and to the supervisor unchanged.
    monkeypatch.setenv("FLEET_KEY_VAULT", "the-vault")
    fleet_secrets = secrets_module.FleetSecrets(anthropic_api_key="k", ado_pat="p")

    def _load(_access: object, _names: object = None) -> secrets_module.FleetSecrets:
        return fleet_secrets

    applied: list[secrets_module.FleetSecrets] = []
    sync_mutate: list[bool] = []
    recorded: list[list[str]] = []

    def _apply(secrets: secrets_module.FleetSecrets) -> None:
        applied.append(secrets)

    monkeypatch.setattr(secrets_module, "load_fleet_secrets", _load)
    monkeypatch.setattr(secrets_module, "apply_supervisor_environ", _apply)

    def _sync(*, mutate: bool = True) -> repo_module.SyncOutcome:
        sync_mutate.append(mutate)
        return repo_module.SyncOutcome(repo_module.SyncResult.SYNCED)

    monkeypatch.setattr(repo_module, "ensure_app_repo_from_env", _sync)

    agent_envs: list[Mapping[str, str] | None] = []

    def _fake_main(
        argv: Sequence[str] | None = None,
        *,
        agent_env: Mapping[str, str] | None = None,
        remote_refusal: str | None = None,
    ) -> int:
        recorded.append(list(argv or []))
        agent_envs.append(agent_env)
        return 0

    monkeypatch.setattr(real_supervisor, "main", _fake_main)

    rc: int = cli.main(["fleet-tick", "--dry-run"])
    assert rc == 0
    assert applied == [fleet_secrets]
    assert sync_mutate == [False]  # --dry-run => no reset --hard
    assert recorded == [["--dry-run"]]
    # the sandbox gets agent_environ's projection of the fetch: no PAT (ADR-0002 §11)
    assert agent_envs == [{"ANTHROPIC_API_KEY": "k"}]


def test_fleet_tick_requires_key_vault(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("FLEET_KEY_VAULT", raising=False)
    rc: int = cli.main(["fleet-tick"])
    assert rc == 2
    assert "FLEET_KEY_VAULT" in capsys.readouterr().err


def test_fleet_tick_reports_secret_fetch_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FLEET_KEY_VAULT", "v")

    def _boom(_access: object, _names: object = None) -> secrets_module.FleetSecrets:
        raise secrets_module.SecretFetchError("identity has no get on the vault")

    monkeypatch.setattr(secrets_module, "load_fleet_secrets", _boom)

    rc: int = cli.main(["fleet-tick"])
    assert rc == 1
    assert "no get on the vault" in capsys.readouterr().err


def test_install_units_renders_and_writes(tmp_path: Path) -> None:
    dest: Path = tmp_path / "systemd"
    dest.mkdir()
    rc: int = cli.main(
        [
            "install-units",
            "--key-vault",
            "the-vault",
            "--fleet-name",
            "app",
            "--fleet-home",
            str(tmp_path / "home"),
            "--venv-bin",
            "/opt/squadra/venv/bin",
            "--app-repo-url",
            "https://dev.azure.com/your-org/example-project/_git/app-backend",
            "--dest",
            str(dest),
        ]
    )
    assert rc == 0
    service: str = (dest / "squadra-app.service").read_text(encoding="utf-8")
    assert "Environment=FLEET_KEY_VAULT=the-vault" in service
    assert "ExecStart=/opt/squadra/venv/bin/squadra fleet-tick" in service
    assert (dest / "squadra-app.timer").is_file()


def test_install_units_has_no_scope_flag(capsys: pytest.CaptureFixture[str]) -> None:
    # Claim scope is declared in squadra.toml only; the unit has no second way in.
    with pytest.raises(SystemExit):
        cli.main(["install-units", "--help"])
    assert "--parent-scope-ids" not in capsys.readouterr().out


def _pkg_script(name: str) -> Path:
    return Path(f"/pkg/{name}")


def _named_fleet_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point ``FLEET_HOME`` at a checkout whose ``squadra.toml`` names the fleet."""
    (tmp_path / "squadra.toml").write_text('[fleet]\nname = "test-fleet"\n', encoding="utf-8")
    monkeypatch.setenv("FLEET_HOME", str(tmp_path))
    monkeypatch.delenv("FLEET_TICKER_SESSION", raising=False)


def test_fleetctl_subcommand_shells_to_script(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _named_fleet_home(monkeypatch, tmp_path)
    execed: list[tuple[str, list[str], str | None]] = []
    sessions: list[str | None] = []

    def _fake_execvpe(file: str, argv: Sequence[str], env: dict[str, str]) -> None:
        execed.append((file, list(argv), env.get("FLEET_PYTHON")))
        sessions.append(env.get("FLEET_TICKER_SESSION"))

    def _fake_resolve(name: str) -> Path:
        return Path(f"/pkg/{name}")

    monkeypatch.setattr(cli, "resolve_script", _fake_resolve)
    monkeypatch.setattr(cli.os, "execvpe", _fake_execvpe)

    cli.main(["start", "-f"])
    assert execed
    file, argv, fleet_python = execed[0]
    assert file == "bash"
    assert argv == ["bash", "/pkg/fleetctl.sh", "start", "-f"]
    assert fleet_python == sys.executable
    assert sessions == ["squadra-test-fleet-ticker"]  # host-global, so from the name


def test_fleetctl_refuses_an_unnamed_fleet(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FLEET_HOME", str(tmp_path))
    monkeypatch.delenv("FLEET_TICKER_SESSION", raising=False)
    monkeypatch.setattr(cli, "resolve_script", _pkg_script)
    assert cli.main(["status"]) == 2
    assert "[fleet] name is required" in capsys.readouterr().err


def test_fleetctl_missing_bash_returns_127(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _named_fleet_home(monkeypatch, tmp_path)

    def _fake_resolve(name: str) -> Path:
        return Path(f"/pkg/{name}")

    def _raise(file: str, argv: Sequence[str], env: dict[str, str]) -> None:
        raise OSError("bash not found")

    monkeypatch.setattr(cli, "resolve_script", _fake_resolve)
    monkeypatch.setattr(cli.os, "execvpe", _raise)

    rc: int = cli.main(["stop"])
    assert rc == 127


def test_no_command_prints_help_and_errors(capsys: pytest.CaptureFixture[str]) -> None:
    rc: int = cli.main([])
    assert rc == 2
    assert "squadra" in capsys.readouterr().err


def _table(parsed: dict[str, object], name: str) -> dict[str, object]:
    """Return a top-level TOML table, asserting its shape for the type checker."""
    value: object = parsed[name]
    assert isinstance(value, dict)
    return cast("dict[str, object]", value)


def _install(tmp_path: Path, home: Path, *extra: str) -> int:
    dest: Path = tmp_path / "systemd"
    dest.mkdir(exist_ok=True)
    return cli.main(
        [
            "install-units",
            "--key-vault",
            "the-vault",
            "--fleet-name",
            "app",
            "--fleet-home",
            str(home),
            "--venv-bin",
            "/opt/squadra/venv/bin",
            "--dest",
            str(dest),
            *extra,
        ]
    )


def _clone_with_origin(home: Path, origin: str) -> None:
    subprocess.run(["git", "init", "-q", str(home)], check=True)
    subprocess.run(["git", "-C", str(home), "remote", "add", "origin", origin], check=True)


def test_install_units_refuses_without_a_url_or_an_origin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # N58: fleet-tick refuses a unit with no FLEET_APP_REPO_URL, so install does too.
    assert _install(tmp_path, tmp_path / "home") == 2
    assert not (tmp_path / "systemd" / "squadra-app.service").exists()
    assert "--app-repo-url" in capsys.readouterr().err


@pytest.mark.parametrize(
    "origin",
    [
        "https://github.com/acme/widgets.git",
        "git@github.com:acme/widgets.git",
        "ssh://git@ssh.dev.azure.com/v3/your-org/example-project/app-backend",
        "https://your-org@dev.azure.com/your-org/example-project/_git/app-backend",
        "https://your-org@your-org.visualstudio.com/example-project/_git/app-backend",
    ],
)
def test_install_units_adopts_the_fleet_homes_origin(tmp_path: Path, origin: str) -> None:
    home: Path = tmp_path / "home"
    _clone_with_origin(home, origin)
    assert _install(tmp_path, home) == 0
    service: str = (tmp_path / "systemd" / "squadra-app.service").read_text(encoding="utf-8")
    assert f"Environment=FLEET_APP_REPO_URL={origin}" in service


@pytest.mark.parametrize(
    "origin",
    [
        "https://x-access-token:SECRET@github.com/acme/widgets.git",
        "https://SECRETPAT@dev.azure.com/your-org/example-project/_git/app-backend",
    ],
)
def test_install_units_never_writes_an_origins_credential(
    tmp_path: Path, origin: str, capsys: pytest.CaptureFixture[str]
) -> None:
    home: Path = tmp_path / "home"
    _clone_with_origin(home, origin)
    assert _install(tmp_path, home) == 2
    assert not (tmp_path / "systemd" / "squadra-app.service").exists()
    err: str = capsys.readouterr().err
    assert "SECRET" not in err
    # The refusal names the origin it refused, never "no origin".
    assert "origin has userinfo" in err


def test_install_units_accepts_an_ado_org_named_url(tmp_path: Path) -> None:
    given: str = "https://myorg@dev.azure.com/myorg/proj/_git/app"
    assert _install(tmp_path, tmp_path / "home", "--app-repo-url", given) == 0
    service: str = (tmp_path / "systemd" / "squadra-app.service").read_text(encoding="utf-8")
    assert f"Environment=FLEET_APP_REPO_URL={given}" in service


@pytest.mark.parametrize(
    "given",
    [
        # A user that is not the path's organization, or not on Azure DevOps.
        "https://otherorg@dev.azure.com/myorg/proj/_git/app",
        "https://myorg@myorg.example.com/myorg/proj/_git/app",
        "https://myorg@evil.visualstudio.com/proj/_git/app",
        "https://myorg:SECRET@dev.azure.com/myorg/proj/_git/app",
    ],
)
def test_install_units_refuses_any_other_https_user(tmp_path: Path, given: str) -> None:
    assert _install(tmp_path, tmp_path / "home", "--app-repo-url", given) == 2
    assert not (tmp_path / "systemd" / "squadra-app.service").exists()


def test_install_units_prefers_the_given_url(tmp_path: Path) -> None:
    home: Path = tmp_path / "home"
    _clone_with_origin(home, "https://github.com/acme/widgets.git")
    given: str = "https://github.com/acme/other.git"
    assert _install(tmp_path, home, "--app-repo-url", given) == 0
    service: str = (tmp_path / "systemd" / "squadra-app.service").read_text(encoding="utf-8")
    assert f"Environment=FLEET_APP_REPO_URL={given}" in service


@pytest.mark.parametrize(
    "given",
    [
        "https://x-access-token:SECRET@github.com/acme/widgets.git",
        "https://SECRETPAT@dev.azure.com/your-org/example-project/_git/app-backend",
    ],
)
def test_install_units_never_writes_a_given_urls_credential(
    tmp_path: Path, given: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _install(tmp_path, tmp_path / "home", "--app-repo-url", given) == 2
    assert not (tmp_path / "systemd" / "squadra-app.service").exists()
    assert "SECRET" not in capsys.readouterr().err


def test_install_units_renders_the_passthrough_list(tmp_path: Path) -> None:
    given: str = "https://github.com/acme/widgets.git"
    extra: tuple[str, ...] = (
        "--app-repo-url",
        given,
        "--docker-env-passthrough",
        "AGENT_UID, AGENT_GID",
        "--docker-env",
        "AGENT_GID=1001",
        "--docker-env",
        "AGENT_UID=1000",
    )
    assert _install(tmp_path, tmp_path / "home", *extra) == 0
    service: str = (tmp_path / "systemd" / "squadra-app.service").read_text(encoding="utf-8")
    assert "Environment=FLEET_DOCKER_ENV_PASSTHROUGH=AGENT_UID,AGENT_GID" in service
    # The unit is the tick's only environment: each name's value rides in it too,
    # under a prefix the tick never reads, so only docker's calls get it.
    assert (
        "Environment=FLEET_DOCKER_VALUE_AGENT_UID=1000\n"
        "Environment=FLEET_DOCKER_VALUE_AGENT_GID=1001\n"
    ) in service


@pytest.mark.parametrize(
    ("passthrough", "docker_env", "named"),
    [
        ("AGENT_UID,AGENT_GID", ("AGENT_UID=1000",), "no --docker-env value for AGENT_GID"),
        ("AGENT_UID", ("AGENT_UID=1000", "AGENT_GID=1001"), "AGENT_GID is not on"),
        ("AGENT_UID", ("AGENT_UID=1000", "AGENT_UID=1001"), "given twice"),
        ("AGENT_UID", ("AGENT_UID",), "is not NAME=VALUE"),
        ("AGENT_UID", ("AGENT_UID=1", "SECRET"), "--docker-env #2 is not NAME=VALUE"),
        ("AGENT_UID", ("AGENT_UID=1", "=SECRET"), "--docker-env #2 is not NAME=VALUE"),
        ("CACHE_HOST", ("CACHE_HOST=bob:SECRET@cache",), "holds '@'"),
        ("GIT_DIR", ("GIT_DIR=/tmp/x",), "owned by squadra, the loader"),
        ("FLEET_HOME", (), "owned by squadra, the loader"),
        ("LD_PRELOAD", ("LD_PRELOAD=/tmp/x.so",), "owned by squadra, the loader"),
        ("USER", ("USER=root",), "or systemd"),
    ],
)
def test_install_units_refuses_a_passthrough_without_a_fit_value(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    passthrough: str,
    docker_env: tuple[str, ...],
    named: str,
) -> None:
    extra: list[str] = [
        "--app-repo-url",
        "https://github.com/acme/widgets.git",
        "--docker-env-passthrough",
        passthrough,
    ]
    for entry in docker_env:
        extra += ["--docker-env", entry]
    assert _install(tmp_path, tmp_path / "home", *extra) == 2
    assert not (tmp_path / "systemd" / "squadra-app.service").exists()
    err: str = capsys.readouterr().err
    assert named in err
    assert "SECRET" not in err


def test_install_units_refuses_a_value_a_unit_cant_carry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    extra: tuple[str, ...] = (
        "--app-repo-url",
        "https://github.com/acme/widgets.git",
        "--docker-env-passthrough",
        "CLAUDE_VERSION",
        "--docker-env",
        "CLAUDE_VERSION=1 2",
    )
    assert _install(tmp_path, tmp_path / "home", *extra) == 2
    assert not (tmp_path / "systemd" / "squadra-app.service").exists()
    assert "CLAUDE_VERSION" in capsys.readouterr().err


def test_install_units_refuses_a_refused_passthrough_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    given: str = "https://github.com/acme/widgets.git"
    extra: tuple[str, ...] = (
        "--app-repo-url",
        given,
        "--docker-env-passthrough",
        "AGENT_UID,GH_TOKEN",
    )
    assert _install(tmp_path, tmp_path / "home", *extra) == 2
    assert not (tmp_path / "systemd" / "squadra-app.service").exists()
    assert "GH_TOKEN" in capsys.readouterr().err


def test_install_units_escapes_a_percent_encoded_url(tmp_path: Path) -> None:
    given: str = "https://dev.azure.com/your-org/My%20Project/_git/app-backend"
    assert _install(tmp_path, tmp_path / "home", "--app-repo-url", given) == 0
    service: str = (tmp_path / "systemd" / "squadra-app.service").read_text(encoding="utf-8")
    assert "Environment=FLEET_APP_REPO_URL=https://dev.azure.com/your-org/My%%20Project/" in service
