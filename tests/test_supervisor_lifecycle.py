"""Engine-driven tick: finalize / retry / escalate / handoff outcomes (F4).

The F4 cutover replaced the standalone finalize / reap / claim *passes* with one
``gather-facts → LifecycleEngine.decide → execute`` tick. These tests drive the
whole ``run_tick`` and assert the **board-side outcomes match the old passes** for
equivalent observed states (the parity requirement), plus the new contained-runner
outcomes the engine added (clean handoff, needs-decision park, egress escalation,
timeout). Container liveness is the agent-as-command ``SandboxAccess.inspect``
status (an exited container is the new "dead runner"), not the retired pid sidecar.
"""

from collections.abc import Callable
from datetime import UTC, datetime
import json
from pathlib import Path

import pytest

from squadra.config import SquadraConfig
from squadra.domain import (
    Escalated,
    Finalized,
    Lifecycle,
    Reaped,
    SandboxAbsent,
    SandboxExited,
    SandboxRunning,
)
from squadra.git_host import FleetHome
from squadra.manifest import ManifestRead
from squadra.status import FleetStatus, load, write
from squadra.supervisor import TickSeams, run_tick
from squadra.workspace import BaseCommit, CommitsKept
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.helpers.workspace_fakes import FakeWorkspace

# fleet_root, make_status, fake_board, make_issue, fake_sandbox, fake_cleanup,
# fake_workspace, make_seams, make_config are provided by tests/conftest.py

_ANCIENT: str = "2020-01-01T00:00:00+00:00"  # stale for any real clock (run_tick uses now())


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _project(item_id: int) -> str:
    return f"squadra-test-fleet-increment-{item_id}"


# --- finalize parity ----------------------------------------------------------


def test_finalize_retires_a_merged_done_increment(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(
        41,
        state=Lifecycle.DONE,
        tags=["fleet:claimed", "fleet:awaiting-pr-approval", "regular-tag"],
    )
    write(make_status(phase="parked", parked_state="awaiting-pr-approval"), fleet_root)
    fake_board.completed_prs["feat/increment-41-example"] = "https://pr/41"

    assert run_tick(make_seams(), make_config()) == 0

    # Deterministic cleanup ran (no LLM) for the known merged branch.
    assert fake_cleanup.deleted_quarantines == [41]
    assert fake_cleanup.composed_down == [_project(41)]
    # Fleet tags dropped, the regular tag kept, a Finalized comment, status -> done.
    assert fake_board.issues[41].tags == ["regular-tag"]
    assert any(isinstance(event, Finalized) for event in fake_board.comments[41])
    final: FleetStatus = load(41, fleet_root)
    assert final.phase == "done"
    assert final.parked_state is None
    assert final.pr_url == "https://pr/41"


def test_finalize_waits_for_the_pr_to_merge(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # Done + claimed but no completed PR -> AWAITING_PR (deliberate park, no cleanup).
    make_issue(41, state=Lifecycle.DONE, tags=["fleet:claimed"])
    write(make_status(phase="parked", parked_state="awaiting-pr-approval"), fleet_root)

    assert run_tick(make_seams(), make_config()) == 0

    assert fake_cleanup.deleted_quarantines == []
    assert "fleet:claimed" in fake_board.issues[41].tags


def test_finalize_ignores_done_increments_the_fleet_never_claimed(
    fake_board: FakeBoard,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(9, state=Lifecycle.DONE)  # a human-delivered increment
    assert run_tick(make_seams(), make_config()) == 0
    assert fake_cleanup.deleted_quarantines == []
    assert fake_board.comments == {}


def test_finalize_partial_cleanup_is_retried_next_tick(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(41, state=Lifecycle.DONE, tags=["fleet:claimed"])
    write(make_status(phase="parked", parked_state="awaiting-pr-approval"), fleet_root)
    fake_board.completed_prs["feat/increment-41-example"] = "https://pr/41"
    fake_cleanup.fail_quarantines.add(41)  # the quarantine refs' delete fails

    assert run_tick(make_seams(), make_config()) == 0

    # The fleet tags are untouched -> the next tick retries finalize.
    assert "fleet:claimed" in fake_board.issues[41].tags
    assert not any(isinstance(event, Finalized) for event in fake_board.comments.get(41, []))
    assert load(41, fleet_root).phase == "parked"


# --- reap parity: an exited container is the new "dead runner" -----------------


def test_exited_crash_requeues_and_removes_the_workspace(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", last_heartbeat=_now()), fleet_root)
    # The agent-as-command container exited non-zero: a crash edge.
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=1))

    assert run_tick(make_seams(), make_config()) == 0

    # Board-side parity with the old reap: requeued, claimed dropped, Reaped comment.
    assert fake_board.item_state(41) == Lifecycle.QUEUED
    assert "fleet:claimed" not in fake_board.issues[41].tags
    assert any(isinstance(event, Reaped) for event in fake_board.comments[41])
    # The sandbox was torn down and the dead Attempt's workspace removed, never archived.
    assert _project(41) in fake_sandbox.teardowns
    workspace: Path = make_config().workspace_dir / "feat+increment-41-example"
    assert fake_cleanup.removed_workspaces == [workspace]
    assert not (fleet_root / "41" / "archive").exists()
    reaped: FleetStatus = load(41, fleet_root)
    assert reaped.parked_state == "failed"
    assert reaped.attempt == 1  # next claim derives attempt 2 from this


def test_running_fresh_container_is_left_alone(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", last_heartbeat=_now()), fleet_root)
    fake_sandbox.seed(_project(41), SandboxRunning())

    assert run_tick(make_seams(), make_config()) == 0

    assert fake_board.item_state(41) == Lifecycle.ACTIVE
    assert "fleet:claimed" in fake_board.issues[41].tags
    assert fake_board.comments == {}


def test_failed_park_with_absent_container_is_a_crash(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # parked_state=failed + no container (it died) is positive crash evidence,
    # even with a fresh heartbeat — parity with the legacy failed-park reap.
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="parked", parked_state="failed", last_heartbeat=_now()), fleet_root)
    fake_sandbox.seed(_project(41), SandboxAbsent())

    assert run_tick(make_seams(), make_config()) == 0

    assert fake_board.item_state(41) == Lifecycle.QUEUED
    assert any(isinstance(event, Reaped) for event in fake_board.comments[41])


def test_exhausted_attempt_escalates_to_fleet_failed(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", attempt=3, last_heartbeat=_now()), fleet_root)
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=1))

    assert run_tick(make_seams(), make_config()) == 0

    # Parity with the legacy reap exhaustion: failed tag, claimed dropped, not requeued.
    assert "fleet:failed" in fake_board.issues[41].tags
    assert "fleet:claimed" not in fake_board.issues[41].tags
    assert fake_board.item_state(41) == Lifecycle.ACTIVE  # stays, not requeued
    assert any(isinstance(event, Escalated) for event in fake_board.comments[41])


def _pending_exit_file(fleet_root: Path, item_id: int) -> Path:
    return fleet_root / str(item_id) / "pending-exit.json"


def test_a_teardown_that_fails_once_leaves_the_exit_pending_and_the_next_tick_resumes(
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
    # Juval's fail-once test (N50): each step runs only after the one before it
    # worked, and the ending is written last.
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", last_heartbeat=_now()), fleet_root)
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=1))
    fake_sandbox.fail_teardown.add(_project(41))
    config: SquadraConfig = make_config()
    workspace: Path = config.workspace_dir / "feat+increment-41-example"

    assert run_tick(make_seams(), config) == 0
    out: str = capsys.readouterr().out
    assert f"teardown: compose down -v failed for #41 ({_project(41)})" in out
    assert "exit: #41 Attempt 1 stopped at tear-down" in out
    assert _pending_exit_file(fleet_root, 41).is_file()  # the exit survives the tick
    assert fake_cleanup.removed_workspaces == []  # nothing after the failed step
    assert "fleet:claimed" in fake_board.issues[41].tags  # still claimed
    assert fake_board.comments.get(41, []) == []  # no ending yet
    assert fake_board.item_state(41) == Lifecycle.ACTIVE

    fake_sandbox.fail_teardown.clear()
    assert run_tick(make_seams(), config) == 0
    out = capsys.readouterr().out
    assert "states={41: 'pending-exit'}" in out
    assert fake_sandbox.teardowns == [_project(41), _project(41)]
    assert fake_cleanup.removed_workspaces == [workspace]
    assert not _pending_exit_file(fleet_root, 41).exists()
    assert (fleet_root / "41" / "exit-1.json").is_file()
    assert fake_board.item_state(41) == Lifecycle.QUEUED
    comments = fake_board.comments[41]
    assert len(comments) == 1
    assert isinstance(comments[0], Reaped)
    assert comments[0].attempt == 1  # the pending exit's n, not a recomputed one


def test_a_removal_that_fails_once_is_resumed_from_the_removal(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    fake_workspace: FakeWorkspace,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", last_heartbeat=_now()), fleet_root)
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=1))
    config: SquadraConfig = make_config()
    workspace: Path = config.workspace_dir / "feat+increment-41-example"
    fake_cleanup.fail_workspaces.add(workspace)

    assert run_tick(make_seams(), config) == 0
    out: str = capsys.readouterr().out
    assert f"cleanup: could not remove #41's workspace {workspace}; left on disk" in out
    assert _pending_exit_file(fleet_root, 41).is_file()
    assert fake_board.comments.get(41, []) == []
    imports_after_tick_1: int = len(fake_workspace.imported)

    fake_cleanup.fail_workspaces.clear()
    assert run_tick(make_seams(), config) == 0
    # Resumed at the removal: no second teardown, no second import.
    assert fake_sandbox.teardowns == [_project(41)]
    assert len(fake_workspace.imported) == imports_after_tick_1
    assert fake_cleanup.removed_workspaces == [workspace, workspace]
    assert not _pending_exit_file(fleet_root, 41).exists()
    assert [type(event) for event in fake_board.comments[41]] == [Reaped]


def test_deliberate_park_is_never_reaped(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # A qa-ready park with a stale heartbeat + an exited container is still a
    # deliberate park (folds the legacy is_parked): never requeued.
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed", "fleet:qa-ready"])
    write(
        make_status(phase="parked", parked_state="qa-ready", last_heartbeat=_ANCIENT),
        fleet_root,
    )
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=0))

    assert run_tick(make_seams(), make_config()) == 0

    assert fake_board.item_state(41) == Lifecycle.ACTIVE
    assert "fleet:claimed" in fake_board.issues[41].tags
    assert fake_board.comments == {}


def test_human_active_item_is_invisible_to_the_fleet(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(4, state=Lifecycle.ACTIVE)  # no fleet:claimed tag — a human moved it
    assert run_tick(make_seams(), make_config()) == 0
    assert fake_board.comments == {}
    assert fake_sandbox.inspect_count_is_zero()


# --- new contained-runner outcomes the engine added --------------------------


def test_clean_handoff_parks_awaiting_pr_and_tears_down(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    tmp_path: Path,
) -> None:
    # Container exited 0, a valid handoff manifest, commits present -> AGENT_DONE:
    # park awaiting-pr-approval + tear the sandbox down (push/PR are G2's tail).
    make_issue(41, title="feat: example", state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", last_heartbeat=_now()), fleet_root)
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=0))
    _record_base_commit(fleet_root, 41)

    seams = make_seams(
        read_manifest=_manifest_stub(present=True, valid=True, needs_decision=False),
        commits_present=_has_commits,
    )
    assert run_tick(seams, make_config()) == 0

    assert "fleet:awaiting-pr-approval" in fake_board.issues[41].tags
    assert load(41, fleet_root).parked_state == "awaiting-pr-approval"
    assert _project(41) in fake_sandbox.teardowns


def test_needs_decision_manifest_parks_for_a_human(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", last_heartbeat=_now()), fleet_root)
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=0))
    _record_base_commit(fleet_root, 41)

    seams = make_seams(
        read_manifest=_manifest_stub(present=True, valid=True, needs_decision=True),
        commits_present=_has_commits,
    )
    assert run_tick(seams, make_config()) == 0

    assert "fleet:needs-decision" in fake_board.issues[41].tags
    assert load(41, fleet_root).parked_state == "needs-decision"


def test_egress_denied_escalates_immediately_naming_the_host(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", attempt=1, last_heartbeat=_now()), fleet_root)
    fake_sandbox.seed(_project(41), SandboxRunning())
    fake_sandbox.seed_logs(_project(41), 'Proxying refused on filtered domain "evil.example.com"')

    assert run_tick(make_seams(), make_config()) == 0

    # A security signal: escalate on first sight, never retried, name the host.
    assert "fleet:failed" in fake_board.issues[41].tags
    assert "fleet:claimed" not in fake_board.issues[41].tags
    assert fake_board.item_state(41) == Lifecycle.ACTIVE  # not requeued
    out: str = capsys.readouterr().out
    assert "egress-denied to evil.example.com" in out


def test_agent_timeout_stops_the_container_then_requeues(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # A live container with a stale heartbeat is hung: stop it, then retry.
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", last_heartbeat=_ANCIENT), fleet_root)
    fake_sandbox.seed(_project(41), SandboxRunning())

    assert run_tick(make_seams(), make_config()) == 0

    # StopContainer then RetryIncrement -> torn down + requeued.
    assert _project(41) in fake_sandbox.teardowns
    assert fake_board.item_state(41) == Lifecycle.QUEUED
    assert any(isinstance(event, Reaped) for event in fake_board.comments[41])


# --- helpers ------------------------------------------------------------------


def _record_base_commit(fleet_root: Path, item_id: int) -> None:
    """Write the base commit the claim records (``fleet_root/<item>/base-commit``)."""
    (fleet_root / str(item_id)).mkdir(parents=True, exist_ok=True)
    (fleet_root / str(item_id) / "base-commit").write_text("a" * 40 + "\n")


def test_no_recorded_base_commit_reads_as_no_commits(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    fake_workspace: FakeWorkspace,
) -> None:
    # A valid manifest, but no base commit was recorded: commits are never
    # counted against anything else (not origin/main), so the run is a failure.
    # The import still runs, so a ref left under this Attempt's number is deleted.
    make_issue(41, title="feat: example", state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", last_heartbeat=_now()), fleet_root)
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=0))
    asked: list[BaseCommit] = []

    def _count(_home: FleetHome, base: BaseCommit, _kept: CommitsKept) -> bool:
        asked.append(base)
        return True

    seams = make_seams(
        read_manifest=_manifest_stub(present=True, valid=True, needs_decision=False),
        commits_present=_count,
    )
    assert run_tick(seams, make_config()) == 0
    assert asked == []
    # The gather imports to count the commits; the exit imports again (it only
    # adds, so the same bundle keeps the same tip).
    assert {(item, attempt) for item, attempt, _, _ in fake_workspace.imported} == {(41, 1)}
    assert "fleet:awaiting-pr-approval" not in fake_board.issues[41].tags


def _has_commits(_home: FleetHome, _base: BaseCommit, _kept: CommitsKept) -> bool:
    """``commits_present`` stub — the substance half of the completion triple is met."""
    return True


def _manifest_stub(
    *, present: bool, valid: bool, needs_decision: bool
) -> Callable[[Path], ManifestRead]:
    def _read(_workspace: Path) -> ManifestRead:
        return ManifestRead(
            present=present, valid=valid, needs_decision=needs_decision, manifest=None
        )

    return _read


# --- per-item refusals (SQ7g0's Q2 ruling; Juval, N45) ------------------------------


def _legacy_status(item_id: int) -> dict[str, object]:
    """A pre-SQ7g status.json: ``worktree`` where ``workspace`` is now."""
    return {
        "issue_id": item_id,
        "runner_id": f"runner-{item_id}-a1",
        "branch": f"feat/increment-{item_id}-example",
        "worktree": f"/opt/squadra/app-backend/.claude/worktrees/feat+increment-{item_id}-example",
        "pr_url": None,
        "phase": "tdd",
        "parked_state": None,
        "worker_roster": [],
        "started_at": _now(),
        "last_heartbeat": _now(),
        "attempt": 1,
        "last_error": None,
    }


def _write_raw_status(fleet_root: Path, item_id: int, data: dict[str, object]) -> None:
    (fleet_root / str(item_id)).mkdir(parents=True, exist_ok=True)
    (fleet_root / str(item_id) / "status.json").write_text(json.dumps(data))


def test_a_claimed_increment_recorded_outside_workspace_dir_is_left_alone(
    fleet_root: Path,
    tmp_path: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # workspace_dir changed while #41 was claimed: its workspace is elsewhere. The
    # tick must not look in the new place and leave (or remove) the old one, and
    # the refusal stops at #41: the fresh #50 is still claimed.
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    old: Path = tmp_path / "old-workspaces" / "feat+increment-41-example"
    write(make_status(phase="tdd", last_heartbeat=_now(), workspace=str(old)), fleet_root)
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=1))
    make_issue(50, title="feat: fresh")

    config: SquadraConfig = make_config()
    assert run_tick(make_seams(), config) == 0

    out: str = capsys.readouterr().out
    assert (
        f"#41 left alone this tick — #41's recorded workspace {old.resolve()} lies outside" in out
    )
    assert f"workspace_dir {config.workspace_dir.resolve()}" in out
    assert "Restore the workspace_dir it was made under" in out
    assert 41 not in fake_board.comments
    assert _project(41) not in fake_sandbox.teardowns
    assert fake_cleanup.removed_workspaces == []
    assert [spec.item_id for spec in fake_sandbox.launches] == [50]


def test_tick_ignores_a_recorded_workspace_once_the_item_is_not_claimed(
    fleet_root: Path,
    tmp_path: Path,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(41, state=Lifecycle.DONE, tags=[])
    old: Path = tmp_path / "old-workspaces" / "feat+increment-41-example"
    write(make_status(phase="done", workspace=str(old)), fleet_root)
    assert run_tick(make_seams(), make_config()) == 0


@pytest.mark.parametrize("branch", ["..", ".", ""])
def test_a_branch_that_escapes_workspace_dir_removes_nothing(
    branch: str,
    fleet_root: Path,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Juval (N45): the exits remove workspace_dir / <branch>, not the recorded
    # workspace. A status with "branch": ".." would remove the directory holding
    # FLEET_HOME; "." every workspace. The guard checks the path that is removed.
    config: SquadraConfig = make_config()
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    inside: str = str(config.workspace_dir / "feat+increment-41-example")
    write(
        make_status(phase="tdd", last_heartbeat=_ANCIENT, branch=branch, workspace=inside),
        fleet_root,
    )
    fake_sandbox.seed(_project(41), SandboxExited(exit_code=1))

    assert run_tick(make_seams(), config) == 0

    assert fake_cleanup.removed_workspaces == []
    assert fake_sandbox.teardowns == []
    assert f"#41's recorded branch {branch!r} does not name a workspace" in capsys.readouterr().out


def test_a_pre_sq7g_status_file_on_a_claimed_increment_is_left_alone(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    _write_raw_status(fleet_root, 41, _legacy_status(41))
    make_issue(50, title="feat: fresh")

    assert run_tick(make_seams(), make_config(cap=2)) == 0

    out: str = capsys.readouterr().out
    assert "#41 left alone this tick — status file refused: `worktree` was renamed" in out
    assert 41 not in fake_board.comments
    assert fake_sandbox.teardowns == [] and fake_cleanup.removed_workspaces == []
    assert [spec.item_id for spec in fake_sandbox.launches] == [50]


def test_a_refused_claimed_increment_still_counts_against_the_cap(
    fleet_root: Path,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # Its sandbox may still run: leaving it alone must not free its slot.
    make_issue(41, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    _write_raw_status(fleet_root, 41, _legacy_status(41))
    make_issue(50, title="feat: fresh")

    assert run_tick(make_seams(), make_config(cap=1)) == 0

    assert fake_sandbox.launches == []


def test_one_poisoned_item_per_condition_stops_only_itself(
    fleet_root: Path,
    tmp_path: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Juval's fixture (N45): items in every bucket, one poisoned per condition.
    # The tick exits 0, every unpoisoned item is finalized or reaped, and each
    # poisoned item is untouched and named in the log.
    config: SquadraConfig = make_config(cap=3)
    # Unpoisoned: a merged PR awaiting finalize, and a dead runner awaiting reap.
    make_issue(10, state=Lifecycle.DONE, tags=["fleet:claimed"])
    write(
        make_status(
            issue_id=10,
            phase="parked",
            parked_state="awaiting-pr-approval",
            branch="feat/increment-10-example",
            workspace=str(config.workspace_dir / "feat+increment-10-example"),
        ),
        fleet_root,
    )
    fake_board.completed_prs["feat/increment-10-example"] = "https://pr/10"
    make_issue(11, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(
        make_status(
            issue_id=11,
            phase="tdd",
            last_heartbeat=_ANCIENT,
            branch="feat/increment-11-example",
            workspace=str(config.workspace_dir / "feat+increment-11-example"),
        ),
        fleet_root,
    )
    fake_sandbox.seed(_project(11), SandboxExited(exit_code=1))
    # Poisoned: an old status on a claimed item, an old status on a Done item,
    # a workspace recorded out of bounds, and a traversing branch.
    make_issue(20, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    _write_raw_status(fleet_root, 20, _legacy_status(20))
    make_issue(21, state=Lifecycle.DONE, tags=[])
    _write_raw_status(fleet_root, 21, _legacy_status(21))
    make_issue(22, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(
        make_status(
            issue_id=22,
            phase="tdd",
            last_heartbeat=_ANCIENT,
            branch="feat/increment-22-example",
            workspace=str(tmp_path / "elsewhere" / "feat+increment-22-example"),
        ),
        fleet_root,
    )
    make_issue(23, state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(
        make_status(
            issue_id=23,
            phase="tdd",
            last_heartbeat=_ANCIENT,
            branch="..",
            workspace=str(config.workspace_dir / "x"),
        ),
        fleet_root,
    )
    for poisoned in (20, 22, 23):
        fake_sandbox.seed(_project(poisoned), SandboxExited(exit_code=1))

    assert run_tick(make_seams(), config) == 0

    out: str = capsys.readouterr().out
    assert any(isinstance(event, Finalized) for event in fake_board.comments[10])
    assert any(isinstance(event, Reaped) for event in fake_board.comments[11])
    for poisoned in (20, 21, 22, 23):
        assert f"#{poisoned} left alone this tick" in out
        assert poisoned not in fake_board.comments
        assert _project(poisoned) not in fake_sandbox.teardowns
        assert _project(poisoned) not in fake_cleanup.composed_down
    assert {path.name for path in fake_cleanup.removed_workspaces} <= {
        "feat+increment-10-example",
        "feat+increment-11-example",
    }
