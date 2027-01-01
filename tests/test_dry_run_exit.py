"""A dry run's exit certifies the host's pure claim preconditions (N58, Juval's option C).

The dry run's exit status has one reader, goss's install gate. So a planned dry
run checks every pure claim precondition (:func:`supervisor.pure_claim_refusals`)
whatever the board holds, and exits 3 if any fails: the gate certifies the
host, not the board. Juval's discriminating case is the first: an empty queue
and a blank key. Under the ledger's first wording ("would stop a real tick")
it exits 0, since the credential check only runs when there is claim work.

End to end through ``squadra tick --dry-run`` on ``provider = "fake"``; only the
sandbox is replaced.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from squadra import cli, supervisor
import squadra.config as config_module
from squadra.config import ClaimScope, load_config
from squadra.domain import Lifecycle
from squadra.fake_board import JsonFileBoard, fake_board_path
from squadra.sandbox import DOCKER_ENV_PASSTHROUGH_ENV
from tests.helpers.sandbox_fakes import FakeSandbox

# fake_sandbox is provided by tests/conftest.py

_TOML: str = (
    '[fleet]\nname = "test-fleet"\n[board]\nprovider = "fake"\nclaim_scope = "whole-board"\n'
    "[board.states]\n"
    'queued = ["queued"]\n'
    'active = ["active"]\n'
    'done = ["done"]\n'
    'withdrawn = ["withdrawn"]\n'
)


def _dry_run(
    tmp_path: Path,
    fake_sandbox: FakeSandbox,
    monkeypatch: pytest.MonkeyPatch,
    *,
    key: str,
    passthrough: str | None,
    queued: bool,
) -> int:
    fleet_home: Path = tmp_path / "home"
    fleet_home.mkdir()
    (fleet_home / "squadra.toml").write_text(_TOML, encoding="utf-8")
    for var in ("FLEET_PROVIDER", "FLEET_TAG_PREFIX", "FLEET_BASE_BRANCH", "FLEET_DRY_RUN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    if passthrough is None:
        monkeypatch.delenv(DOCKER_ENV_PASSTHROUGH_ENV, raising=False)
    else:
        monkeypatch.setenv(DOCKER_ENV_PASSTHROUGH_ENV, passthrough)
    monkeypatch.setattr(config_module, "FLEET_MAX_RUNNERS", 10)

    def _build_sandbox(
        *, agent_env: Mapping[str, str] | None = None, passthrough: Sequence[str] = ()
    ) -> FakeSandbox:
        return fake_sandbox

    monkeypatch.setattr(supervisor, "ComposeSandbox", _build_sandbox)
    board: JsonFileBoard = JsonFileBoard(
        fake_board_path(fleet_home),
        states=load_config(fleet_home=fleet_home).states,
        claim_scope=ClaimScope.WHOLE_BOARD,
        parent_scope_ids=(),
    )
    if queued:
        board.add(5, "feat: claimable", Lifecycle.QUEUED)
    return cli.main(
        [
            "tick",
            "--dry-run",
            "--fleet-home",
            str(fleet_home),
            "--fleet-root",
            str(tmp_path / "fleet"),
        ]
    )


@pytest.mark.parametrize("queued", [False, True], ids=["empty-queue", "one-claimable"])
def test_a_blank_key_exits_3_whatever_the_board_holds(
    tmp_path: Path,
    fake_sandbox: FakeSandbox,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    queued: bool,
) -> None:
    rc: int = _dry_run(tmp_path, fake_sandbox, monkeypatch, key="", passthrough=None, queued=queued)
    assert rc == supervisor.DRY_RUN_CLAIMS_REFUSED_EXIT == 3
    out: str = capsys.readouterr().out
    assert "[dry-run] claims would be refused: no agent credential" in out


def test_a_host_that_can_claim_exits_0(
    tmp_path: Path,
    fake_sandbox: FakeSandbox,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc: int = _dry_run(
        tmp_path, fake_sandbox, monkeypatch, key="k", passthrough="AGENT_UID", queued=False
    )
    assert rc == 0
    assert "claims would be refused" not in capsys.readouterr().out


def test_a_bad_passthrough_exits_3(
    tmp_path: Path,
    fake_sandbox: FakeSandbox,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc: int = _dry_run(
        tmp_path, fake_sandbox, monkeypatch, key="k", passthrough="GPG_KEY_ID", queued=False
    )
    assert rc == 3
    out: str = capsys.readouterr().out
    assert "[dry-run] claims would be refused: FLEET_DOCKER_ENV_PASSTHROUGH refused" in out
    assert "GPG_KEY_ID" in out


def test_every_refusal_is_named(
    tmp_path: Path,
    fake_sandbox: FakeSandbox,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Every reason, not only the first: the operator fixes them in one pass.
    rc: int = _dry_run(
        tmp_path, fake_sandbox, monkeypatch, key="", passthrough="GPG_KEY_ID", queued=False
    )
    assert rc == 3
    out: str = capsys.readouterr().out
    assert out.count("[dry-run] claims would be refused:") == 2


def test_a_real_tick_with_a_blank_key_still_exits_0(
    tmp_path: Path,
    fake_sandbox: FakeSandbox,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Exit 3 is the dry run's alone; a real tick refused claims and did its duties.
    fleet_home: Path = tmp_path / "home"
    fleet_home.mkdir()
    (fleet_home / "squadra.toml").write_text(_TOML, encoding="utf-8")
    for var in ("FLEET_PROVIDER", "FLEET_TAG_PREFIX", "FLEET_BASE_BRANCH", "FLEET_DRY_RUN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.delenv(DOCKER_ENV_PASSTHROUGH_ENV, raising=False)

    def _build_sandbox(
        *, agent_env: Mapping[str, str] | None = None, passthrough: Sequence[str] = ()
    ) -> FakeSandbox:
        return fake_sandbox

    monkeypatch.setattr(supervisor, "ComposeSandbox", _build_sandbox)
    rc: int = cli.main(
        ["tick", "--fleet-home", str(fleet_home), "--fleet-root", str(tmp_path / "fleet")]
    )
    assert rc == 0
