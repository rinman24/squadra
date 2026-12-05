"""Unit tests for ``squadra.config``: the fail-closed claim scope and the state map.

``[board].claim_scope`` is required and has no default (WSQ1): nothing on a
board is claimable until the operator has declared what is. Loading fails with
``ConfigError`` when the declaration is missing, empty, unknown, or
contradicts ``parent_scope_ids``. The scope env vars (``FLEET_EPIC_IDS``,
``FLEET_PARENT_SCOPE_IDS``) are gone, so the toml is the only way in.
"""

from pathlib import Path

import pytest

from squadra import engines
from squadra.config import (
    CONFIG_FILENAME,
    ClaimScope,
    ConfigError,
    SquadraConfig,
    default_workspace_dir,
    item_in_claim_scope,
    load_config,
    parent_in_claim_scope,
)
from squadra.domain import Lifecycle
from squadra.git_host import FleetHome


def _load(tmp_path: Path, board_lines: str) -> SquadraConfig:
    path: Path = tmp_path / CONFIG_FILENAME
    path.write_text(
        f'[fleet]\nname = "test-fleet"\n[board]\nprovider = "ado"\n{board_lines}', encoding="utf-8"
    )
    return load_config(config_path=path, fleet_home=tmp_path)


def test_missing_claim_scope_fails_naming_both_options(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="claim_scope") as raised:
        _load(tmp_path, "")
    assert '"parents"' in str(raised.value)
    assert '"whole-board"' in str(raised.value)


def test_empty_claim_scope_fails_naming_both_options(tmp_path: Path) -> None:
    # `squadra init` scaffolds the key with an empty value; it must not load.
    with pytest.raises(ConfigError, match="claim_scope") as raised:
        _load(tmp_path, 'claim_scope = ""\n')
    assert '"parents"' in str(raised.value)
    assert '"whole-board"' in str(raised.value)


def test_unknown_claim_scope_fails(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="claim_scope"):
        _load(tmp_path, 'claim_scope = "everything"\n')


def test_parents_scope_without_ids_fails(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="parent_scope_ids"):
        _load(tmp_path, 'claim_scope = "parents"\n')
    with pytest.raises(ConfigError, match="parent_scope_ids"):
        _load(tmp_path, 'claim_scope = "parents"\nparent_scope_ids = []\n')


def test_whole_board_scope_with_ids_fails(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="parent_scope_ids"):
        _load(tmp_path, 'claim_scope = "whole-board"\nparent_scope_ids = [105]\n')


def test_parents_scope_with_ids_loads(tmp_path: Path) -> None:
    config = _load(tmp_path, 'claim_scope = "parents"\nparent_scope_ids = [105, 106]\n')
    assert config.claim_scope is ClaimScope.PARENTS
    assert config.parent_scope_ids == (105, 106)


def test_whole_board_scope_loads(tmp_path: Path) -> None:
    config = _load(tmp_path, 'claim_scope = "whole-board"\n')
    assert config.claim_scope is ClaimScope.WHOLE_BOARD
    assert config.parent_scope_ids == ()


@pytest.mark.parametrize("var", ["FLEET_EPIC_IDS", "FLEET_PARENT_SCOPE_IDS"])
def test_scope_env_vars_are_not_an_entry_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, var: str
) -> None:
    # The env layer can neither satisfy a missing declaration nor override one.
    monkeypatch.setenv(var, "139")
    with pytest.raises(ConfigError, match="claim_scope"):
        _load(tmp_path, "")
    config = _load(tmp_path, 'claim_scope = "whole-board"\n')
    assert config.parent_scope_ids == ()


# --- [board.states]: the four lifecycle buckets (ADR-0004) --------------------

_WHOLE_BOARD: str = 'claim_scope = "whole-board"\n'


def test_declared_withdrawn_bucket_maps_to_withdrawn(tmp_path: Path) -> None:
    config = _load(
        tmp_path,
        _WHOLE_BOARD + "[board.states]\n"
        'queued = ["New"]\nactive = ["Active"]\ndone = ["Closed"]\nwithdrawn = ["Removed"]\n',
    )
    assert config.states[Lifecycle.WITHDRAWN] == ("Removed",)


def test_withdrawn_bucket_is_optional(tmp_path: Path) -> None:
    # A board need not have a withdrawn column; ADO-Basic's inferred map has none.
    declared = _load(
        tmp_path,
        _WHOLE_BOARD + '[board.states]\nqueued = ["New"]\nactive = ["Active"]\ndone = ["Closed"]\n',
    )
    assert Lifecycle.WITHDRAWN not in declared.states
    assert Lifecycle.WITHDRAWN not in _load(tmp_path, _WHOLE_BOARD).states


def test_a_native_state_in_two_buckets_fails(tmp_path: Path) -> None:
    # Ambiguous: the item's bucket would depend on lookup order.
    with pytest.raises(ConfigError, match="'Closed'"):
        _load(
            tmp_path,
            _WHOLE_BOARD + "[board.states]\n"
            'queued = ["New"]\nactive = ["Active"]\ndone = ["Closed"]\nwithdrawn = ["Closed"]\n',
        )


# --- the one claim-scope predicate (SQ5f) -----------------------------------------


def test_engines_re_exports_the_one_predicate() -> None:
    """The adapters (via config) and the engines (via re-export) share one function."""
    assert engines.parent_in_claim_scope is parent_in_claim_scope


@pytest.mark.parametrize(
    ("scope", "ids", "parent", "expected"),
    [
        (ClaimScope.PARENTS, (200,), 200, True),
        (ClaimScope.PARENTS, (200,), 201, False),
        (ClaimScope.PARENTS, (200,), None, False),
    ],
)
def test_item_in_claim_scope_under_parents_reads_the_parent(
    scope: ClaimScope, ids: tuple[int, ...], parent: int | None, expected: bool
) -> None:
    reads: list[int | None] = []

    def read_parent() -> int | None:
        reads.append(parent)
        return parent

    assert item_in_claim_scope(read_parent, scope, ids) is expected
    assert reads == [parent]


def test_item_in_claim_scope_under_whole_board_never_reads_the_parent() -> None:
    def read_parent() -> int | None:
        raise AssertionError("whole-board scope does not depend on the parent")

    assert item_in_claim_scope(read_parent, ClaimScope.WHOLE_BOARD, ()) is True


# --- [pipeline] workspace_dir (SQ7g0's Q2 ruling, built in SQ7g1) -------------


def _load_pipeline(
    tmp_path: Path, pipeline_lines: str, *, fleet_root: Path | None = None
) -> SquadraConfig:
    home: Path = tmp_path / "home"
    home.mkdir(exist_ok=True)
    path: Path = home / CONFIG_FILENAME
    path.write_text(
        '[fleet]\nname = "test-fleet"\n[board]\nprovider = "ado"\n'
        f'claim_scope = "whole-board"\n[pipeline]\n{pipeline_lines}',
        encoding="utf-8",
    )
    return load_config(
        config_path=path,
        fleet_home=home,
        fleet_root=fleet_root if fleet_root is not None else home / ".claude" / "fleet",
    )


def test_with_no_workspace_dir_a_fleet_home_resolves_to_its_sibling(tmp_path: Path) -> None:
    config: SquadraConfig = _load_pipeline(tmp_path, "")
    assert config.workspace_dir == (tmp_path / "home.workspaces").resolve()
    assert config.workspace_dir.is_absolute()


def test_with_no_toml_a_temp_fleet_home_resolves_to_its_sibling(tmp_path: Path) -> None:
    home: Path = tmp_path / "app-backend"
    home.mkdir()
    assert default_workspace_dir(FleetHome(home)) == (tmp_path / "app-backend.workspaces").resolve()


def test_an_absolute_workspace_dir_outside_both_is_taken(tmp_path: Path) -> None:
    chosen: Path = tmp_path / "elsewhere" / "workspaces"
    config: SquadraConfig = _load_pipeline(tmp_path, f'workspace_dir = "{chosen}"\n')
    assert config.workspace_dir == chosen.resolve()


@pytest.mark.parametrize("table", ["pipeline", "board", "fleet"])
def test_a_toml_that_sets_worktree_dir_anywhere_is_refused(tmp_path: Path, table: str) -> None:
    home: Path = tmp_path / "home"
    home.mkdir()
    sections: dict[str, str] = {
        "fleet": 'name = "test-fleet"\n',
        "board": 'provider = "ado"\nclaim_scope = "whole-board"\n',
        "pipeline": "",
    }
    sections[table] += 'worktree_dir = ".claude/worktrees"\n'
    path: Path = home / CONFIG_FILENAME
    path.write_text("".join(f"[{name}]\n{body}" for name, body in sections.items()))
    with pytest.raises(ConfigError) as raised:
        load_config(config_path=path, fleet_home=home)
    message: str = str(raised.value)
    assert f"{table}.worktree_dir is no longer read" in message
    assert "Delete the line" in message
    assert "don't rename it to workspace_dir" in message
    assert str((tmp_path / "home.workspaces").resolve()) in message


def test_a_relative_workspace_dir_is_refused_not_reinterpreted(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as raised:
        _load_pipeline(tmp_path, 'workspace_dir = "workspaces"\n')
    message: str = str(raised.value)
    assert "must be an absolute path" in message
    assert "not read relative to FLEET_HOME" in message
    assert "delete the line" in message


@pytest.mark.parametrize("where", ["inside", "equal", "containing"])
def test_a_workspace_dir_overlapping_fleet_home_is_refused(tmp_path: Path, where: str) -> None:
    home: Path = (tmp_path / "home").resolve()
    chosen: Path = {
        "inside": home / ".claude" / "worktrees",
        "equal": home,
        "containing": tmp_path.resolve(),
    }[where]
    with pytest.raises(ConfigError) as raised:
        _load_pipeline(tmp_path, f'workspace_dir = "{chosen}"\n')
    message: str = str(raised.value)
    assert f"overlaps FLEET_HOME {home}" in message
    assert "outside FLEET_HOME and fleet_root" in message


def test_a_workspace_dir_overlapping_fleet_root_is_refused(tmp_path: Path) -> None:
    fleet_root: Path = (tmp_path / "state").resolve()
    with pytest.raises(ConfigError, match=f"overlaps fleet_root {fleet_root}"):
        _load_pipeline(tmp_path, f'workspace_dir = "{fleet_root / "ws"}"\n', fleet_root=fleet_root)


def test_a_workspace_dir_reaching_fleet_home_through_a_symlink_is_refused(
    tmp_path: Path,
) -> None:
    home: Path = tmp_path / "home"
    home.mkdir()
    link: Path = tmp_path / "looks-outside"
    link.symlink_to(home)
    with pytest.raises(ConfigError, match="overlaps FLEET_HOME"):
        _load_pipeline(tmp_path, f'workspace_dir = "{link / "ws"}"\n')


def test_the_default_is_refused_when_fleet_root_sits_inside_it(tmp_path: Path) -> None:
    fleet_root: Path = tmp_path / "home.workspaces" / "state"
    with pytest.raises(ConfigError) as raised:
        _load_pipeline(tmp_path, "", fleet_root=fleet_root)
    message: str = str(raised.value)
    assert "the default workspace_dir" in message
    assert "overlaps fleet_root" in message
