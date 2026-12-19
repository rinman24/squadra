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
import json
from pathlib import Path

import pytest

from squadra.config import SquadraConfig
from squadra.domain import (
    Ending,
    FailureEdge,
    Lifecycle,
    PendingExit,
    SandboxRunning,
    pending_exit_as_json,
)
from squadra.status import FleetStatus, write
from squadra.supervisor import TickSeams, run_tick
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox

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
