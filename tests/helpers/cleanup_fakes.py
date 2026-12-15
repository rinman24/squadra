"""An in-memory ``CleanupAccess`` fake for the deterministic-cleanup contract suite.

:class:`FakeCleanup` conforms structurally to :class:`squadra.cleanup.CleanupAccess`
and records what it was asked to do, so the contract suite can assert the
deterministic behavior (quarantine ref deleted, workspace removed, project torn
down) without a live git checkout or docker daemon — and without any LLM call.
Per-operation failures are seedable so the contract can pin the best-effort,
partial-result semantics.
"""

from dataclasses import dataclass, field
from pathlib import Path

from squadra.cleanup import CleanupResult


@dataclass
class FakeCleanup:
    """``CleanupAccess`` fake: records operations, seedable per-step failures."""

    # Increments / workspaces / projects this fake should report as failing to act on
    fail_quarantines: set[int] = field(default_factory=set[int])
    fail_workspaces: set[Path] = field(default_factory=set[Path])
    fail_projects: set[str] = field(default_factory=set[str])
    fail_ref_deletes: set[tuple[int, int]] = field(default_factory=set[tuple[int, int]])

    # recorded effects, for assertions
    deleted_quarantines: list[int] = field(default_factory=list[int])
    removed_workspaces: list[Path] = field(default_factory=list[Path])
    composed_down: list[str] = field(default_factory=list[str])
    deleted_refs: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])

    def delete_quarantine(self, item_id: int) -> bool:
        """Record the Increment's quarantine refs' deletion; honor a seeded failure."""
        self.deleted_quarantines.append(item_id)
        return item_id not in self.fail_quarantines

    def delete_quarantine_ref(self, item_id: int, attempt: int) -> bool:
        """Record the claim's delete of one quarantine ref; honor a seeded failure."""
        self.deleted_refs.append((item_id, attempt))
        return (item_id, attempt) not in self.fail_ref_deletes

    def remove_workspace(self, workspace: Path) -> bool:
        """Record the workspace removal; honor a seeded failure."""
        self.removed_workspaces.append(workspace)
        return workspace not in self.fail_workspaces

    def compose_down(self, project: str) -> bool:
        """Record the compose teardown; honor a seeded failure."""
        self.composed_down.append(project)
        return project not in self.fail_projects

    def finalize(self, item_id: int, workspace: Path, project: str) -> CleanupResult:
        """Run the deterministic sequence; every step runs (best-effort)."""
        return CleanupResult(
            quarantine_deleted=self.delete_quarantine(item_id),
            workspace_removed=self.remove_workspace(workspace),
            compose_down=self.compose_down(project),
        )
