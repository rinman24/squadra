"""Unit tests for the ``WorkspaceAccess`` adapter, over a scripted git runner.

:class:`squadra.workspace.BundleWorkspaceAccess` is driven by
:class:`tests.helpers.workspace_fakes.ScriptedGit`, so no live git is needed; the
workspace path is under ``tmp_path`` (the create checks and makes its parent).
Real-git behaviour (no shared inodes, git working in the mount) lives in
``tests/test_workspace_git_dir.py``.

Every host-side git argv is built through :mod:`squadra.git_host` (#193), so it
carries ``-c core.hooksPath=/dev/null`` and a narrowly-scoped ``safe.directory``.
"""

from collections.abc import Sequence
from pathlib import Path
import subprocess

import pytest

from squadra.remote_auth import RemoteCredential, credential_for
from squadra.workspace import (
    BaseCommit,
    BundleWorkspaceAccess,
    WorkspaceCreateResult,
    quarantine_ref,
)
from tests.helpers.workspace_fakes import FAKE_BASE, ScriptedGit

_BRANCH = "feat/increment-9-x-a1"
_GITHUB_SSH: RemoteCredential | None = credential_for("git@github.com:owner/app.git")


def _ssh_credential() -> RemoteCredential | None:
    """The credential seam: an SSH remote (no ``-c`` overrides, ambient ssh)."""
    return _GITHUB_SSH


def _guarded_at(argv: Sequence[str], repo: Path) -> bool:
    """Whether a host-side argv carries the #193 hardening and runs at ``repo``."""
    tokens: list[str] = list(argv)
    return (
        tokens[0] == "git"
        and "core.hooksPath=/dev/null" in tokens
        and f"safe.directory={repo}" in tokens
        and "safe.directory=*" not in tokens
        and tokens[tokens.index("-C") + 1] == str(repo)
    )


def _access(home: Path, git: ScriptedGit) -> BundleWorkspaceAccess:
    return BundleWorkspaceAccess(
        fleet_home=home, run=git, credential=_ssh_credential, fleet_root=home / "fleet-root"
    )


def test_base_commit_refuses_a_ref_name() -> None:
    with pytest.raises(ValueError, match="full object name"):
        BaseCommit("origin/main")
    assert BaseCommit("a" * 40).sha == "a" * 40
    assert BaseCommit("c" * 64).sha == "c" * 64  # sha256 repositories


def test_quarantine_ref_is_keyed_by_attempt() -> None:
    assert quarantine_ref(41, 2) == "refs/squadra/quarantine/41/2"


def test_fetch_base_fetches_then_reads_origin_base_in_fleet_home(tmp_path: Path) -> None:
    git = ScriptedGit()
    assert _access(tmp_path, git).fetch_base("main") == FAKE_BASE
    assert all(_guarded_at(call, tmp_path) for call in git.calls)
    # fsck guards the import's fetch only: here, one old malformed object upstream
    # could block every claim (ledger N53).
    assert not any("fsckobjects" in token.lower() for call in git.calls for token in call)
    assert git.verbs() == [
        ("fetch", "origin"),
        ("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}"),
    ]


def test_fetch_base_fails_closed_without_a_credential(tmp_path: Path) -> None:
    git = ScriptedGit()
    access = BundleWorkspaceAccess(
        fleet_home=tmp_path, run=git, credential=lambda: None, fleet_root=tmp_path / "fleet-root"
    )
    assert access.fetch_base("main") is None
    assert git.calls == []


def test_a_failed_fetch_reads_no_base(tmp_path: Path) -> None:
    git = ScriptedGit(fail={"fetch"})
    assert _access(tmp_path, git).fetch_base("main") is None
    assert [verb[0] for verb in git.verbs()] == ["fetch"]


def test_read_base_refuses_output_that_is_not_an_object_name(tmp_path: Path) -> None:
    assert _access(tmp_path, ScriptedGit(base="not-a-sha")).read_base("main") is None


def test_create_inits_then_fetches_only_the_base_and_branches_at_it(tmp_path: Path) -> None:
    home: Path = tmp_path / "home"
    workspace: Path = tmp_path / "home.workspaces" / "feat+increment-9-x-a1"
    git = ScriptedGit()
    result: WorkspaceCreateResult = _access(home, git).create(_BRANCH, workspace, FAKE_BASE)
    assert result == WorkspaceCreateResult(created=True, branch=_BRANCH)
    assert workspace.parent.is_dir()  # workspace_dir is made on first use
    assert git.verbs() == [
        ("init", "--quiet", "--", str(workspace)),
        (
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-write-fetch-head",
            "--",
            str(home),
            FAKE_BASE.sha,
        ),
        ("checkout", "--quiet", "-b", _BRANCH, FAKE_BASE.sha),
        ("remote",),
        ("for-each-ref", "--format=%(refname)"),
        ("rev-parse", "HEAD"),
    ]
    # init names its directory; every later step runs in the workspace, and none
    # adds a remote, so there is nothing to strip.
    assert "-C" not in git.calls[0]
    assert all(_guarded_at(call, workspace) for call in git.calls[1:])


@pytest.mark.parametrize(
    ("remotes", "extra_refs"),
    [(["origin"], []), ([], ["refs/heads/main"]), ([], ["refs/tags/v1"])],
)
def test_create_fails_closed_on_any_remote_or_ref_but_the_branch(
    tmp_path: Path, remotes: list[str], extra_refs: list[str]
) -> None:
    # Juval (ledger N45): FLEET_HOME's local branches and tags are a human's
    # state; any of them in the workspace fails the create.
    workspace: Path = tmp_path / "ws"
    git = ScriptedGit(remotes=remotes, extra_refs=extra_refs)
    git_run = git.__call__

    def run_and_make(args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        completed = git_run(args)
        if "init" in args:
            workspace.mkdir()
        return completed

    access = BundleWorkspaceAccess(
        fleet_home=tmp_path,
        run=run_and_make,
        credential=_ssh_credential,
        fleet_root=tmp_path / "fleet-root",
    )
    assert access.create(_BRANCH, workspace, FAKE_BASE).created is False
    assert not workspace.exists()


def test_create_fails_closed_without_removing_a_path_it_cannot_see(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A1 (Juval, ledger N45): an unsearchable workspace_dir raises from the
    # existence probe; the create reports not-created, runs no git and removes
    # nothing (the path may be someone else's).
    workspace: Path = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "keep").write_text("x")
    real_exists = Path.exists

    def exists(self: Path) -> bool:
        if self == workspace:
            raise PermissionError(13, "Permission denied", str(self))
        return real_exists(self)

    monkeypatch.setattr(Path, "exists", exists)
    git = ScriptedGit()
    assert _access(tmp_path, git).create(_BRANCH, workspace, FAKE_BASE).created is False
    monkeypatch.undo()
    assert git.calls == []
    assert (workspace / "keep").read_text() == "x"


def test_create_refuses_an_existing_path(tmp_path: Path) -> None:
    workspace: Path = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "keep").write_text("x")
    git = ScriptedGit()
    assert _access(tmp_path, git).create(_BRANCH, workspace, FAKE_BASE).created is False
    assert git.calls == []
    assert (workspace / "keep").read_text() == "x"


@pytest.mark.parametrize("verb", ["init", "fetch", "checkout", "remote", "for-each-ref"])
def test_a_failed_step_creates_nothing(tmp_path: Path, verb: str) -> None:
    workspace: Path = tmp_path / "ws"
    git = ScriptedGit(fail={verb})
    original_run = git.__call__

    def run_and_make(args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        completed = original_run(args)
        if "init" in args and completed.returncode == 0:
            workspace.mkdir()  # what a real init leaves behind
        return completed

    access = BundleWorkspaceAccess(
        fleet_home=tmp_path,
        run=run_and_make,
        credential=_ssh_credential,
        fleet_root=tmp_path / "fleet-root",
    )
    assert access.create(_BRANCH, workspace, FAKE_BASE).created is False
    assert not workspace.exists()


def test_create_fails_closed_when_head_is_not_the_base(tmp_path: Path) -> None:
    git = ScriptedGit(base="d" * 40)
    assert _access(tmp_path, git).create(_BRANCH, tmp_path / "ws", FAKE_BASE).created is False
