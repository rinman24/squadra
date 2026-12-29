"""The tick's claim-only agent-credential check (SQ13a, Juval 2026-12-29, ledger N58).

The claude auth probe runs on the host with the host's own login and environment;
the agent runs in its container with only what ``ComposeSandbox`` hands ``up``
(``secrets.agent_environ``'s projection). A host with a stored ``claude`` login
passes the probe with no key in the agent's secrets, so the probe can't stand in
for the agent's credential. The check is over the projection itself: no
non-empty ``ANTHROPIC_API_KEY`` there, and the tick skips the claim/launch
decisions with a named reason, still reaps and finalizes, and retries next tick.
It runs before the remote and claude probes (cheap, no subprocess) and only
removes claims.
"""

from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from squadra.config import SquadraConfig
from squadra.domain import Finalized, Lifecycle
from squadra.remote_auth import RemoteAuthProbe, credential_for
from squadra.secrets import agent_credential_present
from squadra.status import FleetStatus, write
from squadra.supervisor import TickSeams, build_seams, dry_run_seams, run_tick
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.helpers.workspace_fakes import FakeWorkspace

# fleet_root, make_status, fake_board, make_issue, fake_sandbox, fake_cleanup,
# fake_workspace, make_seams, make_config are provided by tests/conftest.py

_NAMED_REASON: str = "no agent credential"


def _absent() -> bool:
    return False


def _present() -> bool:
    return True


def _always_ok() -> bool:
    return True


def _remote_ok() -> RemoteAuthProbe:
    credential = credential_for("https://github.com/acme/widgets.git")
    return RemoteAuthProbe(ok=True, host="github.com", credential=credential)


def _must_not_run_remote() -> RemoteAuthProbe:
    raise AssertionError("the remote probe must not run when the agent has no credential")


def _must_not_run_claude() -> bool:
    raise AssertionError("the claude probe must not run when the agent has no credential")


# --- the gate ------------------------------------------------------------------


def test_a_logged_in_host_with_no_agent_key_claims_nothing(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Juval's proof: auth_ok passes (a host with a stored claude login) and the
    # remote is healthy, but the agent's secrets hold no key. No claim, no up.
    make_issue(50, title="feat: fresh increment")
    seams: TickSeams = make_seams(
        agent_credential=_absent, remote_auth=_remote_ok, auth_ok=_always_ok
    )
    assert run_tick(seams, make_config()) == 0
    assert fake_board.item_state(50) == Lifecycle.QUEUED
    assert "fleet:claimed" not in fake_board.issues[50].tags
    assert fake_sandbox.launches == []
    out: str = capsys.readouterr().out
    assert _NAMED_REASON in out
    assert "ANTHROPIC_API_KEY" in out
    assert "skipped the claim/launch decisions" in out


def test_the_check_runs_before_both_probes(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(50, title="feat: fresh increment")
    seams: TickSeams = make_seams(
        agent_credential=_absent,
        remote_auth=_must_not_run_remote,
        auth_ok=_must_not_run_claude,
    )
    assert run_tick(seams, make_config()) == 0
    assert fake_board.item_state(50) == Lifecycle.QUEUED


def test_no_agent_key_still_finalizes_a_merged_increment(
    fleet_root: Path,
    fake_board: FakeBoard,
    fake_cleanup: FakeCleanup,
    make_issue: Callable[..., FakeIssue],
    make_status: Callable[..., FleetStatus],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # A missing agent key is no reason to stop reaping: the non-claim decisions run.
    make_issue(40, title="feat: merged", state=Lifecycle.DONE, tags=["fleet:claimed"])
    write(make_status(issue_id=40, runner_id="r", branch="feat/increment-40-merged"), fleet_root)
    fake_board.completed_prs["feat/increment-40-merged"] = "https://pr/40"
    make_issue(50, title="feat: fresh increment")

    assert run_tick(make_seams(agent_credential=_absent), make_config()) == 0

    assert fake_cleanup.deleted_quarantines == [40]
    assert any(isinstance(event, Finalized) for event in fake_board.comments[40])
    assert fake_board.item_state(50) == Lifecycle.QUEUED


def test_with_an_agent_key_the_claim_proceeds(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
) -> None:
    make_issue(50, title="feat: fresh increment")
    assert run_tick(make_seams(agent_credential=_present), make_config()) == 0
    assert fake_board.item_state(50) == Lifecycle.ACTIVE
    assert [spec.item_id for spec in fake_sandbox.launches] == [50]


def test_an_idle_tick_never_reports_the_missing_key(
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Claim-only, like the probes: no claim work, no check, no line.
    assert run_tick(make_seams(agent_credential=_absent), make_config()) == 0
    assert _NAMED_REASON not in capsys.readouterr().out


def test_tick_seams_default_to_no_agent_credential(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    fake_cleanup: FakeCleanup,
    fake_workspace: FakeWorkspace,
    make_issue: Callable[..., FakeIssue],
    make_config: Callable[..., SquadraConfig],
) -> None:
    # Fail closed: a TickSeams built without the check skips claims, never widens them.
    make_issue(50, title="feat: fresh increment")
    seams = TickSeams(
        board=fake_board,
        sandbox=fake_sandbox,
        cleanup=fake_cleanup,
        workspace=fake_workspace,
        remote_auth=_remote_ok,
        auth_ok=_always_ok,
    )
    assert run_tick(seams, make_config()) == 0
    assert fake_board.item_state(50) == Lifecycle.QUEUED
    assert fake_sandbox.launches == []


# --- the check over the projection ---------------------------------------------


@pytest.mark.parametrize(
    ("agent_env", "present"),
    [
        ({"ANTHROPIC_API_KEY": "sk-ant-xxx"}, True),
        ({}, False),
        ({"ANTHROPIC_API_KEY": ""}, False),  # an empty Key Vault value, passed through
        ({"ANTHROPIC_API_KEY": "  \n"}, False),
        ({"AZURE_DEVOPS_EXT_PAT": "pat", "GH_TOKEN": "gh"}, False),  # not the agent's key
    ],
)
def test_agent_credential_present_counts_empty_as_absent(
    agent_env: Mapping[str, str], present: bool
) -> None:
    assert agent_credential_present(agent_env) is present


@pytest.mark.parametrize(
    ("agent_env", "present"),
    [({"ANTHROPIC_API_KEY": "k"}, True), ({}, False), ({"ANTHROPIC_API_KEY": ""}, False)],
)
def test_build_seams_checks_the_same_secrets_it_hands_the_sandbox(
    make_config: Callable[..., SquadraConfig], agent_env: Mapping[str, str], present: bool
) -> None:
    # One check over the one mapping both entry points reach build_seams with.
    seams: TickSeams = build_seams(make_config(), agent_env=agent_env)
    assert seams.agent_credential() is present
    assert build_seams(make_config()).agent_credential() is False


# --- dry run -------------------------------------------------------------------


def test_a_dry_run_plans_claims_without_a_key_and_says_so(
    make_seams: Callable[..., TickSeams],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # As the probes are under dry run, the check is assumed to pass so the plan is
    # shown, but the line says a real tick would skip the claims.
    dry: TickSeams = dry_run_seams(make_seams(agent_credential=_absent))
    assert dry.agent_credential() is True
    out: str = capsys.readouterr().out
    assert "[dry-run]" in out
    assert _NAMED_REASON in out


def test_a_dry_run_with_a_key_says_nothing(
    make_seams: Callable[..., TickSeams],
    capsys: pytest.CaptureFixture[str],
) -> None:
    dry: TickSeams = dry_run_seams(make_seams(agent_credential=_present))
    assert dry.agent_credential() is True
    assert _NAMED_REASON not in capsys.readouterr().out
