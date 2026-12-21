"""The exits' two guards key on one rule: still the fleet's, and may still be up (N57).

Juval's ruling on PR #98's review items 2 and 3. Since #98 an item with a
pending exit is the fleet's whether or not it still carries ``claimed`` (a
relinquish and a reap drop it before the pending exit is deleted). So:

- ``workspace_record_refusal`` (N45: the guard covers what is deleted) runs for
  every item the exits may act on, claimed or with a pending exit, in every
  bucket; a bad recorded branch sets the item aside and nothing is torn down or
  removed for it.
- The runner cap counts an item whose pending-exit file exists, readable or
  not, in every bucket: its containers may be up until its teardown has worked.
  A refusal never changes the count.
"""

from collections.abc import Callable
from datetime import UTC, datetime
import json
from pathlib import Path

import pytest

from squadra.config import SquadraConfig
from squadra.domain import (
    Ending,
    FailureEdge,
    Lifecycle,
    PendingExit,
    SandboxExited,
    SandboxRunning,
    pending_exit_as_json,
)
from squadra.status import FleetStatus, write
from squadra.supervisor import TickSeams, run_tick
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.helpers.workspace_fakes import FakeWorkspace

ITEM: int = 7
PROJECT: str = f"squadra-test-fleet-increment-{ITEM}"
BUCKETS: tuple[Lifecycle, ...] = (
    Lifecycle.QUEUED,
    Lifecycle.ACTIVE,
    Lifecycle.DONE,
    Lifecycle.WITHDRAWN,
)
STALLED = PendingExit(
    ending=Ending.REAPED, attempt=1, edge=FailureEdge.AGENT_CRASH, attempt_budget=3
)


def _write_pending(fleet_root: Path, raw: str) -> Path:
    path: Path = fleet_root / str(ITEM) / "pending-exit.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(raw)
    return path


_VALID: str = json.dumps(pending_exit_as_json(STALLED))


@pytest.mark.parametrize(
    "branch",
    [
        pytest.param("..", id="dot-dot"),
        pytest.param(".", id="dot"),
        pytest.param("", id="empty"),
        pytest.param("feat/a\x00b", id="nul"),
        pytest.param("feat/escape", id="symlink-outside"),
    ],
)
@pytest.mark.parametrize("claimed", [True, False], ids=["claimed", "unclaimed"])
@pytest.mark.parametrize("bucket", BUCKETS, ids=[b.value for b in BUCKETS])
def test_a_pending_exit_never_removes_a_workspace_its_record_does_not_name(
    bucket: Lifecycle,
    claimed: bool,
    branch: str,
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
    config: SquadraConfig = make_config()
    make_issue(ITEM, title="x", state=bucket, tags=["fleet:claimed"] if claimed else [])
    write(
        make_status(
            issue_id=ITEM,
            branch=branch,
            workspace=str(config.workspace_dir / "feat+increment-7-x"),
        ),
        fleet_root,
    )
    pending: Path = _write_pending(fleet_root, _VALID)
    fake_sandbox.seed(PROJECT, SandboxRunning())
    sentinel: Path = config.workspace_dir.parent / "sentinel"
    sentinel.parent.mkdir(parents=True, exist_ok=True)
    sentinel.write_text("keep\n")
    if branch == "feat/escape":
        # The branch names a directory under workspace_dir that resolves outside it.
        config.workspace_dir.mkdir(parents=True, exist_ok=True)
        (config.workspace_dir / "feat+escape").symlink_to(sentinel.parent)

    assert run_tick(make_seams(), config) == 0

    assert f"#{ITEM} left alone this tick — " in capsys.readouterr().out
    assert fake_cleanup.removed_workspaces == []
    assert fake_sandbox.teardowns == []
    assert fake_board.comments.get(ITEM, []) == []
    assert pending.is_file()
    assert sentinel.read_text() == "keep\n"


@pytest.mark.parametrize("readable", [True, False], ids=["readable", "unreadable"])
@pytest.mark.parametrize("claimed", [True, False], ids=["claimed", "unclaimed"])
@pytest.mark.parametrize("bucket", BUCKETS, ids=[b.value for b in BUCKETS])
def test_a_pending_exit_counts_against_the_runner_cap_readable_or_not(
    bucket: Lifecycle,
    claimed: bool,
    readable: bool,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fleet_root: Path,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # cap 1: #7's pending exit (its teardown keeps failing, so its containers may
    # be up) fills it, whether the file reads or is refused; #50 is not claimed,
    # and the claim path's auth probe is never paid.
    make_issue(ITEM, title="x", state=bucket, tags=["fleet:claimed"] if claimed else [])
    make_issue(50, title="feat: next")
    _write_pending(fleet_root, _VALID if readable else '{"ending": "finalized"}')
    fake_sandbox.seed(PROJECT, SandboxRunning())
    fake_sandbox.fail_teardown.add(PROJECT)
    probes: list[str] = []

    def _auth() -> bool:
        probes.append("claude")
        return True

    assert run_tick(make_seams(auth_ok=_auth), make_config(cap=1)) == 0

    assert fake_sandbox.launches == []
    assert fake_board.item_state(50) == Lifecycle.QUEUED
    assert probes == []


ORPHAN: int = 99


@pytest.mark.parametrize("readable", [True, False], ids=["readable", "unreadable"])
def test_a_pending_exit_whose_item_left_every_listing_still_counts_and_is_reported(
    readable: bool,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    fleet_root: Path,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # #99's item was deleted (or moved off the project) while its exit was pending:
    # its containers may still be up, so it fills cap 1, and it is reported every
    # tick; nothing is torn down, imported or removed for it (Juval, N57, round three).
    make_issue(50, title="feat: next")
    path: Path = fleet_root / str(ORPHAN) / "pending-exit.json"
    path.parent.mkdir(parents=True)
    path.write_text(_VALID if readable else "{")
    probes: list[str] = []

    def _auth() -> bool:
        probes.append("claude")
        return True

    for _ in range(2):
        assert run_tick(make_seams(auth_ok=_auth), make_config(cap=1)) == 0
        out: str = capsys.readouterr().out
        assert f"#{ORPHAN} has a pending exit but is in no board listing" in out

    assert fake_sandbox.launches == []
    assert fake_board.item_state(50) == Lifecycle.QUEUED
    assert probes == []
    assert fake_sandbox.teardowns == []
    assert fake_cleanup.removed_workspaces == []
    assert path.exists()


def test_a_listed_item_with_a_pending_exit_counts_once(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fleet_root: Path,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # cap 2: #7 (listed, its exit pending, teardown failing) takes one slot, not two,
    # so #50 is claimed.
    make_issue(ITEM, title="x", state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    make_issue(50, title="feat: next")
    _write_pending(fleet_root, _VALID)
    fake_sandbox.seed(PROJECT, SandboxRunning())
    fake_sandbox.fail_teardown.add(PROJECT)

    assert run_tick(make_seams(), make_config(cap=2)) == 0

    assert fake_board.item_state(50) == Lifecycle.ACTIVE


# --- a resumed exit, with one input changed between ticks (Juval, N57, round three) --
#
# Each row changes one thing the view reads between the tick that decided the
# exit (and stalled at its teardown) and the tick that resumes it. The ending,
# n and edge are decided then; the workspace the exit imports from and removes
# must be the one made at the claim.

_CLAIM_WORKSPACE: str = "feat+increment-7-x"
_ENDING_WRITES: list[tuple[str, object]] = [
    ("set_state", Lifecycle.QUEUED),
    ("remove_tag", "fleet:claimed"),
    ("add_comment", "Reaped"),
]


def _drop_claimed(board: FakeBoard) -> None:
    board.issues[ITEM].tags.remove("fleet:claimed")


def _add_other_tag(board: FakeBoard) -> None:
    board.issues[ITEM].tags.append("area:billing")


def _edit_title(board: FakeBoard) -> None:
    board.issues[ITEM].title = "feat: renamed"


def _unchanged(_board: FakeBoard) -> None:
    pass


@pytest.mark.parametrize(
    ("change", "with_status"),
    [
        pytest.param(_unchanged, True, id="unchanged"),
        pytest.param(_drop_claimed, True, id="claimed-removed"),
        pytest.param(_add_other_tag, True, id="other-tag-added"),
        pytest.param(_edit_title, True, id="title-edited-with-status"),
        pytest.param(
            _edit_title,
            False,
            id="title-edited-no-status",
            marks=pytest.mark.xfail(strict=True, reason="SQ10 claim record (N57 round three)"),
        ),
    ],
)
def test_a_resumed_exit_acts_on_what_was_decided_and_the_claims_workspace(
    change: Callable[[FakeBoard], None],
    with_status: bool,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    fake_workspace: FakeWorkspace,
    fleet_root: Path,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    config: SquadraConfig = make_config()
    workspace: Path = config.workspace_dir / _CLAIM_WORKSPACE
    make_issue(ITEM, title="x", state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    if with_status:
        write(
            make_status(
                issue_id=ITEM,
                branch="feat/increment-7-x",
                workspace=str(workspace),
                phase="tdd",
                last_heartbeat=datetime.now(UTC).isoformat(timespec="seconds"),
            ),
            fleet_root,
        )
    fake_sandbox.seed(PROJECT, SandboxExited(exit_code=1))
    fake_sandbox.fail_teardown.add(PROJECT)
    seams: TickSeams = make_seams()

    assert run_tick(seams, config) == 0  # decided (Reaped), stalled at the teardown
    assert (fleet_root / str(ITEM) / "pending-exit.json").is_file()
    fake_sandbox.fail_teardown.clear()
    change(fake_board)
    before: int = len(fake_board.calls)

    assert run_tick(seams, config) == 0  # resumed

    record: dict[str, object] = json.loads(
        (fleet_root / str(ITEM) / "exit-1.json").read_text(encoding="utf-8")
    )
    assert (record["ending"], record["attempt"], record["edge"]) == ("reaped", 1, "agent-crash")
    assert fake_workspace.imported[-1][3] == workspace
    assert fake_cleanup.removed_workspaces == [workspace]
    writes: list[tuple[str, object]] = [
        (op, type(payload).__name__ if op == "add_comment" else payload)
        for op, item_id, payload in fake_board.calls[before:]
        if item_id == ITEM and op in ("set_state", "add_tag", "remove_tag", "add_comment")
    ]
    assert writes == _ENDING_WRITES

    assert run_tick(seams, config) == 0  # no second exit (the requeued item may be claimed)
    assert [type(c).__name__ for c in fake_board.comments[ITEM]].count("Reaped") == 1
