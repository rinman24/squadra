"""Engine-driven tick: the claim/launch path + the cross-increment claim budget (F4).

Claim parity with the legacy claim pass (id-order, cap, predecessor/parent-scope
gating, the state→tag→comment protocol, rollback) plus the new commit-only setup:
the supervisor fetches, records the base commit, makes the Attempt's workspace and injects the
read-only ``increment.json`` context *before* launching the sandbox (ADR-0002 §§1–2).
The claim budget stays orchestrator-side over the engine's ``SignalClaimable`` set.
"""

from collections.abc import Callable
from datetime import UTC, datetime
import fcntl
from pathlib import Path
import subprocess

import pytest

from squadra.board import StateWriteRefusedError
from squadra.config import ClaimScope, SquadraConfig
from squadra.constants import SUPERVISOR_LOCK_FILENAME
from squadra.domain import (
    AttemptBudgetExhausted,
    Claimed,
    Lifecycle,
    RolledBack,
    WorkItemLinks,
)
from squadra.remote_auth import RemoteAuthProbe
from squadra.status import FleetStatus, write
from squadra.supervisor import CLAIMED_AT_FILENAME, TickSeams, run_tick
from squadra.workspace import BaseCommit, WorkspaceCreateResult
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.helpers.workspace_fakes import FAKE_BASE, FakeWorkspace

# fleet_root, make_status, fake_board, make_issue, fake_sandbox, fake_cleanup,
# fake_workspace, make_seams, make_config are provided by tests/conftest.py


def test_tick_skips_when_lock_held(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5)
    config: SquadraConfig = make_config()
    fleet_root.mkdir(parents=True)
    with (fleet_root / SUPERVISOR_LOCK_FILENAME).open("w") as holder:
        fcntl.flock(holder.fileno(), fcntl.LOCK_EX)
        assert run_tick(make_seams(), config) == 0
    assert fake_board.calls == []
    assert fake_sandbox.launches == []


def test_claims_unblocked_up_to_cap_in_id_order(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(7)
    make_issue(5, title="feat: add scope revocation")
    make_issue(6)

    assert run_tick(make_seams(), make_config()) == 0  # cap 2

    # The two lowest ids are claimed; #7 stays queued (budget exhausted).
    assert fake_board.item_state(5) == Lifecycle.ACTIVE
    assert fake_board.item_state(6) == Lifecycle.ACTIVE
    assert fake_board.item_state(7) == Lifecycle.QUEUED
    assert "fleet:claimed" in fake_board.issues[5].tags
    assert any(
        isinstance(event, Claimed) and event.runner_id == "runner-5-a1"
        for event in fake_board.comments[5]
    )
    # One sandbox launched per claim, in id order.
    assert [spec.item_id for spec in fake_sandbox.launches] == [5, 6]


def test_inflight_claimed_issue_counts_against_cap(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(4, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(issue_id=4, runner_id="runner-4-a1", last_heartbeat=_now()), fleet_root)
    from squadra.domain import SandboxRunning  # noqa: PLC0415

    fake_sandbox.seed("squadra-test-fleet-increment-4", SandboxRunning())
    make_issue(5)
    make_issue(6)

    assert run_tick(make_seams(), make_config()) == 0  # cap 2, one inflight -> budget 1

    # Only one new claim fits.
    new_claims = [i for i in (5, 6) if fake_board.item_state(i) == Lifecycle.ACTIVE]
    assert new_claims == [5]


def test_human_active_issue_does_not_count_against_cap(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(4, state=Lifecycle.ACTIVE)  # a human moved this; no fleet:claimed tag
    make_issue(5)
    make_issue(6)

    assert run_tick(make_seams(), make_config()) == 0  # cap 2, no fleet inflight

    assert fake_board.item_state(5) == Lifecycle.ACTIVE
    assert fake_board.item_state(6) == Lifecycle.ACTIVE


def test_blocked_issue_is_skipped_until_predecessors_done(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(4, state=Lifecycle.ACTIVE)  # predecessor still in flight (not done)
    make_issue(5, predecessor_ids=(4,))
    make_issue(6, predecessor_ids=(3,))
    make_issue(3, state=Lifecycle.DONE)

    assert run_tick(make_seams(), make_config()) == 0

    assert fake_board.item_state(5) == Lifecycle.QUEUED  # blocked
    assert fake_board.item_state(6) == Lifecycle.ACTIVE  # unblocked, claimed


def test_withdrawn_items_and_their_successors_are_never_claimed(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_issue(3, state=Lifecycle.WITHDRAWN)
    make_issue(4, state=Lifecycle.ACTIVE)  # in flight
    make_issue(5, predecessor_ids=(3,))  # behind a withdrawn predecessor
    make_issue(6, predecessor_ids=(3, 4))  # withdrawn outranks in flight
    make_issue(7, predecessor_ids=(4,))  # plainly blocked

    assert run_tick(make_seams(), make_config()) == 0

    for item_id in (3, 5, 6, 7):
        assert fake_board.item_state(item_id) is not Lifecycle.ACTIVE
    out: str = capsys.readouterr().out
    # A withdrawn predecessor is never done and gets its own reason, not "blocked".
    assert "5: 'predecessor-withdrawn'" in out
    assert "6: 'predecessor-withdrawn'" in out
    assert "7: 'blocked'" in out
    # The withdrawn item itself is not a fleet candidate at all.
    assert "3: " not in out.split("states=", 1)[1].split("}", 1)[0]


def test_fleet_tagged_queued_issue_is_never_claimed(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5, tags=["fleet:failed"])  # already escalated -> terminal, never re-driven
    assert run_tick(make_seams(), make_config()) == 0
    assert fake_sandbox.launches == []
    assert fake_board.item_state(5) == Lifecycle.QUEUED


def test_claim_records_base_then_creates_workspace_and_injects_context_before_launch(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_workspace: FakeWorkspace,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    tmp_path: Path,
) -> None:
    make_issue(5, title="feat: add scope revocation", predecessor_ids=(3,))
    make_issue(3, state=Lifecycle.DONE)
    config: SquadraConfig = make_config(fleet_home=tmp_path)

    contexts: list[tuple[Path, int]] = []
    order: list[str] = []
    base_written: list[tuple[int, str]] = []

    def _record_base(item_id: int, _root: Path, sha: str) -> None:
        order.append(f"base-commit (creates so far: {len(fake_workspace.created)})")
        base_written.append((item_id, sha))

    def _record_context(workspace: Path, context: object) -> Path:
        from squadra.domain import IncrementContext  # noqa: PLC0415

        assert isinstance(context, IncrementContext)
        contexts.append((workspace, context.issue_id))
        return workspace / ".squadra" / "increment.json"

    seams = make_seams(write_context=_record_context, write_base_commit=_record_base)
    assert run_tick(seams, config) == 0

    branch = "feat/increment-5-add-scope-revocation"
    expected_ws = config.workspace_dir / branch.replace("/", "+")
    # Workspaces live outside FLEET_HOME, in its sibling <FLEET_HOME>.workspaces.
    assert expected_ws.parent == tmp_path.parent / f"{tmp_path.name}.workspaces"
    # Fetched, base commit recorded before any create, then the workspace made at it.
    assert fake_workspace.fetched == ["main"]
    assert order == ["base-commit (creates so far: 0)"]
    assert base_written == [(5, FAKE_BASE.sha)]
    assert fake_workspace.created == [(branch, expected_ws, FAKE_BASE)]
    # Increment context injected for #5 (predecessor states read host-side).
    assert contexts == [(expected_ws, 5)]
    # And the sandbox was launched for #5.
    assert [spec.item_id for spec in fake_sandbox.launches] == [5]


def test_increment_context_carries_predecessor_states(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5, predecessor_ids=(3,))
    make_issue(3, state=Lifecycle.DONE)

    captured: dict[str, object] = {}

    def _capture(workspace: Path, context: object) -> Path:
        from squadra.domain import IncrementContext  # noqa: PLC0415

        assert isinstance(context, IncrementContext)
        captured["predecessor_states"] = dict(context.predecessor_states)
        return workspace / "increment.json"

    assert run_tick(make_seams(write_context=_capture), make_config()) == 0
    assert captured["predecessor_states"] == {3: "done"}


def test_the_base_commit_file_is_written_beside_claimed_at(
    fleet_root: Path,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5, title="feat: x")
    assert run_tick(make_seams(), make_config()) == 0
    assert (fleet_root / "5" / "base-commit").read_text() == FAKE_BASE.sha + "\n"
    assert (fleet_root / "5" / "claimed-at").is_file()


def test_a_failed_fetch_records_no_base_and_does_not_claim(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_workspace: FakeWorkspace,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5, title="feat: x")
    fake_workspace.base = None

    assert run_tick(make_seams(), make_config()) == 0

    assert fake_workspace.created == []
    assert not (fleet_root / "5" / "base-commit").exists()
    assert fake_board.item_state(5) == Lifecycle.QUEUED
    assert fake_sandbox.launches == []


def test_the_claim_deletes_the_attempts_quarantine_ref_after_the_fetch_before_the_base(
    fake_cleanup: FakeCleanup,
    fake_workspace: FakeWorkspace,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # The claim, not the import, deletes what an earlier claim left under the
    # attempt number it uses (Juval, ledger N52).
    make_issue(5, title="feat: x")
    order: list[str] = []

    def _record_base(_item_id: int, _root: Path, _sha: str) -> None:
        order.append(
            f"base-commit (fetched: {len(fake_workspace.fetched)}, "
            f"deleted: {list(fake_cleanup.deleted_refs)})"
        )

    assert run_tick(make_seams(write_base_commit=_record_base), make_config()) == 0

    assert fake_cleanup.deleted_refs == [(5, 1)]
    assert order == ["base-commit (fetched: 1, deleted: [(5, 1)])"]


def test_a_failed_ref_delete_claims_nothing(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    fake_workspace: FakeWorkspace,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_issue(5, title="feat: x")
    fake_cleanup.fail_ref_deletes.add((5, 1))

    assert run_tick(make_seams(), make_config()) == 0

    # Nothing written, so nothing to undo: no base commit, no workspace, no claim.
    assert not (fleet_root / "5").exists()
    assert fake_workspace.created == []
    assert fake_cleanup.removed_workspaces == []
    assert fake_board.item_state(5) == Lifecycle.QUEUED
    assert "fleet:claimed" not in fake_board.issues[5].tags
    assert fake_sandbox.launches == []
    assert "claim: deleting refs/squadra/quarantine/5/1 failed for #5" in capsys.readouterr().out


def test_workspace_create_failure_does_not_claim(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_workspace: FakeWorkspace,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5, title="feat: x")
    fake_workspace.fail_branches.add("feat/increment-5-x")

    assert run_tick(make_seams(), make_config()) == 0

    # No board mutation, no launch — the claim never started.
    assert fake_board.item_state(5) == Lifecycle.QUEUED
    assert "fleet:claimed" not in fake_board.issues[5].tags
    assert fake_sandbox.launches == []


def test_launch_failure_rolls_the_claim_back(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5, title="feat: x")
    make_issue(6, title="feat: y")
    fake_sandbox.fail_launch.add("squadra-test-fleet-increment-5")

    assert run_tick(make_seams(), make_config()) == 0

    assert fake_board.item_state(5) == Lifecycle.QUEUED
    assert "fleet:claimed" not in fake_board.issues[5].tags
    assert any(isinstance(event, RolledBack) for event in fake_board.comments[5])
    assert fake_board.item_state(6) == Lifecycle.ACTIVE  # the other claim still went


def test_claim_protocol_order_state_then_tag_then_comment(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5)
    assert run_tick(make_seams(), make_config()) == 0
    mutations: list[str] = [call[0] for call in fake_board.calls if call[1] == 5]
    assert mutations == ["set_state", "add_tag", "add_comment"]


def test_claim_writes_the_claimed_at_marker(
    fleet_root: Path,
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5)
    assert run_tick(make_seams(), make_config()) == 0
    marker: Path = fleet_root / "5" / CLAIMED_AT_FILENAME
    assert marker.is_file()
    assert marker.read_text().strip().startswith("20")


def test_retry_uses_next_attempt_and_suffixes_branch(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_workspace: FakeWorkspace,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # A reaped previous attempt (status attempt=1) -> the next claim runs attempt 2.
    make_issue(41, title="feat: example")
    write(make_status(attempt=1), fleet_root)

    assert run_tick(make_seams(), make_config()) == 0

    assert [spec.item_id for spec in fake_sandbox.launches] == [41]
    assert [created[0] for created in fake_workspace.created] == ["feat/increment-41-example-a2"]
    assert any(
        isinstance(event, Claimed) and event.branch == "feat/increment-41-example-a2"
        for event in fake_board.comments[41]
    )


def test_cap_zero_suppresses_claims_only(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # cap 0 must NOT claim, but the non-claim decisions still run (finalize here).
    make_issue(5)  # claimable
    make_issue(40, title="feat: merged", state=Lifecycle.DONE, tags=["fleet:claimed"])
    write(
        make_status(issue_id=40, runner_id="runner-40-a1", branch="feat/increment-40-merged"),
        fleet_root,
    )
    fake_board.completed_prs["feat/increment-40-merged"] = "https://pr/40"

    assert run_tick(make_seams(), make_config(cap=0)) == 0

    assert fake_sandbox.launches == []  # no claim
    assert fake_board.item_state(5) == Lifecycle.QUEUED
    assert fake_cleanup.deleted_quarantines == [40]  # finalize still ran


def test_parent_scope_filter_limits_claims(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_issue(5, parent_id=68)
    make_issue(6, parent_id=99)
    make_issue(7, parent_id=None)
    config: SquadraConfig = make_config(claim_scope=ClaimScope.PARENTS, parent_scope_ids=(68,))
    fake_board.set_claim_scope(config.claim_scope, config.parent_scope_ids)

    assert run_tick(make_seams(), config) == 0

    assert fake_board.item_state(5) == Lifecycle.ACTIVE
    assert fake_board.item_state(6) == Lifecycle.QUEUED
    assert fake_board.item_state(7) == Lifecycle.QUEUED
    # Out of scope is reported as such, never folded into "blocked".
    out: str = capsys.readouterr().out
    assert "6: 'out-of-scope'" in out
    assert "7: 'out-of-scope'" in out
    assert "blocked" not in out


def test_whole_board_scope_claims_any_parent(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5, parent_id=68)
    make_issue(6, parent_id=None)

    assert run_tick(make_seams(), make_config(claim_scope=ClaimScope.WHOLE_BOARD)) == 0

    assert fake_board.item_state(5) == Lifecycle.ACTIVE
    assert fake_board.item_state(6) == Lifecycle.ACTIVE


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- a claim undone before its launch held leaves nothing in the way (N45) -------


class _DiskLikeWorkspace(FakeWorkspace):
    """A workspace fake that, like the real one, refuses a path still on disk.

    ``live`` is shared with :class:`_DiskLikeCleanup`, so a workspace stays
    "on disk" until cleanup removes it.
    """

    def __init__(self, live: set[Path]) -> None:
        super().__init__()
        self.live: set[Path] = live

    def create(self, branch: str, workspace: Path, base: BaseCommit) -> WorkspaceCreateResult:
        self.created.append((branch, workspace, base))
        if workspace in self.live:
            return WorkspaceCreateResult(created=False, branch=branch)
        self.live.add(workspace)
        return WorkspaceCreateResult(created=True, branch=branch)


class _DiskLikeCleanup(FakeCleanup):
    """A cleanup fake whose removals take a workspace off the shared ``live`` set."""

    def __init__(self, live: set[Path]) -> None:
        super().__init__()
        self.live: set[Path] = live

    def remove_workspace(self, workspace: Path) -> bool:
        removed: bool = super().remove_workspace(workspace)
        if removed:
            self.live.discard(workspace)
        return removed


def test_a_failed_launch_undoes_the_setup_and_the_next_tick_claims_again(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # Finding 7: no runner wrote a status, so the next claim derives the same
    # Attempt and path; a workspace left behind made create refuse it every tick.
    live: set[Path] = set()
    workspace = _DiskLikeWorkspace(live)
    cleanup = _DiskLikeCleanup(live)
    seams: TickSeams = make_seams(workspace=workspace, cleanup=cleanup)
    config: SquadraConfig = make_config()
    make_issue(5, title="feat: x")
    fake_sandbox.fail_launch.add("squadra-test-fleet-increment-5")

    assert run_tick(seams, config) == 0

    path: Path = config.workspace_dir / "feat+increment-5-x"
    assert cleanup.removed_workspaces == [path]
    assert live == set()
    assert "squadra-test-fleet-increment-5" in fake_sandbox.teardowns
    assert not (fleet_root / "5" / "base-commit").exists()
    assert fake_board.item_state(5) == Lifecycle.QUEUED

    fake_sandbox.fail_launch.clear()
    assert run_tick(seams, config) == 0
    assert fake_board.item_state(5) == Lifecycle.ACTIVE
    assert [created[1] for created in workspace.created] == [path, path]


def test_a_failed_create_removes_the_recorded_base_commit(
    fleet_root: Path,
    fake_workspace: FakeWorkspace,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(5, title="feat: x")
    fake_workspace.fail_branches.add("feat/increment-5-x")

    assert run_tick(make_seams(), make_config()) == 0

    assert not (fleet_root / "5" / "base-commit").exists()


def test_a_refused_claim_removes_its_workspace(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_issue(5, title="feat: x")

    def _refuse(item_id: int, state: Lifecycle) -> None:
        raise StateWriteRefusedError(f"#{item_id} closed since the gather")

    monkeypatch.setattr(fake_board, "set_state", _refuse)
    config: SquadraConfig = make_config()

    assert run_tick(make_seams(), config) == 0

    assert fake_cleanup.removed_workspaces == [config.workspace_dir / "feat+increment-5-x"]
    assert not (fleet_root / "5" / "base-commit").exists()
    assert fake_sandbox.launches == [] and fake_sandbox.teardowns == []


# --- reads before writes: no workspace left by a board error or a context write --


def test_a_board_error_in_the_context_read_leaves_nothing_and_the_next_tick_claims(
    fleet_root: Path,
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A4 (Juval, ledger N45): finding 7 reopened. A transient board error ends
    # the tick by design; read before any host write, it leaves no workspace and
    # no base commit, so the next tick claims the same Attempt.
    live: set[Path] = set()
    workspace = _DiskLikeWorkspace(live)
    armed: list[bool] = [False]
    probes: list[int] = [0]

    def _arm_then_ok() -> RemoteAuthProbe:
        # The tick probes the remote after the gather, before claims: arm the
        # board error for the first tick's claim only.
        probes[0] += 1
        armed[0] = probes[0] == 1
        return RemoteAuthProbe(ok=True)

    real_links = fake_board.item_links

    def _links_failing_once(item_id: int) -> WorkItemLinks:
        if armed[0]:
            armed[0] = False
            raise subprocess.CalledProcessError(1, ["gh", "api"])
        return real_links(item_id)

    monkeypatch.setattr(fake_board, "item_links", _links_failing_once)
    seams: TickSeams = make_seams(workspace=workspace, remote_auth=_arm_then_ok)
    config: SquadraConfig = make_config()
    make_issue(5, title="feat: x")

    with pytest.raises(subprocess.CalledProcessError):
        run_tick(seams, config)

    assert workspace.fetched == [] and workspace.created == []
    assert live == set()
    assert not (fleet_root / "5" / "base-commit").exists()

    assert run_tick(seams, config) == 0
    assert fake_board.item_state(5) == Lifecycle.ACTIVE
    assert [created[1] for created in workspace.created] == [
        config.workspace_dir / "feat+increment-5-x"
    ]


def test_a_failed_context_write_undoes_the_claim_setup_and_the_tick_goes_on(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # A4: an OSError writing increment.json (a full disk) is a failed create: the
    # workspace and base commit are removed, nothing is claimed, and the next
    # claimable is still tried in the same tick.
    live: set[Path] = set()
    workspace = _DiskLikeWorkspace(live)
    cleanup = _DiskLikeCleanup(live)
    config: SquadraConfig = make_config(cap=2)
    failing: Path = config.workspace_dir / "feat+increment-5-x"

    def _write_context(path: Path, _context: object) -> Path:
        if path == failing:
            raise OSError(28, "No space left on device")
        return path / ".squadra" / "increment.json"

    seams: TickSeams = make_seams(
        workspace=workspace, cleanup=cleanup, write_context=_write_context
    )
    make_issue(5, title="feat: x")
    make_issue(6, title="feat: y")

    assert run_tick(seams, config) == 0

    assert cleanup.removed_workspaces == [failing]
    assert not (fleet_root / "5" / "base-commit").exists()
    assert fake_board.item_state(5) == Lifecycle.QUEUED
    assert "fleet:claimed" not in fake_board.issues[5].tags
    assert fake_board.item_state(6) == Lifecycle.ACTIVE
    assert [launch.project for launch in fake_sandbox.launches] == [
        "squadra-test-fleet-increment-6"
    ]


def test_a_claim_past_the_attempt_budget_is_declined_with_its_own_record(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # A manually requeued item whose budget is spent: no Attempt starts, so the
    # record is AttemptBudgetExhausted (not an ending), charged the status's n.
    make_issue(9, title="feat: requeued")
    write(make_status(issue_id=9, runner_id="runner-9-a3", attempt=3), fleet_root)

    assert run_tick(make_seams(), make_config(max_attempts=3)) == 0

    assert fake_board.comments[9] == [AttemptBudgetExhausted(charged=3, attempt_budget=3)]
    assert "fleet:failed" in fake_board.issues[9].tags
    assert "fleet:claimed" not in fake_board.issues[9].tags
    assert fake_board.item_state(9) == Lifecycle.QUEUED
    assert fake_sandbox.launches == []
