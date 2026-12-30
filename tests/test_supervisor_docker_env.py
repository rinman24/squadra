"""A refused ``FLEET_DOCKER_ENV_PASSTHROUGH`` refuses claims, not the tick (N58, Juval 2026-12-30).

Only ``up`` reads the compose file the host's list feeds, so a bad list (one
name that looks like a credential, say ``GPG_KEY_ID``) is no reason to stop
reaping, finalizing or tearing down. ``main`` hands the sandbox no passthrough
at all and the refusal's reason; the tick logs the reason every tick, skips the
claim/launch decisions with a named line, runs the non-claim decisions and
returns 0, like the other claim-path preflights. A config the tick can't load
still exits 1.
"""

from collections.abc import Callable, Mapping, Sequence
from functools import partial
from pathlib import Path

import pytest

from squadra import supervisor
from squadra.config import SquadraConfig
from squadra.domain import Finalized, Lifecycle
from squadra.remote_auth import RemoteAuthProbe
from squadra.sandbox import DOCKER_ENV_PASSTHROUGH_ENV
from squadra.status import FleetStatus, write
from squadra.supervisor import TickSeams, build_seams, dry_run_seams, run_tick
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox

# fleet_root, make_status, fake_board, make_issue, fake_sandbox, fake_cleanup,
# make_seams, make_config are provided by tests/conftest.py

_REASON: str = "'GPG_KEY_ID' looks like a credential; docker never inherits one"
_NAMED: str = "FLEET_DOCKER_ENV_PASSTHROUGH refused"


def _refused() -> str | None:
    return _REASON


def _accepted() -> str | None:
    return None


def _must_not_run_credential() -> bool:
    raise AssertionError("the agent-credential check must not run after a passthrough refusal")


def _must_not_run_remote() -> RemoteAuthProbe:
    raise AssertionError("the remote probe must not run after a passthrough refusal")


def _must_not_run_claude() -> bool:
    raise AssertionError("the claude probe must not run after a passthrough refusal")


def test_a_bad_list_claims_nothing_and_still_finalizes(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_issue(40, title="feat: merged", state=Lifecycle.DONE, tags=["fleet:claimed"])
    write(make_status(issue_id=40, runner_id="r", branch="feat/increment-40-merged"), fleet_root)
    fake_board.completed_prs["feat/increment-40-merged"] = "https://pr/40"
    make_issue(50, title="feat: fresh increment")

    assert run_tick(make_seams(docker_env=_refused), make_config()) == 0

    assert fake_board.item_state(50) == Lifecycle.QUEUED
    assert "fleet:claimed" not in fake_board.issues[50].tags
    assert fake_sandbox.launches == []
    assert fake_cleanup.deleted_quarantines == [40]
    assert any(isinstance(event, Finalized) for event in fake_board.comments[40])
    out: str = capsys.readouterr().out
    assert _REASON in out
    assert "skipped the claim/launch decisions" in out


def test_the_check_runs_before_every_other_claim_preflight(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(50, title="feat: fresh increment")
    seams: TickSeams = make_seams(
        docker_env=_refused,
        agent_credential=_must_not_run_credential,
        remote_auth=_must_not_run_remote,
        auth_ok=_must_not_run_claude,
    )
    assert run_tick(seams, make_config()) == 0
    assert fake_board.item_state(50) == Lifecycle.QUEUED


def test_an_idle_tick_still_reports_the_bad_list(
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Unlike the other preflights: a bad host list is persistent, so say it every tick.
    assert run_tick(make_seams(docker_env=_refused), make_config()) == 0
    out: str = capsys.readouterr().out
    assert _NAMED in out
    assert _REASON in out


def test_a_good_list_changes_nothing(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_issue(50, title="feat: fresh increment")
    assert run_tick(make_seams(docker_env=_accepted), make_config()) == 0
    assert fake_board.item_state(50) == Lifecycle.ACTIVE
    assert [spec.item_id for spec in fake_sandbox.launches] == [50]
    assert _NAMED not in capsys.readouterr().out


def test_build_seams_carries_the_refusal(make_config: Callable[..., SquadraConfig]) -> None:
    assert build_seams(make_config(), docker_env_refusal=_REASON).docker_env() == _REASON
    assert build_seams(make_config()).docker_env() is None


def test_a_dry_run_plans_on_and_says_a_real_tick_would_stop(
    make_seams: Callable[..., TickSeams],
    capsys: pytest.CaptureFixture[str],
) -> None:
    dry: TickSeams = dry_run_seams(make_seams(docker_env=_refused))
    assert dry.docker_env() is None
    out: str = capsys.readouterr().out
    assert "[dry-run] a real tick would stop here" in out
    assert _REASON in out


def test_main_runs_the_tick_with_a_bad_list(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    make_seams: Callable[..., TickSeams],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # End to end through main: a bad list no longer exits 1 before run_tick, and
    # the tick it runs carries the refusal.
    ran: list[str | None] = []

    def _build_seams(
        config: SquadraConfig,
        *,
        dry_run: bool = False,
        agent_env: Mapping[str, str] | None = None,
        docker_env_passthrough: Sequence[str] = (),
        docker_env_refusal: str | None = None,
    ) -> TickSeams:
        assert docker_env_passthrough == ()
        return make_seams(docker_env=partial(_reason, docker_env_refusal))

    def _spy_run_tick(seams: TickSeams, config: SquadraConfig) -> int:
        ran.append(seams.docker_env())
        return 0

    monkeypatch.setattr(supervisor, "build_seams", _build_seams)
    monkeypatch.setattr(supervisor, "run_tick", _spy_run_tick)
    monkeypatch.setenv(DOCKER_ENV_PASSTHROUGH_ENV, "AGENT_UID,GPG_KEY_ID")
    (tmp_path / "squadra.toml").write_text(
        '[fleet]\nname = "test-fleet"\n[board]\nclaim_scope = "whole-board"\n'
    )
    argv: list[str] = ["--fleet-root", str(tmp_path), "--fleet-home", str(tmp_path)]
    assert supervisor.main(argv) == 0
    assert len(ran) == 1
    reason: str | None = ran[0]
    assert reason is not None
    assert "GPG_KEY_ID" in reason
    assert "configuration invalid" not in capsys.readouterr().err


def _reason(reason: str | None) -> str | None:
    return reason


def test_a_config_the_tick_cannot_load_still_exits_1(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(DOCKER_ENV_PASSTHROUGH_ENV, "GPG_KEY_ID")
    (tmp_path / "squadra.toml").write_text('[fleet]\nname = "test-fleet"\n')  # no claim_scope
    argv: list[str] = ["--fleet-root", str(tmp_path), "--fleet-home", str(tmp_path)]
    assert supervisor.main(argv) == 1
    assert "configuration invalid" in capsys.readouterr().err
