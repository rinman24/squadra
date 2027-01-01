"""Regression tests for the dry-run tick: it physically cannot mutate (F4, #168).

The 2026-06-11 incident this guards against: a ``FLEET_MAX_RUNNERS=0`` tick billed
as a "read-only smoke" finalized two already-done items, because the cap only zeroes
the *claim* budget — the non-claim decisions still mutate. The fix is a boundary,
not a flag: ``dry_run_seams`` wraps every mutating seam, so a dry-run tick with
finalize-, reap- AND claim-eligible work performs zero writes anywhere (board,
sandbox, cleanup, workspace, increment-context, local fleet state) while still reporting
every would-be action. The exhaustiveness invariant is checked directly: every
mutating ``TickSeams`` field differs from the production default under dry-run, and
the read seams stay real.
"""

from collections.abc import Callable, Mapping, Sequence
import copy
from pathlib import Path

import pytest

from squadra import supervisor
from squadra.board import AzCliAdo
from squadra.cleanup import DeterministicCleanup
from squadra.config import SquadraConfig
from squadra.domain import IncrementRequest, Lifecycle, SandboxExited
from squadra.dry_run import DryRunCleanup, DryRunWorkspace
from squadra.remote_auth import RemoteAuthProbe
from squadra.sandbox import DOCKER_ENV_PASSTHROUGH_ENV, ComposeSandbox, DryRunSandbox
from squadra.status import FleetStatus, load, write
from squadra.supervisor import (
    ReadOnlyBoard,
    TickSeams,
    build_seams,
    dry_run_seams,
    run_tick,
)
from squadra.workspace import BundleWorkspaceAccess
from tests.helpers.cleanup_fakes import FakeCleanup
from tests.helpers.fleet_fakes import FakeBoard, FakeIssue
from tests.helpers.sandbox_fakes import FakeSandbox
from tests.helpers.workspace_fakes import FakeWorkspace

# fleet_root, make_status, fake_board, make_issue, fake_sandbox, fake_cleanup,
# fake_workspace, make_seams, make_config are provided by tests/conftest.py

_ANCIENT: str = "2020-01-01T00:00:00+00:00"  # stale for any real clock
_MUTATING_CALLS: tuple[str, ...] = ("set_state", "add_tag", "remove_tag", "add_comment")


def test_dry_run_tick_mutates_nothing_and_reports_every_would_be_action(
    fleet_root: Path,
    tmp_path: Path,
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
    # Seed work that exercises every seam in one tick:
    # #40 finalize-eligible (done + fleet:claimed + completed PR),
    make_issue(40, title="feat: merged", state=Lifecycle.DONE, tags=["fleet:claimed"])
    write(
        make_status(issue_id=40, runner_id="r-40", branch="feat/increment-40-merged"),
        fleet_root,
    )
    fake_board.completed_prs["feat/increment-40-merged"] = "https://pr/40"
    # #41 reap-eligible (active + fleet:claimed, container exited non-zero -> crash),
    make_issue(41, title="feat: example", state=Lifecycle.ACTIVE, tags=["fleet:claimed"])
    write(make_status(phase="tdd", last_heartbeat=_ANCIENT), fleet_root)
    fake_sandbox.seed("squadra-test-fleet-increment-41", SandboxExited(exit_code=1))
    # #50 claim-eligible (queued, untagged, unblocked).
    make_issue(50, title="feat: fresh increment")

    issues_before = copy.deepcopy(fake_board.issues)
    status_before: FleetStatus = load(41, fleet_root)

    seams: TickSeams = dry_run_seams(make_seams())
    assert run_tick(seams, make_config()) == 0

    # Zero board mutations.
    assert [call for call in fake_board.calls if call[0] in _MUTATING_CALLS] == []
    assert fake_board.issues == issues_before
    assert fake_board.comments == {}
    # Zero sandbox mutations (no launch / teardown), zero cleanup, zero workspace change.
    assert fake_sandbox.launches == []
    assert fake_sandbox.teardowns == []
    assert fake_cleanup.deleted_quarantines == []
    assert fake_cleanup.removed_workspaces == []
    assert fake_cleanup.composed_down == []
    assert fake_cleanup.deleted_refs == []
    assert fake_workspace.fetched == []
    assert fake_workspace.created == []
    # Zero local fleet-state writes.
    assert load(41, fleet_root) == status_before  # status file untouched
    assert not (fleet_root / "50").exists()  # no claimed-at marker, no base commit

    # The would-be actions are still planned and reported.
    out: str = capsys.readouterr().out
    assert "WOULD delete every quarantine ref under refs/squadra/quarantine/40/" in out
    assert "WOULD remove workspace" in out
    assert "WOULD compose down -v project 'squadra-test-fleet-increment-40'" in out
    assert "WOULD remove tag 'fleet:claimed' from #40" in out
    assert "WOULD comment on #40" in out
    assert f"WOULD remove workspace {make_config().workspace_dir}" in out  # reap of #41
    assert "WOULD move #41 to queued" in out
    assert "WOULD tear down sandbox squadra-test-fleet-increment-41" in out
    assert "WOULD fetch origin" in out  # claim of #50
    assert (
        "WOULD delete quarantine ref refs/squadra/quarantine/50/1" in out
    )  # the claim's ref delete
    assert "WOULD write the base commit of #50" in out
    assert "WOULD create workspace" in out
    assert "on branch 'feat/increment-50-fresh-increment'" in out  # default template
    assert "WOULD inject increment context" in out
    assert "WOULD move #50 to active" in out
    assert "WOULD add tag 'fleet:claimed' to #50" in out
    assert "WOULD launch sandbox squadra-test-fleet-increment-50" in out


def test_dry_run_skips_the_auth_probe_but_still_plans_the_claim(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Claimable work normally triggers the auth preflight; in dry-run even the probe
    # is a side effect (a spawned `claude -p`), so it must be skipped-and-logged.
    make_issue(50, title="feat: fresh increment")

    def _probe_must_not_run() -> bool:
        raise AssertionError("dry-run must never invoke the real auth probe")

    seams: TickSeams = dry_run_seams(make_seams(auth_ok=_probe_must_not_run))
    assert run_tick(seams, make_config()) == 0
    out: str = capsys.readouterr().out
    assert "WOULD run the claude auth preflight" in out
    assert "WOULD launch sandbox squadra-test-fleet-increment-50" in out
    assert fake_sandbox.launches == []


def test_dry_run_skips_the_pat_probe_but_still_plans_the_claim(
    fake_board: FakeBoard,
    fake_sandbox: FakeSandbox,
    make_issue: Callable[..., FakeIssue],
    make_seams: Callable[..., TickSeams],
    make_config: Callable[..., SquadraConfig],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Claimable work normally triggers the remote preflight; in dry-run even the probe
    # is a side effect (a spawned `git ls-remote`), so it must be skipped-and-logged.
    make_issue(50, title="feat: fresh increment")

    def _probe_must_not_run() -> RemoteAuthProbe:
        raise AssertionError("dry-run must never invoke the real remote probe")

    seams: TickSeams = dry_run_seams(make_seams(remote_auth=_probe_must_not_run))
    assert run_tick(seams, make_config()) == 0
    out: str = capsys.readouterr().out
    assert "WOULD run the git remote auth preflight" in out
    assert "WOULD launch sandbox squadra-test-fleet-increment-50" in out
    assert fake_sandbox.launches == []


def test_build_seams_wraps_every_mutating_seam_in_dry_run(
    make_config: Callable[..., SquadraConfig],
) -> None:
    config: SquadraConfig = make_config()
    real: TickSeams = build_seams(config)
    assert isinstance(real.board, AzCliAdo)
    assert isinstance(real.sandbox, ComposeSandbox)
    assert isinstance(real.cleanup, DeterministicCleanup)
    assert isinstance(real.workspace, BundleWorkspaceAccess)

    dry: TickSeams = build_seams(config, dry_run=True)
    # Every mutating seam is wrapped by its write-blocking decorator.
    assert isinstance(dry.board, ReadOnlyBoard)
    assert isinstance(dry.sandbox, DryRunSandbox)
    assert isinstance(dry.cleanup, DryRunCleanup)
    assert isinstance(dry.workspace, DryRunWorkspace)
    # The callable mutating seams differ from the production defaults...
    assert dry.remote_auth is not real.remote_auth
    assert dry.auth_ok is not real.auth_ok
    assert dry.write_context is not real.write_context
    assert dry.update_status is not real.update_status
    assert dry.write_base_commit is not real.write_base_commit
    assert dry.remove_base_commit is not real.remove_base_commit
    assert dry.write_claimed_at is not real.write_claimed_at
    assert dry.write_fleet_stamp is not real.write_fleet_stamp
    # The exit's host records (SQ7g2b): the pending exit and the exit record.
    assert dry.write_pending_exit is not real.write_pending_exit
    assert dry.delete_pending_exit is not real.delete_pending_exit
    assert dry.write_exit_record is not real.write_exit_record
    # The import (a write during the gather, SQ7g2a) is the wrapped workspace's:
    # the decorator's own import, never the real adapter's.
    assert type(dry.workspace).import_commits is DryRunWorkspace.import_commits
    # commits_present reads the quarantine ref the absorbed import never wrote, so
    # it is replaced by the dry-run approximation...
    assert dry.commits_present is not real.commits_present
    # ...while the fact-gathering READ seams stay real (pure reads, plan needs them).
    assert dry.read_manifest is real.read_manifest
    assert dry.read_pending_exit is real.read_pending_exit


def test_read_only_board_passes_reads_through(
    fake_board: FakeBoard,
    make_issue: Callable[..., FakeIssue],
) -> None:
    make_issue(40, title="feat: merged", state=Lifecycle.DONE, tags=["fleet:claimed"])
    fake_board.completed_prs["feat/increment-40-merged"] = "https://pr/40"
    client = ReadOnlyBoard(fake_board)
    assert [ref.item_id for ref in client.items_in_state(Lifecycle.DONE)] == [40]
    assert client.item_state(40) == Lifecycle.DONE
    assert client.completed_pr_url("feat/increment-40-merged") == "https://pr/40"
    assert client.item_links(40).parent_id is None


def test_read_only_board_absorbs_create_increment_and_finishing_a_partial_item(
    fake_board: FakeBoard,
) -> None:
    """The wrapped board raises if reached; the dry run returns 0 or the item it would finish."""
    client = ReadOnlyBoard(fake_board)
    request: IncrementRequest = IncrementRequest("A:I1", 200, (), "I1", "")
    assert client.create_increment(request) == 0
    assert client.create_increment(request, partial_item=77) == 77


def test_main_engages_dry_run_from_the_flag_and_the_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    seen: list[bool] = []

    def _spy_build_seams(
        config: SquadraConfig,
        *,
        dry_run: bool = False,
        agent_env: Mapping[str, str] | None = None,
        docker_env_passthrough: Sequence[str] = (),
        docker_env_refusal: str | None = None,
        remote_refusal: str | None = None,
    ) -> TickSeams:
        seen.append(dry_run)
        raise SystemExit(0)  # never reach the real tick

    monkeypatch.setattr(supervisor, "build_seams", _spy_build_seams)
    (tmp_path / "squadra.toml").write_text(
        '[fleet]\nname = "test-fleet"\n[board]\nclaim_scope = "whole-board"\n'
    )
    argv: list[str] = ["--fleet-root", str(tmp_path), "--fleet-home", str(tmp_path)]
    with pytest.raises(SystemExit):
        supervisor.main([*argv, "--dry-run"])
    monkeypatch.setattr(supervisor, "FLEET_DRY_RUN", True)
    with pytest.raises(SystemExit):
        supervisor.main(argv)
    monkeypatch.setattr(supervisor, "FLEET_DRY_RUN", False)
    with pytest.raises(SystemExit):
        supervisor.main(argv)
    assert seen == [True, True, False]


def test_main_hands_the_sandbox_only_the_agents_secrets(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # ADR-0002 §11 in code (N38): ``squadra tick`` projects the agent's secrets
    # from the host (the API key alone); ``fleet-tick`` passes its fetch's.
    seen: list[Mapping[str, str] | None] = []

    def _spy_build_seams(
        config: SquadraConfig,
        *,
        dry_run: bool = False,
        agent_env: Mapping[str, str] | None = None,
        docker_env_passthrough: Sequence[str] = (),
        docker_env_refusal: str | None = None,
        remote_refusal: str | None = None,
    ) -> TickSeams:
        seen.append(agent_env)
        raise SystemExit(0)

    monkeypatch.setattr(supervisor, "build_seams", _spy_build_seams)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "host-key")
    monkeypatch.setenv("AZURE_DEVOPS_EXT_PAT", "host-pat")
    monkeypatch.setenv("GH_TOKEN", "host-gh-token")
    (tmp_path / "squadra.toml").write_text(
        '[fleet]\nname = "test-fleet"\n[board]\nclaim_scope = "whole-board"\n'
    )
    argv: list[str] = ["--fleet-root", str(tmp_path), "--fleet-home", str(tmp_path)]
    with pytest.raises(SystemExit):
        supervisor.main(argv)
    with pytest.raises(SystemExit):
        supervisor.main(argv, agent_env={"ANTHROPIC_API_KEY": "fetched-key"})
    assert seen == [{"ANTHROPIC_API_KEY": "host-key"}, {"ANTHROPIC_API_KEY": "fetched-key"}]


def test_build_seams_gives_the_compose_sandbox_the_agent_env(
    monkeypatch: pytest.MonkeyPatch,
    make_config: Callable[..., SquadraConfig],
) -> None:
    built: list[Mapping[str, str] | None] = []

    passed: list[Sequence[str]] = []

    def _recording_compose(
        *, agent_env: Mapping[str, str] | None = None, passthrough: Sequence[str] = ()
    ) -> ComposeSandbox:
        built.append(agent_env)
        passed.append(passthrough)
        return ComposeSandbox(agent_env=agent_env, passthrough=passthrough)

    monkeypatch.setattr(supervisor, "ComposeSandbox", _recording_compose)
    config: SquadraConfig = make_config()
    supervisor.build_seams(
        config, agent_env={"ANTHROPIC_API_KEY": "k"}, docker_env_passthrough=("AGENT_UID",)
    )
    assert built == [{"ANTHROPIC_API_KEY": "k"}]
    assert passed == [("AGENT_UID",)]


def test_main_hands_build_seams_the_hosts_docker_passthrough(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    seen: list[Sequence[str]] = []

    def _spy_build_seams(
        config: SquadraConfig,
        *,
        dry_run: bool = False,
        agent_env: Mapping[str, str] | None = None,
        docker_env_passthrough: Sequence[str] = (),
        docker_env_refusal: str | None = None,
        remote_refusal: str | None = None,
    ) -> TickSeams:
        seen.append(docker_env_passthrough)
        raise SystemExit(0)

    monkeypatch.setattr(supervisor, "build_seams", _spy_build_seams)
    monkeypatch.setenv(DOCKER_ENV_PASSTHROUGH_ENV, "AGENT_UID, AGENT_GID")
    (tmp_path / "squadra.toml").write_text(
        '[fleet]\nname = "test-fleet"\n[board]\nclaim_scope = "whole-board"\n'
    )
    argv: list[str] = ["--fleet-root", str(tmp_path), "--fleet-home", str(tmp_path)]
    with pytest.raises(SystemExit):
        supervisor.main(argv)
    assert seen == [("AGENT_UID", "AGENT_GID")]


def test_main_degrades_a_passthrough_that_names_a_credential(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # N58 (Juval): a bad list refuses claims, not the tick. build_seams gets no
    # passthrough at all (never the names that passed) and the refusal's reason.
    built: list[tuple[Sequence[str], str | None]] = []

    def _spy_build_seams(
        config: SquadraConfig,
        *,
        dry_run: bool = False,
        agent_env: Mapping[str, str] | None = None,
        docker_env_passthrough: Sequence[str] = (),
        docker_env_refusal: str | None = None,
        remote_refusal: str | None = None,
    ) -> TickSeams:
        built.append((docker_env_passthrough, docker_env_refusal))
        raise SystemExit(0)

    monkeypatch.setattr(supervisor, "build_seams", _spy_build_seams)
    monkeypatch.setenv(DOCKER_ENV_PASSTHROUGH_ENV, "AGENT_UID,GH_TOKEN")
    (tmp_path / "squadra.toml").write_text(
        '[fleet]\nname = "test-fleet"\n[board]\nclaim_scope = "whole-board"\n'
    )
    argv: list[str] = ["--fleet-root", str(tmp_path), "--fleet-home", str(tmp_path)]
    with pytest.raises(SystemExit):
        supervisor.main(argv)
    assert len(built) == 1
    passthrough, refusal = built[0]
    assert passthrough == ()
    assert refusal is not None
    assert "GH_TOKEN" in refusal


def test_build_seams_refuses_a_partial_passthrough_with_a_refusal(
    make_config: Callable[..., SquadraConfig],
) -> None:
    with pytest.raises(ValueError, match="never in part"):
        supervisor.build_seams(
            make_config(), docker_env_passthrough=("AGENT_UID",), docker_env_refusal="bad"
        )


def test_main_fails_closed_without_a_declared_claim_scope(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # No squadra.toml at all: the tick stops at the scope check, before any seam.
    built: list[bool] = []

    def _spy_build_seams(
        config: SquadraConfig,
        *,
        dry_run: bool = False,
        agent_env: Mapping[str, str] | None = None,
        docker_env_passthrough: Sequence[str] = (),
        docker_env_refusal: str | None = None,
        remote_refusal: str | None = None,
    ) -> TickSeams:
        built.append(dry_run)
        raise SystemExit(0)

    monkeypatch.setattr(supervisor, "build_seams", _spy_build_seams)
    argv: list[str] = ["--fleet-root", str(tmp_path), "--fleet-home", str(tmp_path)]

    assert supervisor.main([*argv, "--dry-run"]) == 1
    assert built == []
    err: str = capsys.readouterr().err
    assert "claim_scope is required" in err
    assert "Traceback" not in err
