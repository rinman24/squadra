"""Shared fixtures for squadra fleet unit tests (ADR-0001 tooling)."""

from collections.abc import Callable
import dataclasses
from pathlib import Path

import pytest

from squadra.config import (
    ADO_BASIC_STATES,
    DEFAULT_BASE_BRANCH,
    DEFAULT_BRANCH_TEMPLATE,
    DEFAULT_CLEANUP_SKILL,
    DEFAULT_PROVIDER,
    DEFAULT_QA_SKILL,
    DEFAULT_RUNNER_SKILL,
    DEFAULT_TDD_SKILL,
    ClaimScope,
    SquadraConfig,
    default_workspace_dir,
)
from squadra.constants import (
    DEFAULT_TAG_PREFIX,
    FLEET_EFFORT,
    FLEET_MODEL,
    HEARTBEAT_INTERVAL_SECONDS,
    STALENESS_THRESHOLD_SECONDS,
)
from squadra.domain import Lifecycle, LifecycleFacts
from squadra.git_host import FleetHome
from squadra.remote_auth import RemoteAuthProbe
from squadra.status import FleetStatus
from squadra.supervisor import TickSeams
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.helpers.workspace_fakes import FakeWorkspace


@pytest.fixture
def fleet_root(tmp_path: Path) -> Path:
    """Isolated fleet root so tests never touch a real .claude/fleet."""
    return tmp_path / "fleet"


@pytest.fixture
def default_status(tmp_path: Path) -> FleetStatus:
    """Stable, valid status instance for increment item #41.

    Its workspace lies under ``make_config``'s default ``workspace_dir``.
    """
    return FleetStatus(
        issue_id=41,
        runner_id="runner-41-a1",
        branch="feat/increment-41-example",
        workspace=str(default_workspace_dir(FleetHome(tmp_path)) / "feat+increment-41-example"),
        pr_url=None,
        phase="claiming",
        parked_state=None,
        worker_roster=(),
        started_at="2026-06-10T12:00:00+00:00",
        last_heartbeat="2026-06-10T12:00:00+00:00",
        attempt=1,
        last_error=None,
    )


@pytest.fixture
def make_status(default_status: FleetStatus) -> Callable[..., FleetStatus]:
    """Factory fixture — call with field overrides to produce a FleetStatus."""

    def _factory(**overrides: object) -> FleetStatus:
        return dataclasses.replace(default_status, **overrides)

    return _factory


@pytest.fixture
def fake_board() -> FakeBoard:
    """Empty in-memory board; seed with .add_issue(...)."""
    return FakeBoard()


@pytest.fixture
def make_issue(fake_board: FakeBoard) -> Callable[..., FakeIssue]:
    """Factory fixture — build a board work item (QUEUED, untagged) and seed it."""

    def _factory(item_id: int, **overrides: object) -> FakeIssue:
        base = FakeIssue(
            item_id=item_id, title=f"feat: increment {item_id}", state=Lifecycle.QUEUED
        )
        issue: FakeIssue = dataclasses.replace(base, **overrides)
        fake_board.add_issue(issue)
        return issue

    return _factory


@pytest.fixture
def fake_sandbox() -> FakeSandbox:
    """In-memory sandbox seam recording launch/teardown/exec; seed inspect status."""
    return FakeSandbox()


@pytest.fixture
def fake_cleanup() -> FakeCleanup:
    """In-memory deterministic-cleanup seam recording its finalize steps."""
    return FakeCleanup()


@pytest.fixture
def fake_workspace() -> FakeWorkspace:
    """In-memory workspace seam recording the claim's fetch and create."""
    return FakeWorkspace()


def _always_ok() -> bool:
    """Auth-probe stub that always passes — tests never run a real claude probe."""
    return True


def _no_refusals() -> tuple[str, ...]:
    """Claim-preconditions stub: the host passes every pure check."""
    return ()


def _remote_ok() -> RemoteAuthProbe:
    """Remote-probe stub that always passes — tests never run a real ``git ls-remote``."""
    return RemoteAuthProbe(ok=True)


@pytest.fixture
def make_seams(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    fake_workspace: FakeWorkspace,
) -> Callable[..., TickSeams]:
    """Factory fixture — tick seams over the shared fakes (override per test)."""

    def _factory(**overrides: object) -> TickSeams:
        base = TickSeams(
            board=fake_board,
            sandbox=fake_sandbox,
            cleanup=fake_cleanup,
            workspace=fake_workspace,
            claim_preconditions=_no_refusals,  # the host's pure claim preconditions hold
            remote_auth=_remote_ok,
            auth_ok=_always_ok,
        )
        return dataclasses.replace(base, **overrides)

    return _factory


@pytest.fixture
def make_config(fleet_root: Path, tmp_path: Path) -> Callable[..., SquadraConfig]:
    """Factory fixture — a SquadraConfig bound to the isolated fleet root.

    Built explicitly (not via ``load_config``) so tests are hermetic — never
    perturbed by ``FLEET_*`` env vars present in the dev container.
    """

    def _factory(**overrides: object) -> SquadraConfig:
        base = SquadraConfig(
            fleet_name="test-fleet",
            provider=DEFAULT_PROVIDER,
            base_branch=DEFAULT_BASE_BRANCH,
            tag_prefix=DEFAULT_TAG_PREFIX,
            tag_prefix_explicit=True,
            claim_scope=ClaimScope.WHOLE_BOARD,
            parent_scope_ids=(),
            states=ADO_BASIC_STATES,
            branch_template=DEFAULT_BRANCH_TEMPLATE,
            workspace_dir=default_workspace_dir(FleetHome(tmp_path)),
            runner_skill=DEFAULT_RUNNER_SKILL,
            tdd_skill=DEFAULT_TDD_SKILL,
            qa_skill=DEFAULT_QA_SKILL,
            cleanup_skill=DEFAULT_CLEANUP_SKILL,
            fleet_root=fleet_root,
            fleet_home=tmp_path,
            cap=2,
            max_attempts=3,
            model=FLEET_MODEL,
            effort=FLEET_EFFORT,
            heartbeat_interval_seconds=HEARTBEAT_INTERVAL_SECONDS,
            staleness_threshold_seconds=STALENESS_THRESHOLD_SECONDS,
        )
        return dataclasses.replace(base, **overrides)

    return _factory


@pytest.fixture
def default_facts() -> LifecycleFacts:
    """A benign baseline ``LifecycleFacts`` — a fleet-claimed increment mid-run.

    The neutral starting point is an in-flight, fleet-claimed increment whose
    container is running and fresh (no failure inputs, no manifest yet): the
    :class:`~squadra.domain.State.RUNNING` state. Each test overrides only the
    facts it exercises via the ``make_facts`` factory.
    """
    return LifecycleFacts(
        lifecycle=Lifecycle.ACTIVE,
        is_fleet_claimed=True,
        predecessors_done=True,
        predecessor_withdrawn=False,
        in_claim_scope=True,
        parked_tagged=False,
        failed_tagged=False,
        needs_decision_tagged=False,
        phase="tdd",
        parked_state=None,
        container_present=True,
        container_running=True,
        container_exit_code=None,
        heartbeat_stale=False,
        manifest_present=False,
        manifest_valid=False,
        manifest_needs_decision=False,
        commits_present=False,
        completed_pr_url=None,
        build_failed=False,
        egress_denied_host=None,
        pending_exit=False,
        attempt=1,
        max_attempts=3,
    )


@pytest.fixture
def make_facts(default_facts: LifecycleFacts) -> Callable[..., LifecycleFacts]:
    """Factory fixture — call with field overrides to produce a ``LifecycleFacts``."""

    def _factory(**overrides: object) -> LifecycleFacts:
        return dataclasses.replace(default_facts, **overrides)

    return _factory
