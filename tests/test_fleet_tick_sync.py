"""``fleet-tick``'s sync, and what each of its outcomes does to the tick (N58, Juval).

The sync's ``git fetch origin`` is the one network op that certifies the remote,
on the install gate and every tick. Its outcomes:

- unset ``FLEET_APP_REPO_URL`` or ``FLEET_HOME``: exit 2, no tick (before N58
  this exited 0 having made no remote op, so the gate certified nothing);
- no checkout (the clone failed) or a failed ``reset --hard``: exit 1, no tick;
- an unavailable remote (a failed or timed-out fetch, no credential): the tick
  runs with claims refused, so reap, finalize and teardown, which need no
  remote, still happen; a dry run exits 3.

Key Vault, the sync and ``supervisor.main`` are stubbed; no az, git or tick runs.
"""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

from squadra import cli
from squadra.config import SquadraConfig
from squadra.domain import Finalized, Lifecycle
import squadra.repo as repo_module
from squadra.repo import SyncOutcome, SyncResult
import squadra.secrets as secrets_module
from squadra.status import FleetStatus, write
import squadra.supervisor as real_supervisor
from squadra.supervisor import TickSeams, pure_claim_refusals, run_tick
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox

# fleet_root, make_status, fake_board, make_issue, fake_sandbox, fake_cleanup,
# make_seams, make_config are provided by tests/conftest.py

real_ensure_app_repo_from_env = repo_module.ensure_app_repo_from_env

_FAKE_FLEET_TOML: str = (
    '[fleet]\nname = "test-fleet"\n[board]\nprovider = "fake"\nclaim_scope = "whole-board"\n'
    "[board.states]\n"
    'queued = ["queued"]\n'
    'active = ["active"]\n'
    'done = ["done"]\n'
    'withdrawn = ["withdrawn"]\n'
)

_UNAVAILABLE: SyncOutcome = SyncOutcome(
    SyncResult.REMOTE_UNAVAILABLE, "git fetch origin failed (exit 128)"
)


def _stub(monkeypatch: pytest.MonkeyPatch, outcome: SyncOutcome) -> list[str | None]:
    """Stub Key Vault, the sync (returning ``outcome``) and main; return main's remote_refusal."""
    monkeypatch.setenv("FLEET_KEY_VAULT", "the-vault")
    monkeypatch.delenv("FLEET_INSTALLED_NAME", raising=False)
    fleet_secrets = secrets_module.FleetSecrets(anthropic_api_key="k", ado_pat="p")

    def _load(_access: object, _names: object = None) -> secrets_module.FleetSecrets:
        return fleet_secrets

    def _apply(_secrets: secrets_module.FleetSecrets) -> None:
        return None

    def _sync(*, mutate: bool = True) -> SyncOutcome:
        return outcome

    ticked: list[str | None] = []

    def _fake_main(
        argv: Sequence[str] | None = None,
        *,
        agent_env: Mapping[str, str] | None = None,
        remote_refusal: str | None = None,
    ) -> int:
        ticked.append(remote_refusal)
        return 0

    monkeypatch.setattr(secrets_module, "load_fleet_secrets", _load)
    monkeypatch.setattr(secrets_module, "apply_supervisor_environ", _apply)
    monkeypatch.setattr(repo_module, "ensure_app_repo_from_env", _sync)
    monkeypatch.setattr(real_supervisor, "main", _fake_main)
    return ticked


def test_an_unconfigured_sync_refuses_without_a_tick(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    outcome = SyncOutcome(SyncResult.UNCONFIGURED, "FLEET_APP_REPO_URL not set; …")
    ticked: list[str | None] = _stub(monkeypatch, outcome)
    assert cli.main(["fleet-tick", "--dry-run"]) == 2
    assert ticked == []
    assert "FLEET_APP_REPO_URL not set" in capsys.readouterr().err


def test_the_real_sync_refuses_an_unset_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The same, through the real ensure_app_repo_from_env: no git runs.
    ticked: list[str | None] = _stub(monkeypatch, SyncOutcome(SyncResult.SYNCED))
    monkeypatch.setattr(repo_module, "ensure_app_repo_from_env", real_ensure_app_repo_from_env)
    monkeypatch.delenv("FLEET_APP_REPO_URL", raising=False)
    monkeypatch.setenv("FLEET_HOME", "/srv/app")
    assert cli.main(["fleet-tick", "--dry-run"]) == 2
    assert ticked == []
    assert "FLEET_APP_REPO_URL not set" in capsys.readouterr().err


@pytest.mark.parametrize("result", [SyncResult.NO_CHECKOUT, SyncResult.LOCAL_FAILED])
def test_no_checkout_or_a_failed_reset_exits_1_without_a_tick(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], result: SyncResult
) -> None:
    ticked: list[str | None] = _stub(monkeypatch, SyncOutcome(result, "the reason"))
    assert cli.main(["fleet-tick"]) == 1
    assert ticked == []
    assert "failed to sync the app repo (FLEET_HOME): the reason" in capsys.readouterr().err


def test_an_unavailable_remote_still_ticks_with_claims_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticked: list[str | None] = _stub(monkeypatch, _UNAVAILABLE)
    assert cli.main(["fleet-tick"]) == 0
    assert len(ticked) == 1
    refusal: str | None = ticked[0]
    assert refusal is not None
    assert "FLEET_HOME's remote is unavailable" in refusal
    assert "exit 128" in refusal


def test_a_synced_remote_ticks_with_no_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    ticked: list[str | None] = _stub(monkeypatch, SyncOutcome(SyncResult.SYNCED))
    assert cli.main(["fleet-tick"]) == 0
    assert ticked == [None]


def test_an_unavailable_remote_reaps_and_finalizes_but_claims_nothing(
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
    # Juval's discriminating case: before N58 a dead remote exited 1 before the
    # tick, so nothing was finalized. Now the non-claim duties run.
    make_issue(40, title="feat: merged", state=Lifecycle.DONE, tags=["fleet:claimed"])
    write(make_status(issue_id=40, runner_id="r", branch="feat/increment-40-merged"), fleet_root)
    fake_board.completed_prs["feat/increment-40-merged"] = "https://pr/40"
    make_issue(50, title="feat: fresh increment")
    refusal: str = "FLEET_HOME's remote is unavailable (git fetch origin failed (exit 128))"

    def _preconditions() -> tuple[str, ...]:
        return pure_claim_refusals({"ANTHROPIC_API_KEY": "k"}, None, refusal)

    assert run_tick(make_seams(claim_preconditions=_preconditions), make_config()) == 0

    assert fake_board.item_state(50) == Lifecycle.QUEUED
    assert fake_sandbox.launches == []
    assert fake_cleanup.deleted_quarantines == [40]
    assert any(isinstance(event, Finalized) for event in fake_board.comments[40])
    assert refusal in capsys.readouterr().out


def test_a_dry_run_with_an_unavailable_remote_exits_3(
    tmp_path: Path,
    fake_sandbox: FakeSandbox,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fleet_home: Path = tmp_path / "home"
    fleet_home.mkdir()
    (fleet_home / "squadra.toml").write_text(_FAKE_FLEET_TOML, encoding="utf-8")
    for var in ("FLEET_PROVIDER", "FLEET_TAG_PREFIX", "FLEET_BASE_BRANCH", "FLEET_DRY_RUN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.delenv("FLEET_DOCKER_ENV_PASSTHROUGH", raising=False)

    def _build_sandbox(
        *, agent_env: Mapping[str, str] | None = None, passthrough: Sequence[str] = ()
    ) -> FakeSandbox:
        return fake_sandbox

    monkeypatch.setattr(real_supervisor, "ComposeSandbox", _build_sandbox)
    rc: int = real_supervisor.main(
        ["--dry-run", "--fleet-home", str(fleet_home), "--fleet-root", str(tmp_path / "fleet")],
        agent_env={"ANTHROPIC_API_KEY": "k"},
        remote_refusal="FLEET_HOME's remote is unavailable (git fetch origin failed (exit 128))",
    )
    assert rc == 3
    out: str = capsys.readouterr().out
    assert "[dry-run] claims would be refused: FLEET_HOME's remote is unavailable" in out


def test_an_unset_url_on_a_checkout_still_ticks_with_claims_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An upgraded host whose unit predates the URL keeps reaping and finalizing.
    reason: str = "FLEET_APP_REPO_URL not set, so FLEET_HOME was not synced; re-run install-units"
    ticked: list[str | None] = _stub(monkeypatch, SyncOutcome(SyncResult.URL_UNSET, reason))
    assert cli.main(["fleet-tick"]) == 0
    assert ticked == [reason]
