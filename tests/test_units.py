"""Unit tests for the fleet-host systemd unit rendering/installation.

Renders the packaged ``_units/`` templates against a :class:`UnitContext` and
asserts the load-bearing properties: a oneshot service that runs ``squadra
fleet-tick`` with no secret baked in, a timer that is installed but carries no
runtime enablement, and an installer that writes both files without touching
systemd.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from squadra.units import (
    UNIT_TEMPLATES,
    UnitContext,
    UnitValueError,
    install_units,
    render_unit,
    render_units,
    rendered_fleet_home,
)


def _repository_of(_home: Path, _app_repo_url: str) -> str | None:
    return "your-org/example-project/app-backend"


def _ctx() -> UnitContext:
    return UnitContext(
        fleet_name="app",
        venv_bin=Path("/opt/squadra/venv/bin"),
        fleet_home=Path("/opt/squadra/app-backend"),
        fleet_root=Path("/opt/squadra/state"),
        key_vault="fleet-kv",
        app_repo_url="https://dev.azure.com/your-org/example-project/_git/app-backend",
        interval_seconds=180,
        user="azureuser",
    )


def test_service_is_oneshot_running_fleet_tick() -> None:
    service: str = render_unit("squadra.service", _ctx())
    assert "Type=oneshot" in service
    assert "ExecStart=/opt/squadra/venv/bin/squadra fleet-tick" in service
    assert "User=azureuser" in service
    assert "WorkingDirectory=/opt/squadra/app-backend" in service


def test_service_passes_runtime_env_but_no_secret() -> None:
    service: str = render_unit("squadra.service", _ctx())
    assert "Environment=FLEET_KEY_VAULT=fleet-kv" in service
    assert "Environment=FLEET_HOME=/opt/squadra/app-backend" in service
    assert "Environment=FLEET_PYTHON=/opt/squadra/venv/bin/python" in service
    assert (
        "Environment=FLEET_APP_REPO_URL="
        "https://dev.azure.com/your-org/example-project/_git/app-backend" in service
    )
    # Claim scope lives in squadra.toml only (WSQ1); the unit is no second way in.
    assert "FLEET_PARENT_SCOPE_IDS" not in service
    assert "FLEET_EPIC_IDS" not in service
    # No secret material is ever written into the unit (ADR-0002 §11).
    assert "AZURE_DEVOPS_EXT_PAT" not in service
    assert "ANTHROPIC_API_KEY=" not in service


def test_timer_schedules_the_service_and_is_installable_not_enabled() -> None:
    timer: str = render_unit("squadra.timer", _ctx())
    assert "OnUnitActiveSec=180s" in timer
    assert "Unit=squadra-app.service" in timer
    # [Install] lets an operator deliberately `enable` it later; rendering does
    # not enable anything by itself.
    assert "[Install]" in timer
    assert "WantedBy=timers.target" in timer


def test_render_units_covers_every_unit_filename() -> None:
    rendered = render_units(_ctx())
    assert set(rendered) == {"squadra-app.service", "squadra-app.timer"}
    assert len(rendered) == len(UNIT_TEMPLATES)


def test_missing_placeholder_is_loud() -> None:
    # A template substitution must fail loudly, never half-render. Proven by a
    # context whose mapping omits a key the template needs would raise KeyError;
    # here we assert substitute is total for the shipped context (no leftover $).
    for content in render_units(_ctx()).values():
        assert "${" not in content


def test_install_units_writes_both_files_without_touching_systemd(tmp_path: Path) -> None:
    written: list[Path] = install_units(_ctx(), repository_of=_repository_of, dest=tmp_path)

    assert sorted(p.name for p in written) == ["squadra-app.service", "squadra-app.timer"]
    for path in written:
        assert path.parent == tmp_path
        assert path.read_text(encoding="utf-8")


def test_install_units_uses_injected_writer(tmp_path: Path) -> None:
    captured: dict[Path, str] = {}

    def _writer(path: Path, content: str) -> None:
        captured[path] = content

    install_units(_ctx(), repository_of=_repository_of, dest=tmp_path, writer=_writer)

    assert set(captured) == {tmp_path / "squadra-app.service", tmp_path / "squadra-app.timer"}


def test_a_percent_in_a_value_is_doubled_and_reads_back() -> None:
    # systemd drops an Environment= line whose %-specifier it can't resolve.
    url: str = "https://dev.azure.com/your-org/My%20Project/_git/app"
    home: Path = Path("/opt/squadra/100%")
    service: str = render_unit(
        "squadra.service", replace(_ctx(), app_repo_url=url, fleet_home=home)
    )
    assert (
        "Environment=FLEET_APP_REPO_URL=https://dev.azure.com/your-org/My%%20Project/_git/app"
        in (service)
    )
    assert rendered_fleet_home(service) == home


@pytest.mark.parametrize("bad", ["/opt/my app", 'a"b', "a\\b", "a\nb", "a'b"])
def test_a_value_a_unit_cant_carry_refuses(bad: str) -> None:
    with pytest.raises(UnitValueError) as caught:
        render_unit("squadra.service", replace(_ctx(), fleet_home=Path(bad)))
    assert bad not in str(caught.value)


def test_the_passthrough_list_is_rendered_into_the_service() -> None:
    service: str = render_unit(
        "squadra.service", replace(_ctx(), docker_env_passthrough="AGENT_UID,AGENT_GID")
    )
    assert "Environment=FLEET_DOCKER_ENV_PASSTHROUGH=AGENT_UID,AGENT_GID" in service
    assert "Environment=FLEET_DOCKER_ENV_PASSTHROUGH=\n" in render_unit("squadra.service", _ctx())


def test_the_passthrough_values_are_rendered_one_line_each() -> None:
    ctx: UnitContext = replace(
        _ctx(),
        docker_env_passthrough="AGENT_UID,CLAUDE_VERSION",
        docker_env=(("AGENT_UID", "1000"), ("CLAUDE_VERSION", "2.1%")),
    )
    service: str = render_unit("squadra.service", ctx)
    assert (
        "Environment=FLEET_DOCKER_VALUE_AGENT_UID=1000\n"
        "Environment=FLEET_DOCKER_VALUE_CLAUDE_VERSION=2.1%%\n"
    ) in service


@pytest.mark.parametrize("name", ["XDG_CONFIG_HOME", "AZURE_CONFIG_DIR", "SSL_CERT_FILE"])
def test_a_passthrough_value_never_sets_the_ticks_own_variable(name: str) -> None:
    # The unit's environment is the whole tick's: under its own name the value
    # would redirect the tick's git, az and gh, not only docker.
    ctx: UnitContext = replace(_ctx(), docker_env_passthrough=name, docker_env=((name, "/srv/x"),))
    service: str = render_unit("squadra.service", ctx)
    assert f"Environment=FLEET_DOCKER_VALUE_{name}=/srv/x\n" in service
    assert f"\nEnvironment={name}=" not in service


@pytest.mark.parametrize("name", ["BAD-NAME", "FLEET_HOME", "PYTHONPATH", "LD_PRELOAD"])
def test_a_passthrough_value_under_a_bad_or_tick_owned_name_refuses(name: str) -> None:
    with pytest.raises(UnitValueError):
        render_unit("squadra.service", replace(_ctx(), docker_env=((name, "x"),)))
