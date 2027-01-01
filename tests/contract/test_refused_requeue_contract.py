"""A closed GitHub issue is never reopened, and the tick goes on (ledger N20, ruling 6).

The real ``run_tick`` drives the GitHub adapter over its stubbed transport. Each
case closes an issue *within* the tick, after the gather read it open and
before the supervisor writes its state: the requeue of a reaped run, the
rollback of a failed launch, and the claim itself. GitHub's ``set_state``
refuses (``StateWriteRefusedError``); the supervisor reports the refusal for
that item and goes on, so a second item in the same tick is still claimed.
Every close reason is covered, the reasonless close included.
"""

from collections.abc import Callable
import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest

from squadra.config import SquadraConfig
from squadra.domain import Lifecycle, SandboxExited
from squadra.remote_auth import RemoteAuthProbe
from squadra.status import FleetStatus, load, write
from squadra.supervisor import TickSeams, run_tick
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.github_stub import REPOSITORY, StubbedGitHubBoard, StubIssue, StubPull
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.helpers.workspace_fakes import FakeWorkspace

# fleet_root + make_config + make_status come from the repo-root tests/conftest.py.

# GitHub's spelling of every close reason, and the reasonless close.
CLOSE_REASONS: tuple[str | None, ...] = ("COMPLETED", "NOT_PLANNED", "DUPLICATE", None)
CLOSING: int = 7
BYSTANDER: int = 8


class ClosesMidTick(StubbedGitHubBoard):
    """The adapter over a stub where a human closes one issue as the tick drops its claim tag."""

    def __init__(self, reason: str | None) -> None:
        """Close issue :data:`CLOSING` with ``reason`` on its next tag removal."""
        super().__init__()
        self.reason: str | None = reason

    def remove_tag(self, item_id: int, tag: str) -> None:
        """Remove the tag, then close the issue: the window before the requeue's write."""
        super().remove_tag(item_id, tag)
        if item_id == CLOSING:
            close(self, CLOSING, self.reason)


class ClosesAtRequeue(StubbedGitHubBoard):
    """The adapter over a stub where a human closes one issue just before its requeue lands.

    Since N57's round three the requeue is the first write of a Reaped ending,
    so the window between the gather and the requeue is the state write itself.
    """

    def __init__(self, reason: str | None) -> None:
        """Close issue :data:`CLOSING` with ``reason`` when its requeue is written."""
        super().__init__()
        self.reason: str | None = reason

    def set_state(self, item_id: int, state: Lifecycle) -> None:
        """Close the issue, then write: GitHub refuses the write to a closed issue."""
        if item_id == CLOSING and state is Lifecycle.QUEUED:
            close(self, CLOSING, self.reason)
        super().set_state(item_id, state)


def close(board: StubbedGitHubBoard, item_id: int, reason: str | None) -> None:
    """Close one stub issue with ``reason``, as a human does on github.com."""
    issue: StubIssue = board.github.issues[item_id]
    issue.is_open = False
    issue.state_reason = reason


def _seams(board: StubbedGitHubBoard, sandbox: FakeSandbox, **overrides: object) -> TickSeams:
    return dataclasses.replace(
        TickSeams(
            board=board,
            sandbox=sandbox,
            cleanup=FakeCleanup(),
            workspace=FakeWorkspace(),
            remote_auth=lambda: RemoteAuthProbe(ok=True),
            claim_preconditions=lambda: (),
            auth_ok=lambda: True,
        ),
        **overrides,  # type: ignore[arg-type]
    )


def _seed_bystander(board: StubbedGitHubBoard) -> None:
    board.github.add(StubIssue(BYSTANDER, "feat: the other one", status="Todo"))


def _claimed(board: StubbedGitHubBoard, item_id: int) -> bool:
    return board.item_state(item_id) is Lifecycle.ACTIVE and "fleet:claimed" in (
        board.github.issues[item_id].labels
    )


@pytest.mark.parametrize("reason", CLOSE_REASONS)
def test_a_requeue_that_finds_the_issue_closed_is_reported_and_the_tick_goes_on(
    reason: str | None,
    fleet_root: Path,
    make_config: Callable[..., SquadraConfig],
    make_status: Callable[..., FleetStatus],
    capsys: pytest.CaptureFixture[str],
) -> None:
    board = ClosesAtRequeue(reason)
    board.github.add(
        StubIssue(CLOSING, "feat: ship it", status="In Progress", labels=["fleet:claimed"])
    )
    _seed_bystander(board)
    branch: str = f"feat/increment-{CLOSING}-ship-it"
    write(
        make_status(
            issue_id=CLOSING,
            runner_id=f"runner-{CLOSING}-a1",
            branch=branch,
            phase="tdd",
            last_heartbeat=datetime.now(UTC).isoformat(timespec="seconds"),
        ),
        fleet_root,
    )
    sandbox = FakeSandbox()
    sandbox.seed(
        f"squadra-test-fleet-increment-{CLOSING}", SandboxExited(exit_code=1)
    )  # a crash: retry

    cleanup = FakeCleanup()
    seams: TickSeams = _seams(board, sandbox, cleanup=cleanup)
    config: SquadraConfig = make_config(fleet_root=fleet_root, cap=2)
    pending: Path = fleet_root / str(CLOSING) / "pending-exit.json"
    record: Path = fleet_root / str(CLOSING) / "exit-1.json"

    assert run_tick(seams, config) == 0

    issue: StubIssue = board.github.issues[CLOSING]
    assert not issue.is_open and issue.state_reason == reason  # never reopened
    assert (CLOSING, Lifecycle.QUEUED) not in board.state_writes
    assert CLOSING not in board.comments  # no Reaped: it was not requeued
    assert f"squadra-test-fleet-increment-{CLOSING}" in sandbox.teardowns
    assert f"requeue refused for #{CLOSING}" in capsys.readouterr().out
    assert _claimed(board, BYSTANDER)  # the tick went on
    # The board's refusal doesn't say where the item went: nothing more is written,
    # and the pending exit stays for next tick's bucket (Juval, N57, round three).
    assert "fleet:claimed" in issue.labels
    assert load(CLOSING, fleet_root).last_error is None
    assert pending.is_file()
    written: bytes = record.read_bytes()

    assert run_tick(seams, config) == 0  # tick 2: the bucket now decides

    assert not pending.exists()
    assert CLOSING not in board.comments
    assert record.read_bytes() == written
    assert load(CLOSING, fleet_root).last_error is not None  # the ending, written now
    if reason == "COMPLETED":  # DONE: finalize is the successor
        assert "fleet:claimed" in issue.labels
        assert load(CLOSING, fleet_root).parked_state is None
        board.github.pulls.append(
            StubPull(f"{REPOSITORY.split('/')[0]}:{branch}", "main", "https://pr/7", merged=True)
        )
        assert run_tick(seams, config) == 0  # tick 3: the PR merged
        assert cleanup.deleted_quarantines == [CLOSING]
    else:  # WITHDRAWN: dropped, and no Relinquish over the ended exit
        assert "fleet:claimed" not in issue.labels
        assert run_tick(seams, config) == 0
        assert CLOSING not in board.comments
        assert record.read_bytes() == written


@pytest.mark.parametrize("reason", CLOSE_REASONS)
def test_a_rollback_that_finds_the_issue_closed_is_reported_and_the_tick_goes_on(
    reason: str | None,
    fleet_root: Path,
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    board = ClosesMidTick(reason)
    board.github.add(StubIssue(CLOSING, "feat: ship it", status="Todo"))
    _seed_bystander(board)
    sandbox = FakeSandbox()
    sandbox.fail_launch.add(f"squadra-test-fleet-increment-{CLOSING}")

    assert run_tick(_seams(board, sandbox), make_config(fleet_root=fleet_root, cap=1)) == 0

    issue: StubIssue = board.github.issues[CLOSING]
    assert not issue.is_open and issue.state_reason == reason
    assert board.state_writes.count((CLOSING, Lifecycle.QUEUED)) == 0
    assert "fleet:claimed" not in issue.labels
    assert len(board.comments[CLOSING]) == 1  # the Claimed comment only, no RolledBack
    assert f"rollback refused for #{CLOSING}" in capsys.readouterr().out
    assert _claimed(board, BYSTANDER)  # the failed launch spent no budget


@pytest.mark.parametrize("reason", CLOSE_REASONS)
def test_a_claim_that_finds_the_issue_closed_is_reported_and_the_tick_goes_on(
    reason: str | None,
    fleet_root: Path,
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    board = StubbedGitHubBoard()
    board.github.add(StubIssue(CLOSING, "feat: ship it", status="Todo"))
    _seed_bystander(board)
    sandbox = FakeSandbox()

    def closes_while_injecting(workspace: Path, context: object) -> Path:
        # The context write is the claim's last step before its state write.
        if f"increment-{CLOSING}-" in str(workspace):
            close(board, CLOSING, reason)
        return workspace

    seams: TickSeams = _seams(board, sandbox, write_context=closes_while_injecting)
    assert run_tick(seams, make_config(fleet_root=fleet_root, cap=1)) == 0

    issue: StubIssue = board.github.issues[CLOSING]
    assert not issue.is_open and issue.state_reason == reason
    assert "fleet:claimed" not in issue.labels
    assert CLOSING not in board.comments
    assert not any(
        spec.project == f"squadra-test-fleet-increment-{CLOSING}" for spec in sandbox.launches
    )
    assert f"claim refused for #{CLOSING}" in capsys.readouterr().out
    assert _claimed(board, BYSTANDER)
