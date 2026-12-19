"""A resumed exit writes its ending as decided, and its requeue only where the model allows.

Juval's ruling on PR #98's review (ledger N57): the ending (its kind, n, commits
and charge) stays as decided, but a Reaped ending's requeue is a model-gated
transition from the item's bucket *now*. It is written from ACTIVE or QUEUED; a
DONE item (delivered by hand) or a WITHDRAWN one (terminal, ADR-0004) gets a
refused requeue, reported per item, with no Reaped comment ("Requeued." would be
false). The rule is the model's, so every board shape makes the same writes:
ADO's adapter would reopen a Removed item, and GitHub's refuses to reopen a
closed issue, but neither is asked.

Each case: tick 1 decides the ending and stalls at the teardown; someone moves
the item to a bucket; tick 2 resumes the exit; tick 3 must not claim an item
left DONE or WITHDRAWN.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from squadra.board import BoardAccess
from squadra.config import SquadraConfig
from squadra.domain import Lifecycle, SandboxExited, SandboxRunning, SandboxStatus, Tags
from squadra.fake_board import JsonFileBoard
from squadra.remote_auth import RemoteAuthProbe
from squadra.status import FleetStatus, write
from squadra.supervisor import TickSeams, run_tick
from tests.helpers.board_fakes import (
    ADO_STATES_WITH_WITHDRAWN,
    AdoShapedFakeBoard,
    RecordingFileBoard,
)
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.github_stub import StubbedGitHubBoard, StubIssue
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.helpers.workspace_fakes import FakeWorkspace

TAGS: Tags = Tags()
ITEM: int = 7
TITLE: str = "feat: ship it"
PROJECT: str = f"squadra-test-fleet-increment-{ITEM}"
BUDGET: int = 3


@dataclass
class Shape:
    """A board shape, and an outsider's hand on the item's bucket."""

    board: BoardAccess
    move: Callable[[Lifecycle], None]
    labels: Callable[[], tuple[str, ...]]
    comments: Callable[[], list[str]]
    state_writes: Callable[[], list[Lifecycle]]


def _ado(start: Lifecycle) -> Shape:
    board = AdoShapedFakeBoard(states=ADO_STATES_WITH_WITHDRAWN, tags=TAGS)
    board.add(ITEM, TITLE, start, tags=(TAGS.claimed,))
    native: dict[Lifecycle, str] = {
        Lifecycle.QUEUED: "To Do",
        Lifecycle.ACTIVE: "Doing",
        Lifecycle.DONE: "Done",
        Lifecycle.WITHDRAWN: "Removed",
    }
    by_native: dict[str, Lifecycle] = {name: bucket for bucket, name in native.items()}

    def move(bucket: Lifecycle) -> None:
        board.items[ITEM].state = native[bucket]

    return Shape(
        board=board,
        move=move,
        labels=lambda: tuple(board.items[ITEM].tags_raw.replace(" ", "").split(";")),
        comments=lambda: list(board.comments.get(ITEM, [])),
        state_writes=lambda: [by_native[name] for _, name in board.state_writes],
    )


def _gh(start: Lifecycle) -> Shape:
    board = StubbedGitHubBoard(tags=TAGS)
    board.github.add(StubIssue(ITEM, TITLE, labels=[TAGS.claimed]))
    issue: StubIssue = board.github.issues[ITEM]

    def move(bucket: Lifecycle) -> None:
        match bucket:
            case Lifecycle.QUEUED | Lifecycle.ACTIVE:
                issue.is_open, issue.state_reason = True, None
                issue.status = "Todo" if bucket is Lifecycle.QUEUED else "In Progress"
            case Lifecycle.DONE:
                issue.is_open, issue.state_reason = False, "COMPLETED"
            case Lifecycle.WITHDRAWN:
                issue.is_open, issue.state_reason = False, "NOT_PLANNED"

    move(start)
    return Shape(
        board=board,
        move=move,
        labels=lambda: tuple(issue.labels),
        comments=lambda: list(issue.comments),
        state_writes=lambda: [state for _, state in board.state_writes],
    )


def _file(start: Lifecycle, path: Path) -> Shape:
    board = RecordingFileBoard(path, tags=TAGS)
    board.add(ITEM, TITLE, start, tags=(TAGS.claimed,))

    def move(bucket: Lifecycle) -> None:
        JsonFileBoard.set_state(board, ITEM, bucket)  # the outsider's write, not recorded

    return Shape(
        board=board,
        move=move,
        labels=lambda: tuple(
            tag for item in board.items_in_state(board.item_state(ITEM)) for tag in item.tags
        ),
        comments=lambda: list(board.comments.get(ITEM, [])),
        state_writes=lambda: [state for _, state in board.state_writes],
    )


@dataclass(frozen=True, slots=True)
class Trigger:
    """How an exit is decided: the item's bucket, its Attempt n and its container."""

    start: Lifecycle
    attempt: int
    container: SandboxStatus
    requeues: bool  # whether the ending writes a state at all


TRIGGERS: dict[str, Trigger] = {
    "reaped": Trigger(Lifecycle.ACTIVE, 1, SandboxExited(exit_code=1), requeues=True),
    "escalated": Trigger(Lifecycle.ACTIVE, BUDGET, SandboxExited(exit_code=1), requeues=False),
    "relinquished": Trigger(Lifecycle.WITHDRAWN, 1, SandboxRunning(), requeues=False),
}
SHAPES: tuple[str, ...] = ("ado", "gh", "file")
BUCKETS: tuple[Lifecycle, ...] = (
    Lifecycle.ACTIVE,
    Lifecycle.QUEUED,
    Lifecycle.DONE,
    Lifecycle.WITHDRAWN,
)


def _shape(name: str, start: Lifecycle, tmp_path: Path) -> Shape:
    match name:
        case "ado":
            return _ado(start)
        case "gh":
            return _gh(start)
        case _:
            return _file(start, tmp_path / "fake-board.json")


@dataclass(frozen=True, slots=True)
class Outcome:
    """What one case left: the comparable record across board shapes."""

    bucket: Lifecycle
    state_writes: tuple[Lifecycle, ...]
    comments: int
    claimed: bool


def _run(
    trigger: Trigger,
    bucket: Lifecycle,
    shape: Shape,
    config: SquadraConfig,
    make_status: Callable[..., FleetStatus],
    capsys: pytest.CaptureFixture[str],
) -> Outcome:
    branch: str = f"feat/increment-{ITEM}-ship-it" + (
        f"-a{trigger.attempt}" if trigger.attempt > 1 else ""
    )
    workspace: Path = config.workspace_dir / branch.replace("/", "+")
    write(
        make_status(
            issue_id=ITEM,
            runner_id=f"runner-{ITEM}-a{trigger.attempt}",
            branch=branch,
            workspace=str(workspace),
            phase="tdd",
            attempt=trigger.attempt,
            last_heartbeat=datetime.now(UTC).isoformat(timespec="seconds"),
        ),
        config.fleet_root,
    )
    workspace.mkdir(parents=True)
    sandbox = FakeSandbox()
    sandbox.seed(PROJECT, trigger.container)
    sandbox.fail_teardown.add(PROJECT)
    cleanup = FakeCleanup()
    seams = TickSeams(
        board=shape.board,
        sandbox=sandbox,
        cleanup=cleanup,
        workspace=FakeWorkspace(),
        remote_auth=lambda: RemoteAuthProbe(ok=True),
        auth_ok=lambda: True,
    )
    pending: Path = config.fleet_root / str(ITEM) / "pending-exit.json"

    assert run_tick(seams, config) == 0  # tick 1: decided, stalled at the teardown
    assert pending.is_file()
    assert shape.comments() == []
    sandbox.fail_teardown.clear()
    shape.move(bucket)

    assert run_tick(seams, config) == 0  # tick 2: resumed
    out: str = capsys.readouterr().out

    assert not pending.exists()
    assert cleanup.removed_workspaces == [workspace]
    assert (config.fleet_root / str(ITEM) / f"exit-{trigger.attempt}.json").is_file()
    refused: bool = trigger.requeues and bucket in (Lifecycle.DONE, Lifecycle.WITHDRAWN)
    assert (f"requeue refused for #{ITEM}" in out) == refused
    outcome = Outcome(
        bucket=shape.board.item_state(ITEM),
        state_writes=tuple(shape.state_writes()),
        comments=len(shape.comments()),
        claimed=TAGS.claimed in shape.labels(),
    )

    assert run_tick(seams, config) == 0  # tick 3
    if bucket in (Lifecycle.DONE, Lifecycle.WITHDRAWN):
        assert shape.board.item_state(ITEM) is bucket
        assert sandbox.launches == []
    return outcome


@pytest.mark.parametrize("bucket", BUCKETS, ids=[b.value for b in BUCKETS])
@pytest.mark.parametrize("ending", TRIGGERS)
def test_a_resumed_ending_is_the_same_on_every_board(
    ending: str,
    bucket: Lifecycle,
    tmp_path: Path,
    make_config: Callable[..., SquadraConfig],
    make_status: Callable[..., FleetStatus],
    capsys: pytest.CaptureFixture[str],
) -> None:
    trigger: Trigger = TRIGGERS[ending]
    outcomes: dict[str, Outcome] = {}
    for name in SHAPES:
        root: Path = tmp_path / name
        config: SquadraConfig = make_config(
            fleet_root=root / "fleet-root",
            workspace_dir=root / "workspaces",
            max_attempts=BUDGET,
        )
        shape: Shape = _shape(name, trigger.start, root)
        outcomes[name] = _run(trigger, bucket, shape, config, make_status, capsys)

    requeued: bool = trigger.requeues and bucket in (Lifecycle.ACTIVE, Lifecycle.QUEUED)
    expected = Outcome(
        bucket=Lifecycle.QUEUED if requeued else bucket,
        state_writes=(Lifecycle.QUEUED,) if requeued else (),
        comments=0 if trigger.requeues and not requeued else 1,
        claimed=False,
    )
    assert outcomes == dict.fromkeys(SHAPES, expected)
