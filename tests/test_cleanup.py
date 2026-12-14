"""Unit tests for the deterministic ``CleanupAccess`` adapter (no live git/docker).

The adapter is exercised against a fake command runner (the injected DI seam,
mirroring ``AzCliAdo``'s ``run``), so no live git or docker daemon is required.
The contract behavior — that finalize is LLM-free and a pure sequence of
deterministic git/compose/disk steps — is covered by the contract suite in
``tests/contract/test_cleanup_contract.py``.

Every host-side **git** argv is built through :mod:`squadra.git_host` (#193), so
it carries ``-c core.hooksPath=/dev/null`` and a narrowly-scoped
``safe.directory``; these tests assert that hardening as well as the git verb.
The compose teardown is the shared ``teardown(project)`` verb, injected here.
"""

from collections.abc import Sequence
from pathlib import Path
import subprocess

from squadra.cleanup import CleanupResult, DeterministicCleanup, remove_tree_no_follow

_REPO = "/repo"


def _is_guarded_git(argv: Sequence[str], repo: str = _REPO) -> bool:
    """Whether a host-side git argv carries the #193 hardening for ``repo``."""
    tokens: list[str] = list(argv)
    return (
        tokens[0] == "git"
        and "core.hooksPath=/dev/null" in tokens
        and f"safe.directory={repo}" in tokens
        and "safe.directory=*" not in tokens
        and "-C" in tokens
        and tokens[tokens.index("-C") + 1] == repo
    )


def _git_subcommand(argv: Sequence[str]) -> list[str]:
    """The tokens after ``-C <repo>`` — the git verb and its args."""
    tokens: list[str] = list(argv)
    return tokens[tokens.index("-C") + 2 :]


class _RecordingRunner:
    """Configurable exit codes keyed on a sub-command token; records every argv."""

    def __init__(self, fail_on: tuple[tuple[str, ...], ...] = ()) -> None:
        # fail_on: tuples of trailing tokens whose op should return non-zero.
        self.fail_on: tuple[tuple[str, ...], ...] = fail_on
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str], cwd: object = None) -> int:
        argv: list[str] = list(args)
        self.calls.append(argv)
        for failing in self.fail_on:
            if tuple(argv[-len(failing) :]) == failing:
                return 1
        return 0


class _RecordingTeardown:
    """The injected shared teardown verb: records each project, fails those listed."""

    def __init__(self, fail: tuple[str, ...] = ()) -> None:
        self.fail: tuple[str, ...] = fail
        self.projects: list[str] = []

    def __call__(self, project: str) -> bool:
        self.projects.append(project)
        return project not in self.fail


class _Listing:
    """The injected ``list_refs`` runner: answers ``for-each-ref`` with ``refs``."""

    def __init__(self, refs: tuple[str, ...] = (), returncode: int = 0) -> None:
        self.refs: tuple[str, ...] = refs
        self.returncode: int = returncode
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        argv: list[str] = list(args)
        self.calls.append(argv)
        stdout: str = "".join(f"{ref}\n" for ref in self.refs)
        return subprocess.CompletedProcess(argv, self.returncode, stdout, "")


def _no_disk(_path: Path) -> bool:
    """A disk remover that touches nothing and succeeds."""
    return True


def test_delete_quarantine_deletes_every_ref_of_the_increment() -> None:
    # Retention (SQ7g2a): once the PR merges, every Attempt's quarantine ref goes.
    runner = _RecordingRunner()
    listing = _Listing(refs=("refs/squadra/quarantine/9/1", "refs/squadra/quarantine/9/2"))
    cleanup = DeterministicCleanup(
        fleet_home=_REPO,
        run=runner,
        remove_tree=_no_disk,
        teardown=_RecordingTeardown(),
        list_refs=listing,
    )
    assert cleanup.delete_quarantine(9) is True
    assert _is_guarded_git(listing.calls[0])
    assert _git_subcommand(listing.calls[0]) == [
        "for-each-ref",
        "--format=%(refname)",
        "refs/squadra/quarantine/9/",
    ]
    assert all(_is_guarded_git(call) for call in runner.calls)
    assert [_git_subcommand(call) for call in runner.calls] == [
        ["update-ref", "-d", "refs/squadra/quarantine/9/1"],
        ["update-ref", "-d", "refs/squadra/quarantine/9/2"],
    ]


def test_delete_quarantine_with_no_refs_succeeds_and_deletes_nothing() -> None:
    runner = _RecordingRunner()
    cleanup = DeterministicCleanup(
        fleet_home=_REPO,
        run=runner,
        remove_tree=_no_disk,
        teardown=_RecordingTeardown(),
        list_refs=_Listing(),
    )
    assert cleanup.delete_quarantine(9) is True
    assert runner.calls == []


def test_delete_quarantine_reports_failure_on_nonzero_exit() -> None:
    # One delete fails: the result is False, and the other ref is still tried.
    runner = _RecordingRunner(fail_on=(("refs/squadra/quarantine/9/1",),))
    cleanup = DeterministicCleanup(
        fleet_home=_REPO,
        run=runner,
        remove_tree=_no_disk,
        teardown=_RecordingTeardown(),
        list_refs=_Listing(refs=("refs/squadra/quarantine/9/1", "refs/squadra/quarantine/9/2")),
    )
    assert cleanup.delete_quarantine(9) is False
    assert len(runner.calls) == 2


def test_delete_quarantine_reports_failure_when_the_listing_fails() -> None:
    runner = _RecordingRunner()
    cleanup = DeterministicCleanup(
        fleet_home=_REPO,
        run=runner,
        remove_tree=_no_disk,
        teardown=_RecordingTeardown(),
        list_refs=_Listing(returncode=128),
    )
    assert cleanup.delete_quarantine(9) is False
    assert runner.calls == []


def test_cleanup_never_deletes_a_branch_in_fleet_home() -> None:
    # The Attempt's branch only ever lived in its workspace: `git branch -D` in
    # FLEET_HOME would fail every tick, or delete a human's branch of that name.
    runner = _RecordingRunner()
    cleanup = DeterministicCleanup(
        fleet_home=_REPO, run=runner, remove_tree=_no_disk, teardown=_RecordingTeardown()
    )
    cleanup.finalize(9, Path("/ws/increment-9"), "increment-9")
    assert not any("branch" in call for call in runner.calls)
    assert not any("worktree" in call for call in runner.calls)


def test_remove_workspace_removes_the_directory(tmp_path: Path) -> None:
    workspace: Path = tmp_path / "ws"
    (workspace / ".git" / "objects").mkdir(parents=True)
    (workspace / "file.txt").write_text("agent")
    cleanup = DeterministicCleanup(
        fleet_home=_REPO, run=_RecordingRunner(), teardown=_RecordingTeardown()
    )
    assert cleanup.remove_workspace(workspace) is True
    assert not workspace.exists()


def test_remove_workspace_never_follows_a_planted_symlink(tmp_path: Path) -> None:
    # The agent plants links pointing out of its workspace (to a host directory
    # and a host file); removal unlinks them and leaves their targets intact.
    host_dir: Path = tmp_path / "host"
    host_dir.mkdir()
    (host_dir / "keep.txt").write_text("host")
    workspace: Path = tmp_path / "ws"
    (workspace / "sub").mkdir(parents=True)
    (workspace / "out-dir").symlink_to(host_dir)
    (workspace / "sub" / "out-file").symlink_to(host_dir / "keep.txt")
    cleanup = DeterministicCleanup(
        fleet_home=_REPO, run=_RecordingRunner(), teardown=_RecordingTeardown()
    )
    assert cleanup.remove_workspace(workspace) is True
    assert not workspace.exists()
    assert (host_dir / "keep.txt").read_text() == "host"


def test_remove_tree_unlinks_a_symlinked_workspace_root(tmp_path: Path) -> None:
    host_dir: Path = tmp_path / "host"
    host_dir.mkdir()
    (host_dir / "keep.txt").write_text("host")
    workspace: Path = tmp_path / "ws"
    workspace.symlink_to(host_dir)
    assert remove_tree_no_follow(workspace) is True
    assert not workspace.is_symlink()
    assert (host_dir / "keep.txt").read_text() == "host"


def test_remove_workspace_of_an_absent_path_succeeds(tmp_path: Path) -> None:
    assert remove_tree_no_follow(tmp_path / "never-made") is True


def test_compose_down_goes_through_the_shared_teardown_verb() -> None:
    runner = _RecordingRunner()
    teardown = _RecordingTeardown()
    cleanup = DeterministicCleanup(
        fleet_home=_REPO, run=runner, remove_tree=_no_disk, teardown=teardown
    )
    assert cleanup.compose_down("increment-9") is True
    assert teardown.projects == ["increment-9"]
    assert runner.calls == []  # no compose argv of its own


def test_compose_down_reports_failure_on_a_failed_teardown() -> None:
    teardown = _RecordingTeardown(fail=("increment-9",))
    cleanup = DeterministicCleanup(
        fleet_home=_REPO, run=_RecordingRunner(), remove_tree=_no_disk, teardown=teardown
    )
    assert cleanup.compose_down("increment-9") is False


def test_finalize_runs_quarantine_then_workspace_then_compose_in_order() -> None:
    runner = _RecordingRunner()
    removed: list[Path] = []

    def remove(path: Path) -> bool:
        removed.append(path)
        return True

    teardown = _RecordingTeardown()
    cleanup = DeterministicCleanup(
        fleet_home=_REPO,
        run=runner,
        remove_tree=remove,
        teardown=teardown,
        list_refs=_Listing(refs=("refs/squadra/quarantine/9/2",)),
    )
    result: CleanupResult = cleanup.finalize(9, Path("/ws/increment-9"), "increment-9")
    assert result == CleanupResult(
        quarantine_deleted=True, workspace_removed=True, compose_down=True
    )
    assert _is_guarded_git(runner.calls[0])
    assert _git_subcommand(runner.calls[0]) == ["update-ref", "-d", "refs/squadra/quarantine/9/2"]
    assert removed == [Path("/ws/increment-9")]
    assert teardown.projects == ["increment-9"]


def test_finalize_reports_per_step_failure_without_aborting_the_sequence() -> None:
    # The workspace removal fails, but compose-down still runs (best effort,
    # deterministic): a leftover workspace must not block tearing the project down.
    runner = _RecordingRunner()
    cleanup = DeterministicCleanup(
        fleet_home=_REPO,
        run=runner,
        remove_tree=lambda _p: False,
        teardown=_RecordingTeardown(),
        list_refs=_Listing(refs=("refs/squadra/quarantine/9/1",)),
    )
    result: CleanupResult = cleanup.finalize(9, Path("/ws/increment-9"), "increment-9")
    assert result == CleanupResult(
        quarantine_deleted=True, workspace_removed=False, compose_down=True
    )
    assert len(runner.calls) == 1


def test_finalize_makes_no_llm_call() -> None:
    # The deterministic cleanup must never spawn claude: every command it issues
    # is git or docker, never a model call.
    runner = _RecordingRunner()
    cleanup = DeterministicCleanup(
        fleet_home=_REPO, run=runner, remove_tree=_no_disk, teardown=_RecordingTeardown()
    )
    cleanup.finalize(1, Path("/ws/x"), "x")
    assert all(call[0] in ("git", "docker") for call in runner.calls)
    assert not any("claude" in token for call in runner.calls for token in call)


def test_retire_quarantine_ref_deletes_only_that_attempts_ref() -> None:
    # The claim's retire: one guarded `update-ref -d` of (item, attempt), no listing.
    runner = _RecordingRunner()
    listing = _Listing(refs=("refs/squadra/quarantine/9/1",))
    cleanup = DeterministicCleanup(
        fleet_home=_REPO,
        run=runner,
        remove_tree=_no_disk,
        teardown=_RecordingTeardown(),
        list_refs=listing,
    )
    assert cleanup.retire_quarantine_ref(9, 2) is True
    assert listing.calls == []
    assert len(runner.calls) == 1
    assert _is_guarded_git(runner.calls[0])
    assert _git_subcommand(runner.calls[0]) == ["update-ref", "-d", "refs/squadra/quarantine/9/2"]


def test_retire_quarantine_ref_reports_a_failed_delete() -> None:
    runner = _RecordingRunner(fail_on=(("refs/squadra/quarantine/9/1",),))
    cleanup = DeterministicCleanup(
        fleet_home=_REPO,
        run=runner,
        remove_tree=_no_disk,
        teardown=_RecordingTeardown(),
        list_refs=_Listing(),
    )
    assert cleanup.retire_quarantine_ref(9, 1) is False
