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
from tests.helpers.github_stub import REPOSITORY, StubbedGitHubBoard, StubIssue, StubPull
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.helpers.workspace_fakes import FakeWorkspace

TAGS: Tags = Tags()
ITEM: int = 7
TITLE: str = "feat: ship it"
PROJECT: str = f"squadra-test-fleet-increment-{ITEM}"
BUDGET: int = 3
PR_URL: str = "https://example.invalid/pr/9"


@dataclass
class Shape:
    """A board shape, and an outsider's hand on the item's bucket."""

    board: BoardAccess
    move: Callable[[Lifecycle], None]
    labels: Callable[[], tuple[str, ...]]
    comments: Callable[[], list[str]]
    state_writes: Callable[[], list[Lifecycle]]
    merge: Callable[[str], None]  # the branch's PR completes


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
        merge=lambda branch: board.seed_pr(branch, PR_URL),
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
        # The adapter memoizes its listing until its own next write; each real tick
        # runs in a fresh process, so an outsider's change must not hide behind it.
        board._listing = None  # pyright: ignore[reportPrivateUsage]

    move(start)
    return Shape(
        board=board,
        move=move,
        labels=lambda: tuple(issue.labels),
        comments=lambda: list(issue.comments),
        state_writes=lambda: [state for _, state in board.state_writes],
        merge=lambda branch: board.github.pulls.append(
            StubPull(f"{REPOSITORY.split('/')[0]}:{branch}", "main", PR_URL, merged=True)
        ),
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
        merge=lambda branch: board.seed_pr(branch, PR_URL),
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
    *,
    merge: bool = True,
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
        claim_preconditions=lambda: (),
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

    record: Path = config.fleet_root / str(ITEM) / f"exit-{trigger.attempt}.json"
    written: bytes = record.read_bytes()
    handed_to_finalize: bool = merge and trigger.requeues and bucket is Lifecycle.DONE
    if handed_to_finalize:
        shape.merge(branch)

    assert run_tick(seams, config) == 0  # tick 3
    assert not pending.exists()  # no second exit, for any case
    assert record.read_bytes() == written  # rule 5: kept, never rewritten
    if handed_to_finalize:
        # The claim passed to finalize, which runs once the PR merges (Juval, round two).
        assert cleanup.deleted_quarantines == [ITEM]
        assert not any(TAGS.is_fleet_tag(tag) for tag in shape.labels())
    elif bucket in (Lifecycle.DONE, Lifecycle.WITHDRAWN):
        # Escalated and Relinquished hand the refs to a human; nothing finalizes them.
        assert cleanup.deleted_quarantines == []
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
        # Only a Reaped ending on a hand-delivered item keeps it: finalize is its
        # only successor (Juval, N57, round two; his 12-19 cell was wrong).
        claimed=trigger.requeues and bucket is Lifecycle.DONE,
    )
    assert outcomes == dict.fromkeys(SHAPES, expected)


@pytest.mark.parametrize("name", SHAPES)
def test_a_hand_delivered_reaped_item_moved_back_to_active_starts_no_second_exit(
    name: str,
    tmp_path: Path,
    make_config: Callable[..., SquadraConfig],
    make_status: Callable[..., FleetStatus],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The park hazard: a Reaped ending kept on DONE writes no ``failed`` park, so a
    # later DONE -> ACTIVE (the model allows it) is not crash evidence for a second
    # exit that would re-import from a removed workspace and rewrite the record.
    trigger: Trigger = TRIGGERS["reaped"]
    config: SquadraConfig = make_config(
        fleet_root=tmp_path / "fleet-root", workspace_dir=tmp_path / "workspaces"
    )
    shape: Shape = _shape(name, trigger.start, tmp_path)
    _run(trigger, Lifecycle.DONE, shape, config, make_status, capsys, merge=False)
    assert TAGS.claimed in shape.labels()  # awaiting its PR, still the fleet's
    record: Path = config.fleet_root / str(ITEM) / "exit-1.json"
    written: bytes = record.read_bytes()
    comments: list[str] = shape.comments()
    shape.move(Lifecycle.ACTIVE)

    _run_tick_over(shape, config)

    # No second exit: it would end in the same tick, requeue the item and comment.
    assert shape.board.item_state(ITEM) is Lifecycle.ACTIVE
    assert shape.comments() == comments
    assert TAGS.claimed in shape.labels()
    assert not (config.fleet_root / str(ITEM) / "pending-exit.json").exists()
    assert record.read_bytes() == written


def _run_tick_over(shape: Shape, config: SquadraConfig) -> None:
    sandbox = FakeSandbox()
    seams = TickSeams(
        board=shape.board,
        sandbox=sandbox,
        cleanup=FakeCleanup(),
        workspace=FakeWorkspace(),
        remote_auth=lambda: RemoteAuthProbe(ok=True),
        claim_preconditions=lambda: (),
        auth_ok=lambda: True,
    )
    assert run_tick(seams, config) == 0


def test_on_ado_a_close_landing_during_the_requeue_is_overwritten_residual_a(
    tmp_path: Path,
    make_config: Callable[..., SquadraConfig],
    make_status: Callable[..., FleetStatus],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Residual (a), pinned so it isn't forgotten (Juval, N57, round three): ADO has
    # no conditional write (N10), so a close landing between the gather and the
    # requeue's write is overwritten. GitHub refuses it instead (the N25 contract).
    shape: Shape = _ado(Lifecycle.ACTIVE)
    board = shape.board
    assert isinstance(board, AdoShapedFakeBoard)
    write_state: Callable[[int, Lifecycle], None] = board.set_state

    def _closed_first(item_id: int, state: Lifecycle) -> None:
        shape.move(Lifecycle.DONE)  # a human, in the window
        write_state(item_id, state)

    config: SquadraConfig = make_config(
        fleet_root=tmp_path / "fleet-root", workspace_dir=tmp_path / "workspaces"
    )
    board.set_state = _closed_first  # type: ignore[method-assign]
    outcome: Outcome = _run(
        TRIGGERS["reaped"], Lifecycle.ACTIVE, shape, config, make_status, capsys
    )

    # The requeue overwrote the human's Done, and the Reaped text was posted.
    assert outcome.state_writes == (Lifecycle.QUEUED,)
    assert outcome.bucket is Lifecycle.QUEUED
    assert outcome.comments == 1
