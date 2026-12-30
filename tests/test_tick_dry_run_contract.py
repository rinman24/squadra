"""Contract test: the real ``squadra tick --dry-run`` honours claim scope and withdrawal.

End to end through the CLI: ``squadra tick --dry-run`` → ``supervisor.main`` →
``load_config`` (reading ``squadra.toml``) → ``build_seams(dry_run=True)`` →
``run_tick``. Only the provider substrates are replaced: ``build_board`` returns
an in-memory board fixture and ``ComposeSandbox`` an in-memory sandbox, so no
az / docker / git runs. Everything between them is production code.

The board fixture holds one item per scope case (WSQ1, WD18):

- #5 in scope, unblocked — the only item the tick may claim;
- #6 in scope, blocked on #5 — reported blocked;
- #7 out of scope, unblocked — reported out of scope, not blocked;
- #8 withdrawn, in scope — never claimed, never counted done;
- #9 in scope, behind withdrawn #8 — reported predecessor-withdrawn, not blocked;
- #40 merged, fleet-claimed, reparented out of scope — still finalizes;
- #41 crashed in flight, fleet-claimed, reparented out of scope — still reaped.

The runner cap is raised well above the candidate count so the claim budget
cannot mask a scope leak: if scope failed open, #7 would be claimed too, and if
withdrawal read as queued or done, #8 or #9 would be.
"""

from collections.abc import Callable, Mapping, Sequence
import copy
from pathlib import Path
import re

import pytest

from squadra import cli, supervisor
import squadra.config as config_module
from squadra.config import ClaimScope, SquadraConfig, load_config
from squadra.domain import IncrementRequest, Lifecycle, SandboxExited
from squadra.fake_board import (
    InjectedCrashError,
    JsonFileBoard,
    create_step_count,
    fake_board_path,
)
from squadra.increments import IncrementBoard
from squadra.status import FleetStatus, write
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox

# fake_board, make_issue, fake_sandbox, make_status are provided by tests/conftest.py

_ANCIENT: str = "2020-01-01T00:00:00+00:00"  # stale for any real clock
_MUTATING_CALLS: tuple[str, ...] = ("set_state", "add_tag", "remove_tag", "add_comment")
_IN_SCOPE_PARENT: int = 68
_OTHER_PARENT: int = 99


def _would(pattern: str, out: str) -> set[int]:
    """The item ids a ``[dry-run] WOULD …`` line names, for one line pattern."""
    return {int(found) for found in re.findall(pattern, out)}


def _reported_states(out: str) -> dict[int, str]:
    """Parse the tick's ``states={id: 'state', …}`` report line."""
    match = re.search(r"states=\{([^}]*)\}", out)
    assert match is not None, out
    return {int(k): v for k, v in re.findall(r"(\d+): '([a-z-]+)'", match.group(1))}


def test_tick_dry_run_claims_exactly_the_in_scope_unblocked_items(
    tmp_path: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fleet_home: Path = tmp_path / "home"
    fleet_root: Path = tmp_path / "fleet"
    fleet_home.mkdir()
    (fleet_home / "squadra.toml").write_text(
        '[fleet]\nname = "test-fleet"\n[board]\n'
        'provider = "ado"\n'
        # The seeded claims carry the pre-name default prefix (an upgrade, N34).
        'tag_prefix = "fleet:"\n'
        'claim_scope = "parents"\n'
        f"parent_scope_ids = [{_IN_SCOPE_PARENT}]\n",
        encoding="utf-8",
    )
    for var in ("FLEET_PROVIDER", "FLEET_TAG_PREFIX", "FLEET_BASE_BRANCH", "FLEET_DRY_RUN"):
        monkeypatch.delenv(var, raising=False)
    # A host that can claim: the dry run's exit certifies its pure claim
    # preconditions (N58, option C), and this test is about the plan.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("FLEET_DOCKER_ENV_PASSTHROUGH", raising=False)
    monkeypatch.setattr(config_module, "FLEET_MAX_RUNNERS", 10)

    # Queued candidates.
    make_issue(5, title="feat: in scope", parent_id=_IN_SCOPE_PARENT)
    make_issue(6, title="feat: blocked", parent_id=_IN_SCOPE_PARENT, predecessor_ids=(5,))
    make_issue(7, title="feat: not ours", parent_id=_OTHER_PARENT)
    make_issue(8, title="feat: withdrawn", state=Lifecycle.WITHDRAWN, parent_id=_IN_SCOPE_PARENT)
    make_issue(9, title="feat: stranded", parent_id=_IN_SCOPE_PARENT, predecessor_ids=(8,))
    # In flight, then reparented out of scope: merged (finalize) and crashed (reap).
    make_issue(
        40,
        title="feat: merged",
        state=Lifecycle.DONE,
        tags=["fleet:claimed"],
        parent_id=_OTHER_PARENT,
    )
    write(
        make_status(
            issue_id=40,
            runner_id="r-40",
            branch="feat/increment-40-merged",
            workspace=str(tmp_path / "home.workspaces" / "feat+increment-40-merged"),
        ),
        fleet_root,
    )
    fake_board.completed_prs["feat/increment-40-merged"] = "https://pr/40"
    make_issue(
        41,
        title="feat: example",
        state=Lifecycle.ACTIVE,
        tags=["fleet:claimed"],
        parent_id=_OTHER_PARENT,
    )
    workspace_41: str = str(tmp_path / "home.workspaces" / "feat+increment-41-example")
    write(make_status(phase="tdd", last_heartbeat=_ANCIENT, workspace=workspace_41), fleet_root)
    fake_sandbox.seed("squadra-test-fleet-increment-41", SandboxExited(exit_code=1))

    def _build_board(config: SquadraConfig) -> FakeBoard:
        # As the registry does: the adapter answers scope from squadra.toml's [board].
        fake_board.set_claim_scope(config.claim_scope, config.parent_scope_ids)
        return fake_board

    def _build_sandbox(
        *, agent_env: Mapping[str, str] | None = None, passthrough: Sequence[str] = ()
    ) -> FakeSandbox:
        return fake_sandbox

    monkeypatch.setattr(supervisor, "build_board", _build_board)
    monkeypatch.setattr(supervisor, "ComposeSandbox", _build_sandbox)
    issues_before = copy.deepcopy(fake_board.issues)

    rc: int = cli.main(
        ["tick", "--dry-run", "--fleet-home", str(fleet_home), "--fleet-root", str(fleet_root)]
    )

    assert rc == 0
    out: str = capsys.readouterr().out
    # The would-claim set is exactly the in-scope, unblocked items.
    assert _would(r"WOULD move #(\d+) to active", out) == {5}
    assert _would(r"WOULD launch sandbox squadra-test-fleet-increment-(\d+)", out) == {5}
    assert _would(r"WOULD add tag 'fleet:claimed' to #(\d+)", out) == {5}
    # Out of scope is reported as such, never as blocked; in-scope blocked stays blocked.
    states: dict[int, str] = _reported_states(out)
    assert states[5] == "claimable"
    assert states[6] == "blocked"
    assert states[7] == "out-of-scope"
    # Withdrawn is neither claimable nor done; its successor is stranded, not "blocked".
    assert 8 not in states
    assert states[9] == "predecessor-withdrawn"
    # The reparented in-flight items are still driven: #40 finalizes, #41 is reaped.
    assert states[40] == "finalizing"
    assert "WOULD delete every quarantine ref under refs/squadra/quarantine/40/" in out
    assert "WOULD remove tag 'fleet:claimed' from #40" in out
    assert states[41] == "agent-failed"
    assert "WOULD remove workspace" in out
    assert "WOULD move #41 to queued" in out
    # And it is still a dry run: nothing on the board changed.
    assert [call for call in fake_board.calls if call[0] in _MUTATING_CALLS] == []
    assert fake_board.issues == issues_before
    assert fake_sandbox.launches == []


# --- the registered fake provider: a crashed create is never claimed (ledger N8) ----

_FAKE_STATES_TOML: str = (
    "[board.states]\n"
    'queued = ["queued"]\n'
    'active = ["active"]\n'
    'done = ["done"]\n'
    'withdrawn = ["withdrawn"]\n'
)
_CRASHED_REQUEST: IncrementRequest = IncrementRequest("A:I2", _IN_SCOPE_PARENT, (5,), "I2", "b")


@pytest.mark.parametrize("scope", [ClaimScope.WHOLE_BOARD, ClaimScope.PARENTS])
@pytest.mark.parametrize("j", range(1, create_step_count(_CRASHED_REQUEST)))
def test_tick_dry_run_claims_nothing_new_after_a_crashed_create(
    tmp_path: Path,
    fake_sandbox: FakeSandbox,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    scope: ClaimScope,
    j: int,
) -> None:
    """Juval's test 1, end to end on ``provider = "fake"``: only ``build_board``'s file is real.

    Under ``"whole-board"`` a claim-time check on the parent link would not
    help: an unlinked queued item is claimable there. The partial item is in
    no bucket, so the tick never sees it under either scope.
    """
    fleet_home: Path = tmp_path / "home"
    fleet_home.mkdir()
    scope_ids: str = (
        f"parent_scope_ids = [{_IN_SCOPE_PARENT}]\n" if scope is ClaimScope.PARENTS else ""
    )
    (fleet_home / "squadra.toml").write_text(
        f'[fleet]\nname = "test-fleet"\n[board]\nprovider = "fake"\nclaim_scope = "{scope.value}"\n{scope_ids}{_FAKE_STATES_TOML}',
        encoding="utf-8",
    )
    for var in ("FLEET_PROVIDER", "FLEET_TAG_PREFIX", "FLEET_BASE_BRANCH", "FLEET_DRY_RUN"):
        monkeypatch.delenv(var, raising=False)
    # A host that can claim: the dry run's exit certifies its pure claim
    # preconditions (N58, option C), and this test is about the plan.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("FLEET_DOCKER_ENV_PASSTHROUGH", raising=False)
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
    board.add(4, "feat: delivered", Lifecycle.DONE, parent_id=_IN_SCOPE_PARENT)
    board.add(
        5, "feat: in scope", Lifecycle.QUEUED, parent_id=_IN_SCOPE_PARENT, predecessor_ids=(4,)
    )
    board.arm_create_fault(j)
    verbs: IncrementBoard = IncrementBoard(board, scope, (_IN_SCOPE_PARENT,))
    with pytest.raises(InjectedCrashError):
        verbs.queue_increment("A:I2", _IN_SCOPE_PARENT, (5,), "I2", "b")
    (partial,) = (record.item_id for record in board.items_with_origin())
    before: str = fake_board_path(fleet_home).read_text(encoding="utf-8")

    rc: int = cli.main(
        [
            "tick",
            "--dry-run",
            "--fleet-home",
            str(fleet_home),
            "--fleet-root",
            str(tmp_path / "fleet"),
        ]
    )

    assert rc == 0
    out: str = capsys.readouterr().out
    assert _would(r"WOULD move #(\d+) to active", out) == {5}
    assert partial not in _reported_states(out)
    assert fake_board_path(fleet_home).read_text(encoding="utf-8") == before
    assert fake_sandbox.launches == []
