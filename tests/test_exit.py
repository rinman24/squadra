"""The resumable exit, end to end over a real git fleet (SQ7g2b; Juval and Eric, N50).

Every trigger runs the same four steps (tear down, import the commits, write the
exit record, remove the workspace) and then writes its ending last. These tests
drive real ticks against a real ``FLEET_HOME`` and workspace, with fakes only for
the board and the sandbox:

- Juval's exit test: markers planted as the workspace's ``core.fsmonitor`` and
  ``core.pager`` and a symlink pointing out of it; each trigger, plus one
  interrupted and rerun exit. No marker fires, the ref resolves to the Attempt's
  tip, the exit record is persisted with the board text's commits clause, the
  workspace is gone and the symlink's target is intact.
- Eric's render test: every ending, both dialects, with a kept ref and without,
  after a real exit. The number after "Attempt" is the ref's n, the named ref
  resolves in ``FLEET_HOME``, and "no commits kept: " appears exactly when the
  ref doesn't exist.
- The no-bundle exit, the planted exit record the tick never reads, and the
  record surviving the next claim's delete of ``<item>/<n>``.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
import json
from pathlib import Path
import re

import pytest

from squadra.board import render_ado_html, render_github_markdown
from squadra.cleanup import DeterministicCleanup
from squadra.config import SquadraConfig
from squadra.domain import (
    CommitsKept,
    Escalated,
    Lifecycle,
    NoCommitsCause,
    NoCommitsKept,
    QuarantinedTip,
    Reaped,
    Relinquished,
    SandboxExited,
    SandboxRunning,
    SandboxStatus,
    Tags,
    commits_clause,
    commits_kept_as_json,
)
from squadra.status import FleetStatus, write
from squadra.supervisor import TickSeams, dry_run_seams, last_error_of, run_tick
from squadra.workspace import BundleWorkspaceAccess, quarantine_ref
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.test_workspace_import import (
    _BRANCH,  # pyright: ignore[reportPrivateUsage]
    _ITEM,  # pyright: ignore[reportPrivateUsage]
    _Fleet,  # pyright: ignore[reportPrivateUsage]
    _git,  # pyright: ignore[reportPrivateUsage]
    _out,  # pyright: ignore[reportPrivateUsage]
    _tick_seams,  # pyright: ignore[reportPrivateUsage]
)

_PROJECT: str = f"squadra-test-fleet-increment-{_ITEM}"
_ANCIENT: str = "2000-01-01T00:00:00+00:00"
_DENY: str = 'Proxying refused on filtered domain "evil.example"'
_TAGS: Tags = Tags("fleet:")
EndingEvent = Reaped | Relinquished | Escalated


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the host's own git config, identity and prompts out of every git run."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "t")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")


@pytest.fixture
def fleet(tmp_path: Path) -> _Fleet:
    """A fresh fleet with an Attempt's workspace made by the claim's own adapter."""
    return _Fleet(tmp_path)


@dataclass(frozen=True, slots=True)
class _Trigger:
    """How to set up one exit trigger, and the ending it must reach."""

    lifecycle: Lifecycle
    container: SandboxStatus
    attempt: int
    heartbeat: str | None
    logs: str
    ending: type[EndingEvent]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


_TRIGGERS: dict[str, _Trigger] = {
    "retry": _Trigger(Lifecycle.ACTIVE, SandboxExited(exit_code=1), 1, None, "", Reaped),
    "escalate": _Trigger(Lifecycle.ACTIVE, SandboxExited(exit_code=1), 3, None, "", Escalated),
    "egress": _Trigger(Lifecycle.ACTIVE, SandboxRunning(), 1, None, _DENY, Escalated),
    "timeout": _Trigger(Lifecycle.ACTIVE, SandboxRunning(), 1, _ANCIENT, "", Reaped),
    "relinquish": _Trigger(Lifecycle.WITHDRAWN, SandboxRunning(), 1, None, "", Relinquished),
}


@dataclass(frozen=True, slots=True)
class _Planted:
    """What the agent left in its workspace for the host to trip over."""

    markers: tuple[Path, ...]
    link_target: Path


def _plant(fleet: _Fleet) -> _Planted:
    """As the agent: config markers and a symlink pointing out of the workspace."""
    markers: list[Path] = []
    for key in ("core.fsmonitor", "core.pager"):
        marker: Path = fleet.tmp / f"ran-{key}"
        _git("config", key, f"touch {marker}", cwd=fleet.workspace)
        markers.append(marker)
    target: Path = fleet.tmp / "host-file"
    target.write_text("host\n")
    (fleet.workspace / "escape").symlink_to(target)
    return _Planted(tuple(markers), target)


def _seed(
    trigger: _Trigger,
    fleet: _Fleet,
    fleet_root: Path,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
) -> None:
    """Claimed Attempt n of #7, its status written, its container in the trigger's state."""
    make_issue(_ITEM, title="x", state=trigger.lifecycle, tags=["fleet:claimed"])
    write(
        make_status(
            issue_id=_ITEM,
            runner_id=f"runner-{_ITEM}-a{trigger.attempt}",
            branch=_BRANCH,
            workspace=str(fleet.workspace),
            phase="tdd",
            attempt=trigger.attempt,
            last_heartbeat=trigger.heartbeat or _now(),
        ),
        fleet_root,
    )
    (fleet_root / str(_ITEM) / "base-commit").write_text(fleet.base.sha + "\n")
    fake_sandbox.seed(_PROJECT, trigger.container)
    fake_sandbox.logs_by_project[_PROJECT] = trigger.logs


def _exit_record(fleet_root: Path, attempt: int) -> dict[str, object]:
    """Read an exit record as a human would (the tick has no seam that reads it)."""
    path: Path = fleet_root / str(_ITEM) / f"exit-{attempt}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _the_ending(fake_board: FakeBoard) -> EndingEvent:
    [event] = fake_board.comments[_ITEM]
    assert isinstance(event, Reaped | Relinquished | Escalated)
    return event


def _assert_renders_what_happened(fleet: _Fleet, event: EndingEvent) -> None:
    """Eric's three assertions, in both dialects."""
    ref: str = quarantine_ref(_ITEM, event.attempt)
    for text in (
        render_ado_html(event, _TAGS, _ITEM),
        render_github_markdown(event, _TAGS, _ITEM),
    ):
        numbers: list[str] = re.findall(r"Attempt (\d+)", text)
        assert numbers == [str(event.attempt)]
        assert ("no commits kept: " in text) == (not fleet.resolves(ref))
        if fleet.resolves(ref):
            assert ref in text


@pytest.mark.parametrize("interrupted", [False, True], ids=["one-tick", "interrupted"])
@pytest.mark.parametrize("name", list(_TRIGGERS))
def test_every_trigger_runs_the_exit_and_ends_last(
    name: str,
    interrupted: bool,
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    trigger: _Trigger = _TRIGGERS[name]
    tip: str = fleet.commit()
    fleet.hand_over()
    planted: _Planted = _plant(fleet)
    _seed(trigger, fleet, fleet_root, fake_sandbox, make_issue, make_status)
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)
    seams: TickSeams = _tick_seams(fleet, fleet_root, make_seams)
    if interrupted:
        fake_sandbox.fail_teardown.add(_PROJECT)
        assert run_tick(seams, config) == 0
        assert fleet.workspace.is_dir()  # nothing ran after the failed teardown
        assert fake_board.comments.get(_ITEM, []) == []
        assert (fleet_root / str(_ITEM) / "pending-exit.json").is_file()
        fake_sandbox.fail_teardown.clear()

    assert run_tick(seams, config) == 0

    assert [marker for marker in planted.markers if marker.exists()] == []
    assert planted.link_target.read_text() == "host\n"
    assert not fleet.workspace.exists()
    assert _out("rev-parse", quarantine_ref(_ITEM, trigger.attempt), cwd=fleet.home) == tip
    assert not (fleet_root / str(_ITEM) / "pending-exit.json").exists()
    event: EndingEvent = _the_ending(fake_board)
    assert isinstance(event, trigger.ending)
    assert event.attempt == trigger.attempt  # n, never n + 1
    assert event.commits_kept == QuarantinedTip(
        attempt=trigger.attempt, ref=quarantine_ref(_ITEM, trigger.attempt), sha=tip
    )
    record: dict[str, object] = _exit_record(fleet_root, trigger.attempt)
    assert record["ending"] == event.__class__.__name__.lower()
    assert record["commits_kept"] == {
        "kept": True,
        "attempt": trigger.attempt,
        "ref": quarantine_ref(_ITEM, trigger.attempt),
        "sha": tip,
    }
    assert isinstance(event.commits_kept, QuarantinedTip)
    assert commits_clause(event.commits_kept) == (
        f"commits kept in quarantine ref {event.commits_kept.ref}"
    )
    _assert_renders_what_happened(fleet, event)


@pytest.mark.parametrize("name", list(_TRIGGERS))
def test_an_exit_with_commits_but_no_bundle_keeps_none_and_says_so(
    name: str,
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    trigger: _Trigger = _TRIGGERS[name]
    fleet.commit()  # the agent committed, but handed nothing over
    _seed(trigger, fleet, fleet_root, fake_sandbox, make_issue, make_status)
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)

    assert run_tick(_tick_seams(fleet, fleet_root, make_seams), config) == 0

    assert not fleet.resolves(quarantine_ref(_ITEM, trigger.attempt))
    assert not fleet.workspace.exists()
    event: EndingEvent = _the_ending(fake_board)
    assert isinstance(event.commits_kept, NoCommitsKept)
    assert commits_clause(event.commits_kept) == "no commits kept: no bundle handed over"
    record: dict[str, object] = _exit_record(fleet_root, trigger.attempt)
    assert record["commits_kept"] == {"kept": False, "cause": "no bundle handed over"}
    _assert_renders_what_happened(fleet, event)


def test_the_tick_never_reads_an_exit_record(
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # Juval's rule 1: a contradictory exit-1.json (a kept ref that doesn't exist,
    # the wrong ending) changes no decision and no board text.
    _seed(_TRIGGERS["retry"], fleet, fleet_root, fake_sandbox, make_issue, make_status)
    planted: dict[str, object] = {
        "attempt": 1,
        "ending": "relinquished",
        "edge": None,
        "attempt_budget": 99,
        "commits_kept": {"kept": True, "attempt": 1, "ref": "refs/heads/nope", "sha": "c" * 40},
        "manifest_read": {"present": True, "valid": True, "needs_decision": False},
    }
    (fleet_root / str(_ITEM) / "exit-1.json").write_text(json.dumps(planted))
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)

    assert run_tick(_tick_seams(fleet, fleet_root, make_seams), config) == 0

    event: EndingEvent = _the_ending(fake_board)
    assert isinstance(event, Reaped)
    assert isinstance(event.commits_kept, NoCommitsKept)
    record: dict[str, object] = _exit_record(fleet_root, 1)
    assert record["ending"] == "reaped"  # overwritten, never read


def test_the_exit_record_survives_the_next_claims_delete_of_the_ref(
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # Juval's rule 5: after the next claim deletes `<item>/1`, the exit record's
    # sha is the host's only trace of what the ref held.
    tip: str = fleet.commit()
    fleet.hand_over()
    _seed(_TRIGGERS["retry"], fleet, fleet_root, fake_sandbox, make_issue, make_status)
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)
    seams: TickSeams = _tick_seams(fleet, fleet_root, make_seams)

    assert run_tick(seams, config) == 0  # the exit: Reaped, requeued
    assert fake_board.item_state(_ITEM) == Lifecycle.QUEUED
    assert fleet.resolves(quarantine_ref(_ITEM, 1))
    # The contained flow writes no status file, so the next claim is Attempt 1 again.
    (fleet_root / str(_ITEM) / "status.json").unlink()

    assert run_tick(seams, config) == 0  # the next claim, of Attempt 1 again

    assert fake_board.item_state(_ITEM) == Lifecycle.ACTIVE
    assert not fleet.resolves(quarantine_ref(_ITEM, 1))
    kept: object = _exit_record(fleet_root, 1)["commits_kept"]
    assert kept == {"kept": True, "attempt": 1, "ref": quarantine_ref(_ITEM, 1), "sha": tip}


def test_an_unreadable_pending_exit_sets_only_its_increment_aside(
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    _seed(_TRIGGERS["retry"], fleet, fleet_root, fake_sandbox, make_issue, make_status)
    (fleet_root / str(_ITEM) / "pending-exit.json").write_text('{"ending": "finalized"}')
    make_issue(41, title="y")  # another Increment, claimable
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)

    assert run_tick(_tick_seams(fleet, fleet_root, make_seams), config) == 0

    out: str = capsys.readouterr().out
    assert f"#{_ITEM} left alone this tick — pending exit refused:" in out
    assert fake_sandbox.teardowns == []
    assert fleet.workspace.is_dir()
    assert fake_board.comments.get(_ITEM, []) == []
    assert "fleet:claimed" in fake_board.issues[_ITEM].tags
    # The tick went on: #41 was decided. #7 is still counted against the runner
    # cap (its sandbox may still be up), so with a cap of 1 nothing is claimed.
    assert "inflight=[7] claimable=[41]" in out


def test_a_pending_exit_that_cannot_be_written_starts_no_exit(
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    _seed(_TRIGGERS["retry"], fleet, fleet_root, fake_sandbox, make_issue, make_status)
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)

    def _refuse(_item_id: int, _fleet_root: Path, _pending: object) -> None:
        raise OSError("disk full")

    seams: TickSeams = _tick_seams(fleet, fleet_root, make_seams, write_pending_exit=_refuse)
    assert run_tick(seams, config) == 0

    assert "exit not started, the item stays claimed" in capsys.readouterr().out
    assert fake_sandbox.teardowns == []
    assert fleet.workspace.is_dir()
    assert "fleet:claimed" in fake_board.issues[_ITEM].tags
    assert fake_board.comments.get(_ITEM, []) == []


def test_a_dry_run_exit_writes_no_pending_exit_and_no_exit_record(
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    fleet.commit()
    fleet.hand_over()
    _seed(_TRIGGERS["retry"], fleet, fleet_root, fake_sandbox, make_issue, make_status)
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)

    assert run_tick(dry_run_seams(_tick_seams(fleet, fleet_root, make_seams)), config) == 0

    out: str = capsys.readouterr().out
    assert f"[dry-run] WOULD write the pending exit of #{_ITEM}" in out
    assert f"[dry-run] WOULD write the exit record of #{_ITEM}" in out
    assert f"[dry-run] WOULD delete the pending exit of #{_ITEM}" in out
    assert not (fleet_root / str(_ITEM) / "pending-exit.json").exists()
    assert not (fleet_root / str(_ITEM) / "exit-1.json").exists()
    assert fleet.workspace.is_dir()
    assert not fleet.resolves(quarantine_ref(_ITEM, 1))
    assert fake_board.comments.get(_ITEM, []) == []


# --- what an exit records as kept is monotone, like the ref (Juval, N57) --------

_ImportCall = Callable[[int, int, str, Path], CommitsKept]


@pytest.mark.parametrize("teardown_fails_once", [False, True], ids=["one-tick", "resumed"])
@pytest.mark.parametrize("exit_import", ["works", "fails"])
@pytest.mark.parametrize("gather", ["tip", "no-bundle", "import-failed"])
def test_no_commits_kept_is_said_exactly_when_the_ref_is_absent(
    gather: str,
    exit_import: str,
    teardown_fails_once: bool,
    fleet: _Fleet,
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The gather imports first (the container exited); the exit's own import may
    # follow, in this tick or the next. A failed import never touches the ref,
    # so a record of "none" after an earlier kept tip would lie (review, round two).
    tip: str = fleet.commit()
    if gather != "no-bundle":
        fleet.hand_over()
    _seed(_TRIGGERS["retry"], fleet, fleet_root, fake_sandbox, make_issue, make_status)
    config: SquadraConfig = make_config(fleet_home=fleet.home, workspace_dir=fleet.workspace.parent)
    access: BundleWorkspaceAccess = fleet.access(fleet_root=fleet_root)
    real: _ImportCall = access.import_commits
    calls: list[str] = []

    def _scripted(item_id: int, attempt: int, branch: str, workspace: Path) -> CommitsKept:
        first: bool = not calls
        calls.append("gather" if first else "exit")
        failing: bool = (first and gather == "import-failed") or (
            not first and exit_import == "fails"
        )
        if failing:
            return NoCommitsKept(NoCommitsCause.IMPORT_FAILED)  # transient: the ref untouched
        return real(item_id, attempt, branch, workspace)

    monkeypatch.setattr(access, "import_commits", _scripted)
    seams: TickSeams = make_seams(
        workspace=access, cleanup=DeterministicCleanup(fleet.home, teardown=lambda _p: True)
    )
    if teardown_fails_once:
        fake_sandbox.fail_teardown.add(_PROJECT)
        assert run_tick(seams, config) == 0
        fake_sandbox.fail_teardown.clear()
    assert run_tick(seams, config) == 0

    ref: str = quarantine_ref(_ITEM, 1)
    event: EndingEvent = _the_ending(fake_board)
    record: dict[str, object] = _exit_record(fleet_root, 1)
    kept: bool = gather == "tip" or (gather == "import-failed" and exit_import == "works")
    assert fleet.resolves(ref) is kept
    assert isinstance(event.commits_kept, QuarantinedTip) is kept
    assert record["commits_kept"] == commits_kept_as_json(event.commits_kept)
    assert ("no commits kept: " in last_error_of(event)) is (not fleet.resolves(ref))
    _assert_renders_what_happened(fleet, event)
    if kept:
        assert _out("rev-parse", ref, cwd=fleet.home) == tip
    if gather == "tip":
        assert calls == ["gather"]  # carried into the pending exit: never re-imported
