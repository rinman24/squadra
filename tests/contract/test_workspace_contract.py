"""The ``WorkspaceAccess`` conformance suite (the claim's fetch, the workspace create).

Runs against BOTH the real :class:`squadra.workspace.BundleWorkspaceAccess` (driven
by a scripted git runner under ``tmp_path`` — no live git) and an in-memory
:class:`tests.helpers.workspace_fakes.FakeWorkspace`, via the parametrized
``workspace`` fixture. Any implementation that passes this suite satisfies the
seam contract: the fetch answers the base commit, and a workspace is made on its
branch at that base commit.
"""

from pathlib import Path

from squadra.workspace import BaseCommit, WorkspaceAccess, WorkspaceCreateResult
from tests.helpers.workspace_fakes import FAKE_BASE

# workspace is provided by tests/contract/conftest.py (parametrized over the real
# BundleWorkspaceAccess and FakeWorkspace)


def test_fetch_base_answers_a_base_commit(workspace: WorkspaceAccess) -> None:
    assert workspace.fetch_base("main") == FAKE_BASE


def test_read_base_answers_a_base_commit(workspace: WorkspaceAccess) -> None:
    base: BaseCommit | None = workspace.read_base("main")
    assert base == FAKE_BASE


def test_create_reports_success_on_the_branch(workspace: WorkspaceAccess, tmp_path: Path) -> None:
    result: WorkspaceCreateResult = workspace.create(
        branch="feat/increment-1-x-a1",
        workspace=tmp_path / "home.workspaces" / "feat+increment-1-x-a1",
        base=FAKE_BASE,
    )
    assert result == WorkspaceCreateResult(created=True, branch="feat/increment-1-x-a1")
