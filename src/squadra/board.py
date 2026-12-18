"""The board ResourceAccess seam, its Azure DevOps adapter, and the registry.

``BoardAccess`` is the provider-neutral contract the supervisor passes depend
on — it speaks the neutral ``Lifecycle`` state, ``WorkItem`` records, and
structured ``CommentEvent`` values, never board-native state strings or markup.
``AzCliAdo`` is the concrete az-CLI-backed adapter: it maps native states to and
from ``Lifecycle`` via the configured state map, renders comment events to ADO
HTML, and validates the configured names against the live board. ``build_board``
is the hardcoded provider registry (the composition-root seam) — name maps to an
adapter factory: ``ado`` here, ``github`` in :mod:`squadra.github_board`, ``fake``
in :mod:`squadra.fake_board`.

A *native state* is the provider-side name ``[board.states]`` maps from to a
``Lifecycle`` bucket. On ADO it is stored (``System.State``); on GitHub it is
computed from the issue's closure and its project Status (see
:func:`squadra.github_board.native_state`).
"""

import base64
from collections.abc import Callable, Mapping, Sequence
import json
import os
import subprocess
import tempfile
from typing import Final, Protocol, cast

from squadra.config import (
    ADO_BASIC_STATES,
    ClaimScope,
    ConfigError,
    SquadraConfig,
    item_in_claim_scope,
)
from squadra.domain import (
    AttemptBudgetExhausted,
    Claimed,
    CommentEvent,
    CommitsKept,
    Escalated,
    EscalationCause,
    Finalized,
    IncrementRequest,
    Lifecycle,
    OriginRecord,
    Reaped,
    Relinquished,
    RolledBack,
    Tags,
    WorkItem,
    WorkItemLinks,
    evidence_of,
)
from squadra.workspace import NoCommitsKept, quarantine_prefix

_PREDECESSOR_REL: Final[str] = "System.LinkTypes.Dependency-Reverse"
_PARENT_REL: Final[str] = "System.LinkTypes.Hierarchy-Reverse"


class BoardValidationError(RuntimeError):
    """Raised when the configuration does not resolve against the live board."""


class StateWriteRefusedError(BoardValidationError):
    """Raised when the board refuses to move one item out of where it is.

    Provider-neutral: GitHub raises it for a closed issue, which squadra never
    reopens (ADR-0006 decision 4). The tick catches it per item and goes on
    (ledger N20, ruling 6); every other ``BoardValidationError`` still ends it.
    """


class TagWriteError(RuntimeError):
    """Raised when a tag write does not survive its post-write read-back."""


class BoardAccess(Protocol):
    """The provider-neutral board operations the supervisor passes need."""

    def items_in_state(self, state: Lifecycle) -> tuple[WorkItem, ...]:
        """Return all work items whose native state maps to ``state`` (none if unmapped)."""
        ...

    def completed_pr_url(self, branch: str) -> str | None:
        """Return the completed PR for ``branch`` vs the base branch, if any."""
        ...

    def item_links(self, item_id: int) -> WorkItemLinks:
        """Return parent / predecessor links of one work item."""
        ...

    def in_claim_scope(self, item_id: int) -> bool:
        """Whether ``[board].claim_scope`` lets the fleet claim this work item.

        The adapter answers from its own construction-time scope, so the
        supervisor never interprets how a provider expresses scope (WSQ1, SQ5f).
        Every adapter today answers :func:`~squadra.config.item_in_claim_scope`
        on the item's parent link, the predicate ``squadra board scope`` and
        ``queue_increment`` use.
        """
        ...

    def item_state(self, item_id: int) -> Lifecycle:
        """Return the neutral lifecycle bucket of one work item.

        A native state that maps to no bucket raises ``BoardValidationError``;
        it is never defaulted to a bucket. So does a partial item, which is
        in no bucket until its create commits (:meth:`create_increment`).
        """
        ...

    def set_state(self, item_id: int, state: Lifecycle) -> None:
        """Transition a work item into the native state of ``state``.

        A raw write: the transition rule is the caller's
        (:func:`squadra.engines.check_transition`).
        """
        ...

    def add_tag(self, item_id: int, tag: str) -> None:
        """Add ``tag`` to the work item (idempotent)."""
        ...

    def remove_tag(self, item_id: int, tag: str) -> None:
        """Remove ``tag`` from the work item."""
        ...

    def add_comment(self, item_id: int, event: CommentEvent) -> None:
        """Add a discussion comment, rendering ``event`` to native markup."""
        ...

    def validate_config(self) -> None:
        """Resolve the configuration against the live board; raise loud on mismatch.

        A mismatch is a configured state the board lacks, or a board state that
        maps to no lifecycle bucket.
        """
        ...

    def create_increment(self, request: IncrementRequest, partial_item: int | None = None) -> int:
        """Land one item in the QUEUED bucket and return its id.

        The item carries ``request``'s Origin (stored as given, never parsed),
        its parent and predecessor links, title and body, and reads back exactly
        through :meth:`items_with_origin`. One business write. If the provider
        needs several calls, the adapter keeps four obligations so that no tick
        can claim the item before its links exist, and a crash part-way leaves
        an item a retry can find and finish (SQ2c, ledger N8):

        1. The Origin, title and body go on with the first call that creates
           the item. An item never exists without its Origin.
        2. Until the last write, the item is in no bucket: :meth:`items_in_state`
           returns it for none of the four. This is an absence the adapter
           recognises structurally, not a native state.
        3. Meanwhile :meth:`items_with_origin` still returns it, marked
           partial (``lifecycle`` ``None``).
        4. One write commits the item, the one that puts it in QUEUED. It comes
           last, and nothing follows it.

        With ``partial_item``, the adapter finishes that item instead of
        creating one: it adds whatever of ``request`` is missing, each write
        idempotent, makes the commit write last, and returns the same id. The
        caller has already checked the item carries ``request``'s Origin, is
        partial and agrees with ``request``. A raw write: claim scope,
        idempotency and that check are the caller's
        (:class:`squadra.increments.IncrementBoard`).
        """
        ...

    def items_with_origin(self) -> tuple[OriginRecord, ...]:
        """Return every item on this board that carries an Origin, in every bucket.

        Board-wide, never filtered by claim scope, and unkeyed: two items that
        carry one Origin are both returned. Items with no Origin are left out.
        Partial items (a create not yet committed, :meth:`create_increment`
        obligation 3) are included, with ``lifecycle`` ``None``.
        """
        ...


# --- ADO comment rendering ----------------------------------------------------


def render_ado_html(event: CommentEvent, tags: Tags, item_id: int) -> str:  # noqa: PLR0911 - one return per event
    """Render a structured ``CommentEvent`` on ``item_id`` to one ADO discussion HTML comment."""
    match event:
        case Claimed(runner_id=runner_id, branch=branch, when=when):
            return (
                f"<p>fleet: claimed by supervisor — runner <code>{runner_id}</code>, "
                f"branch <code>{branch}</code>, {when}.</p>"
            )
        case RolledBack(reason=reason):
            return f"<p>fleet: {reason} — claim rolled back.</p>"
        case Finalized(pr_url=pr_url, branch=branch):
            return (
                f'<p>fleet: finalized — PR completed (<a href="{pr_url}">{pr_url}</a>), '
                f"branch <code>{branch}</code> cleaned up.</p>"
            )
        case Reaped(attempt=attempt, edge=edge, commits_kept=kept):
            return (
                f"<p>fleet: reaped — Attempt {attempt} {evidence_of(edge)}. Sandbox torn "
                f"down, workspace removed, {_ado_commits(kept)}. Requeued.</p>"
            )
        case Relinquished(attempt=attempt, branch=branch, commits_kept=kept):
            return (
                f"<p>fleet: relinquished — withdrawn in flight during Attempt {attempt}. "
                f"Sandbox torn down, workspace removed, {_ado_commits(kept)}. "
                f"<code>{branch}</code> and any PR, if pushed, are left as they are.</p>"
            )
        case Escalated(attempt=attempt, commits_kept=kept) as escalated:
            return (
                f"<p>fleet: escalated, {escalated.cause} — {_escalated_what(escalated)} "
                f"Tagged <code>{tags.failed}</code> for a human. Sandbox torn down, workspace "
                f"removed, {_ado_commits(kept)}. To triage, inspect or delete "
                f"<code>{_quarantine_glob(item_id)}</code> in <code>FLEET_HOME</code>.</p>"
            )
        case AttemptBudgetExhausted(charged=charged, attempt_budget=budget):
            return (
                f"<p>fleet: claim declined, attempt budget exhausted — {charged} of {budget} "
                f"Attempts charged, so no Attempt was started. Tagged <code>{tags.failed}</code> "
                f"for a human. Commits kept by earlier Attempts are under "
                f"<code>{_quarantine_glob(item_id)}</code> in <code>FLEET_HOME</code>.</p>"
            )


def render_github_markdown(event: CommentEvent, tags: Tags, item_id: int) -> str:  # noqa: PLR0911 - one return per event
    """Render a structured ``CommentEvent`` on ``item_id`` to one GitHub Markdown comment.

    Deliberately a distinct dialect from :func:`render_ado_html` (Markdown, not
    HTML) so the contract suite cannot accidentally depend on one provider's
    markup.
    """
    match event:
        case Claimed(runner_id=runner_id, branch=branch, when=when):
            return f"**fleet: claimed** by `{runner_id}` on `{branch}` ({when})."
        case RolledBack(reason=reason):
            return f"**fleet:** {reason} — claim rolled back."
        case Finalized(pr_url=pr_url, branch=branch):
            return f"**fleet: finalized** — PR [{pr_url}]({pr_url}), `{branch}` cleaned up."
        case Reaped(attempt=attempt, edge=edge, commits_kept=kept):
            return (
                f"**fleet: reaped** — Attempt {attempt} {evidence_of(edge)}. Sandbox torn "
                f"down, workspace removed, {_markdown_commits(kept)}. Requeued."
            )
        case Relinquished(attempt=attempt, branch=branch, commits_kept=kept):
            return (
                f"**fleet: relinquished** — withdrawn in flight during Attempt {attempt}. "
                f"Sandbox torn down, workspace removed, {_markdown_commits(kept)}. "
                f"`{branch}` and any PR, if pushed, are left as they are."
            )
        case Escalated(attempt=attempt, commits_kept=kept) as escalated:
            return (
                f"**fleet: escalated, {escalated.cause}** — {_escalated_what(escalated)} "
                f"Tagged `{tags.failed}` for a human. Sandbox torn down, workspace removed, "
                f"{_markdown_commits(kept)}. To triage, inspect or delete "
                f"`{_quarantine_glob(item_id)}` in `FLEET_HOME`."
            )
        case AttemptBudgetExhausted(charged=charged, attempt_budget=budget):
            return (
                f"**fleet: claim declined, attempt budget exhausted** — {charged} of {budget} "
                f"Attempts charged, so no Attempt was started. Tagged `{tags.failed}` for a "
                f"human. Commits kept by earlier Attempts are under "
                f"`{_quarantine_glob(item_id)}` in `FLEET_HOME`."
            )


def _quarantine_glob(item_id: int) -> str:
    """Name every quarantine ref of an Increment, as a human would list them."""
    return f"{quarantine_prefix(item_id)}*"


def _escalated_what(escalated: Escalated) -> str:
    """Word what happened to the escalated Attempt, by its cause (Eric, N50).

    The egress text names no host: the denied host is a name the agent chose,
    so it stays in the log, never on the board.
    """
    if escalated.cause is EscalationCause.EGRESS_DENIED:
        return (
            f"Attempt {escalated.attempt} was denied egress, a security signal, "
            "so it is not retried."
        )
    return (
        f"Attempt {escalated.attempt} {evidence_of(escalated.edge)}; the attempt budget "
        f"of {escalated.attempt_budget} is exhausted."
    )


def _ado_commits(kept: CommitsKept) -> str:
    """Render the commits clause in ADO's HTML (plain text: ``commits_clause``)."""
    if isinstance(kept, NoCommitsKept):
        return f"no commits kept: {kept.cause}"
    return f"commits kept in quarantine ref <code>{kept.ref}</code>"


def _markdown_commits(kept: CommitsKept) -> str:
    """Render the commits clause in GitHub's Markdown (plain text: ``commits_clause``)."""
    if isinstance(kept, NoCommitsKept):
        return f"no commits kept: {kept.cause}"
    return f"commits kept in quarantine ref `{kept.ref}`"


# --- az CLI adapter ----------------------------------------------------------


def _run_az(args: Sequence[str]) -> str:
    """Run an az command and return stdout (raises on a non-zero exit)."""
    result: subprocess.CompletedProcess[str] = subprocess.run(
        ["az", *args], capture_output=True, text=True, check=True
    )
    return result.stdout


def _run_curl(args: Sequence[str]) -> str:
    """Run a curl command and return stdout (raises on a non-zero exit)."""
    result: subprocess.CompletedProcess[str] = subprocess.run(
        ["curl", *args], capture_output=True, text=True, check=True
    )
    return result.stdout


def _pat_basic_auth() -> str:
    """Return the Basic-auth token for the ambient Azure DevOps PAT."""
    pat: str = os.environ.get("AZURE_DEVOPS_EXT_PAT", "")
    if not pat:
        raise RuntimeError(
            "fleet supervisor: AZURE_DEVOPS_EXT_PAT is not set; the REST tag write "
            "authenticates with the same PAT the az CLI uses"
        )
    return base64.b64encode(f":{pat}".encode()).decode()


class AzCliAdo:
    """``BoardAccess`` backed by the az CLI (the devbox's authenticated transport)."""

    def __init__(  # noqa: PLR0913 - Constructor is a DI seam
        self,
        run: Callable[[Sequence[str]], str] = _run_az,
        project: str | None = None,
        *,
        http_run: Callable[[Sequence[str]], str] = _run_curl,
        organization: str | None = None,
        states: Mapping[Lifecycle, tuple[str, ...]] = ADO_BASIC_STATES,
        base_branch: str = "main",
        tags: Tags = Tags(),
        claim_scope: ClaimScope,
        parent_scope_ids: tuple[int, ...],
    ) -> None:
        """Wire the adapter to its command runners and board configuration.

        ``project`` names the Azure DevOps project for the REST route parameter
        and ``organization`` the org base URL for direct REST calls; when
        omitted, each is resolved once from the configured az defaults on first
        use. ``http_run`` runs curl for the REST tag write (the one operation
        the az CLI cannot route — see :meth:`_write_tags`). ``states`` is the
        Lifecycle→native-state map (set writes use the first native name of a
        bucket); ``base_branch`` is the PR target; ``tags`` is the fleet tag
        vocabulary used when rendering comments. ``claim_scope`` and
        ``parent_scope_ids`` are ``[board]``'s, with no default (WSQ1).
        """
        self._run = run
        self._http_run = http_run
        self._project = project
        self._organization = organization
        self._states = states
        self._base_branch = base_branch
        self._tags = tags
        self._claim_scope = claim_scope
        self._parent_scope_ids = parent_scope_ids

    def items_in_state(self, state: Lifecycle) -> tuple[WorkItem, ...]:
        """Return work items whose native state maps to ``state``, via WIQL REST.

        ``az boards query`` produces no output under the devbox's az-CLI /
        azure-devops extension pairing, so the query goes through ``az devops
        invoke`` instead: ``wit/wiql`` for the matching ids, then
        ``wit/workitemsbatch`` for their fields.
        """
        names: tuple[str, ...] = self._states.get(state, ())
        if not names:
            return ()  # no native state maps to this bucket (e.g. no withdrawn column)
        in_clause: str = ", ".join(f"'{name}'" for name in names)
        wiql: str = (
            "SELECT [System.Id] FROM WorkItems "
            "WHERE [System.TeamProject] = @project "
            "AND [System.WorkItemType] = 'Issue' "
            f"AND [System.State] IN ({in_clause})"
        )
        ids: list[int] = _wiql_ids(self._invoke_json("wiql", {"query": wiql}))
        if not ids:
            return ()
        batch: str = self._invoke_json(
            "workitemsbatch",
            {"ids": ids, "fields": ["System.Id", "System.Title", "System.Tags"]},
        )
        value: object = _json_object(batch).get("value")
        items: list[object] = cast("list[object]", value) if isinstance(value, list) else []
        return _work_items_from_items(items)

    def _resolve_project(self) -> str:
        """Return the project for REST routes, resolving the az default once."""
        if self._project is None:
            self._project = _configured_default(self._run, "project")
        return self._project

    def _resolve_organization(self) -> str:
        """Return the org base URL for REST calls, resolving the az default once."""
        if self._organization is None:
            self._organization = _configured_default(self._run, "organization").rstrip("/")
        return self._organization

    def _invoke_json(self, resource: str, body: dict[str, object]) -> str:
        """POST ``body`` to a project-scoped ``wit`` REST resource.

        Thin wrapper over :meth:`_invoke` that scopes the call to the resolved
        project and returns JSON — the shape the WIQL / batch reads expect.
        """
        return self._invoke(
            resource,
            body,
            http_method="POST",
            route_parameters=[f"project={self._resolve_project()}"],
        )

    def _invoke(
        self,
        resource: str,
        body: object,
        *,
        http_method: str,
        route_parameters: Sequence[str],
    ) -> str:
        """Invoke a ``wit`` REST resource via ``az devops invoke``.

        ``az devops invoke`` reads its request payload from ``--in-file`` only,
        so ``body`` is serialized to a temp file (removed in ``finally``). POST
        reads only: PATCH by id is unroutable through ``az devops invoke`` (see
        :meth:`_write_tags`), which is why the tag write does not come through
        here.
        """
        with tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        ) as handle:
            json.dump(body, handle)
            in_file: str = handle.name
        try:
            return self._run(
                [
                    "devops",
                    "invoke",
                    "--area",
                    "wit",
                    "--resource",
                    resource,
                    "--route-parameters",
                    *route_parameters,
                    "--http-method",
                    http_method,
                    "--in-file",
                    in_file,
                    "--api-version",
                    "7.1",
                    "-o",
                    "json",
                ]
            )
        finally:
            os.unlink(in_file)

    def item_links(self, item_id: int) -> WorkItemLinks:
        """Read parent / predecessor relations from the work item."""
        out: str = self._run(
            [
                "boards",
                "work-item",
                "show",
                "--id",
                str(item_id),
                "--expand",
                "relations",
                "-o",
                "json",
            ]
        )
        return _parse_item_links(out)

    def in_claim_scope(self, item_id: int) -> bool:
        """Whether the claim scope covers the item, by its parent link (read only under parents)."""
        return item_in_claim_scope(
            lambda: self.item_links(item_id).parent_id, self._claim_scope, self._parent_scope_ids
        )

    def completed_pr_url(self, branch: str) -> str | None:
        """Find a completed PR from ``branch`` into the base branch, if one exists."""
        out: str = self._run(
            [
                "repos",
                "pr",
                "list",
                "--source-branch",
                branch,
                "--target-branch",
                self._base_branch,
                "--status",
                "completed",
                "-o",
                "json",
            ]
        )
        if not out.strip():
            return None
        raw: object = json.loads(out)
        if not isinstance(raw, list) or not raw:
            return None
        first: object = cast("list[object]", raw)[0]
        if not isinstance(first, dict):
            return None
        pr: dict[str, object] = cast("dict[str, object]", first)
        url: object = pr.get("url")
        if isinstance(url, str):
            return url
        pr_id: object = pr.get("pullRequestId")
        return f"PR {pr_id}" if isinstance(pr_id, int) else None

    def item_state(self, item_id: int) -> Lifecycle:
        """Read the work item's native ``System.State`` and map it to a bucket."""
        fields: dict[str, object] = _show_fields(self._run, item_id)
        native: object = fields.get("System.State")
        return self._lifecycle_of(native if isinstance(native, str) else "")

    def _lifecycle_of(self, native: str) -> Lifecycle:
        """Reverse-map a native state to its bucket; an unmapped state raises.

        ``validate_config`` refuses a board with an unmapped state, so reaching
        the raise means the board changed since the preflight. Defaulting would
        be silent: an unmapped withdrawn column read as QUEUED is claimable.
        """
        for lifecycle, names in self._states.items():
            if native in names:
                return lifecycle
        raise BoardValidationError(
            f"native state {native!r} maps to no lifecycle bucket; fix squadra.toml [board.states]"
        )

    def set_state(self, item_id: int, state: Lifecycle) -> None:
        """Transition the work item into the first native name of ``state``."""
        names: tuple[str, ...] = self._states.get(state, ())
        if not names:
            raise BoardValidationError(
                f"no native state maps to {state.value!r}; fix squadra.toml [board.states]"
            )
        native: str = names[0]
        self._run(
            ["boards", "work-item", "update", "--id", str(item_id), "--state", native, "-o", "none"]
        )

    def add_tag(self, item_id: int, tag: str) -> None:
        """Append ``tag`` to System.Tags (read-append-write)."""
        tags: list[str] = self._current_tags(item_id)
        if tag in tags:
            return
        self._write_tags(item_id, [*tags, tag])

    def remove_tag(self, item_id: int, tag: str) -> None:
        """Filter ``tag`` out of System.Tags."""
        tags: list[str] = self._current_tags(item_id)
        if tag not in tags:
            return
        self._write_tags(item_id, [item for item in tags if item != tag])

    def add_comment(self, item_id: int, event: CommentEvent) -> None:
        """Render ``event`` to ADO HTML and add it as a discussion comment."""
        self._run(
            [
                "boards",
                "work-item",
                "update",
                "--id",
                str(item_id),
                "--discussion",
                render_ado_html(event, self._tags, item_id),
                "-o",
                "none",
            ]
        )

    def validate_config(self) -> None:
        """Check the configured state map against the project's Issue states, both ways.

        This is the safety mechanism: a configured name the board lacks, or a
        board state the map leaves out, fails the startup preflight loudly
        rather than silently mis-mutating the board or misreading an item.
        """
        available: set[str] = self._board_state_names()
        configured: set[str] = {name for names in self._states.values() for name in names}
        missing: list[str] = sorted(configured - available)
        if missing:
            raise BoardValidationError(
                f"configured board state(s) {missing} not found among this project's "
                f"Issue states {sorted(available)}; fix squadra.toml [board.states]"
            )
        unmapped: list[str] = sorted(available - configured)
        if unmapped:
            raise BoardValidationError(
                f"this project's Issue state(s) {unmapped} map to no lifecycle bucket; "
                "map each in squadra.toml [board.states] (queued/active/done/withdrawn)"
            )

    def create_increment(self, request: IncrementRequest, partial_item: int | None = None) -> int:
        """Not supported: the ADO adapter has no write half (claude-skills DB-D1)."""
        raise NotImplementedError(
            f"the ado provider cannot queue increments (origin {request.origin!r}); "
            "board writes ship with the GitHub adapter"
        )

    def items_with_origin(self) -> tuple[OriginRecord, ...]:
        """Not supported: the ADO adapter stores no Origin (claude-skills DB-D1)."""
        raise NotImplementedError(
            "the ado provider cannot list increments by origin; "
            "board writes ship with the GitHub adapter"
        )

    def _board_state_names(self) -> set[str]:
        """Return the names of the Issue work-item-type's states on the live board."""
        out: str = self._run(
            [
                "devops",
                "invoke",
                "--area",
                "wit",
                "--resource",
                "workItemTypeStates",
                "--route-parameters",
                f"project={self._resolve_project()}",
                "type=Issue",
                "--api-version",
                "7.1",
                "-o",
                "json",
            ]
        )
        value: object = _json_object(out).get("value")
        names: set[str] = set()
        if isinstance(value, list):
            for entry in cast("list[object]", value):
                if isinstance(entry, dict):
                    name: object = cast("dict[str, object]", entry).get("name")
                    if isinstance(name, str):
                        names.add(name)
        return names

    def _current_tags(self, item_id: int) -> list[str]:
        fields: dict[str, object] = _show_fields(self._run, item_id)
        raw: object = fields.get("System.Tags")
        if not isinstance(raw, str) or not raw.strip():
            return []
        return [part.strip() for part in raw.split(";") if part.strip()]

    def _write_tags(self, item_id: int, tags: list[str]) -> None:
        """Replace System.Tags wholesale via a REST op:replace, then verify.

        Neither az path can do this. ``az boards work-item update --fields``
        applies add/merge semantics to the multi-value, semicolon-laden Tags
        string rather than a clean replace, and ``az devops invoke`` cannot
        PATCH ``wit/workitems`` by id at all — the CLI resolves the resource to
        the create route (``workitems/${type}``) and dies with ``KeyError:
        'type'`` (verified live 2026-06-12). The write therefore goes straight
        to the REST API via curl, authenticated with the same
        ``AZURE_DEVOPS_EXT_PAT`` the az CLI uses, passed through a curl config
        file so the secret never appears in argv.

        The post-write read-back guards the original silent-drop failure mode:
        the tags are re-read and any divergence from the intended set (order-
        and case-insensitive — ADO normalizes both) raises ``TagWriteError``.
        """
        auth: str = _pat_basic_auth()
        patch: list[dict[str, str]] = [
            {"op": "replace", "path": "/fields/System.Tags", "value": "; ".join(tags)}
        ]
        with tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        ) as handle:
            json.dump(patch, handle)
            body_file: str = handle.name
        with tempfile.NamedTemporaryFile(
            "w", suffix=".cfg", delete=False, encoding="utf-8"
        ) as handle:
            handle.write(f'header = "Authorization: Basic {auth}"\n')
            auth_file: str = handle.name
        try:
            self._http_run(
                [
                    "-sS",
                    "--fail-with-body",
                    "-K",
                    auth_file,
                    "-X",
                    "PATCH",
                    "-H",
                    "Content-Type: application/json-patch+json",
                    "--data",
                    f"@{body_file}",
                    f"{self._resolve_organization()}/_apis/wit/workitems/{item_id}?api-version=7.1",
                ]
            )
        finally:
            os.unlink(body_file)
            os.unlink(auth_file)
        written: list[str] = self._current_tags(item_id)
        if {tag.casefold() for tag in written} != {tag.casefold() for tag in tags}:
            raise TagWriteError(
                f"tag write to work item {item_id} did not stick: intended "
                f"{sorted(tags)!r}, board now has {sorted(written)!r}"
            )


# --- provider registry (composition-root seam) --------------------------------

ProviderFactory = Callable[[SquadraConfig], BoardAccess]


def _build_ado(config: SquadraConfig) -> BoardAccess:
    """Construct the ADO adapter from the resolved configuration."""
    return AzCliAdo(
        states=config.states,
        base_branch=config.base_branch,
        tags=config.tags,
        claim_scope=config.claim_scope,
        parent_scope_ids=config.parent_scope_ids,
    )


def _build_github(config: SquadraConfig) -> BoardAccess:
    """Construct the GitHub adapter over ``[board.github]``'s repository and project."""
    from squadra.github_board import GhApiGitHub  # noqa: PLC0415 - import cycle
    from squadra.repo import target_remote_url  # noqa: PLC0415 - only GitHub reads origin

    if config.github is None:
        raise ConfigError('[board.github] is required for provider "github"')
    return GhApiGitHub(
        config.github,
        states=config.states,
        base_branch=config.base_branch,
        tags=config.tags,
        claim_scope=config.claim_scope,
        parent_scope_ids=config.parent_scope_ids,
        read_origin=lambda: target_remote_url(config.fleet_home),
    )


def _build_fake(config: SquadraConfig) -> BoardAccess:
    """Construct the fake provider over ``<FLEET_HOME>/.squadra/fake-board.json``."""
    from squadra.fake_board import JsonFileBoard, fake_board_path  # noqa: PLC0415 - import cycle

    return JsonFileBoard(
        fake_board_path(config.fleet_home),
        states=config.states,
        tags=config.tags,
        claim_scope=config.claim_scope,
        parent_scope_ids=config.parent_scope_ids,
    )


# Hardcoded name → adapter factory. New providers register here; out-of-tree
# entry-point plugins are a deferred future volatility, not built now. ``fake``
# is a local JSON-file board for tests and end-to-end runs without a live board.
PROVIDERS: Final[dict[str, ProviderFactory]] = {
    "ado": _build_ado,
    "github": _build_github,
    "fake": _build_fake,
}


def build_board(config: SquadraConfig) -> BoardAccess:
    """Build the configured provider's ``BoardAccess`` adapter (the registry)."""
    try:
        factory: ProviderFactory = PROVIDERS[config.provider]
    except KeyError:
        raise ConfigError(
            f"unknown board provider {config.provider!r}; known providers: {sorted(PROVIDERS)}"
        ) from None
    return factory(config)


# --- parsing helpers ----------------------------------------------------------


def _show_fields(run: Callable[[Sequence[str]], str], item_id: int) -> dict[str, object]:
    """Fetch a work item's fields dict."""
    out: str = run(["boards", "work-item", "show", "--id", str(item_id), "-o", "json"])
    data: dict[str, object] = _json_object(out)
    fields: object = data.get("fields")
    return cast("dict[str, object]", fields) if isinstance(fields, dict) else {}


def _wiql_ids(payload: str) -> list[int]:
    """Extract work-item ids from a ``wit/wiql`` REST response."""
    work_items: object = _json_object(payload).get("workItems")
    if not isinstance(work_items, list):
        return []
    ids: list[int] = []
    for entry in cast("list[object]", work_items):
        if not isinstance(entry, dict):
            continue
        wid: object = cast("dict[str, object]", entry).get("id")
        if isinstance(wid, int):
            ids.append(wid)
    return ids


def _configured_default(run: Callable[[Sequence[str]], str], key: str) -> str:
    """Read one default (``project`` / ``organization``) from az configuration."""
    out: str = run(["devops", "configure", "--list"])
    for line in out.splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() == key:
            resolved: str = value.strip()
            if resolved:
                return resolved
    raise RuntimeError(
        f"fleet supervisor: no default Azure DevOps {key} configured; "
        f"set one with `az devops configure --defaults {key}=<value>`"
    )


def _work_items_from_items(items: Sequence[object]) -> tuple[WorkItem, ...]:
    """Build WorkItems from work-item dicts (each an ``id`` + ``fields`` map)."""
    refs: list[WorkItem] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        item: dict[str, object] = cast("dict[str, object]", entry)
        fields: object = item.get("fields")
        fields_map: dict[str, object] = (
            cast("dict[str, object]", fields) if isinstance(fields, dict) else {}
        )
        item_id: object = item.get("id", fields_map.get("System.Id"))
        title: object = fields_map.get("System.Title", "")
        tags_raw: object = fields_map.get("System.Tags", "")
        if isinstance(item_id, str) and item_id.isdigit():
            item_id = int(item_id)
        if not isinstance(item_id, int):
            continue
        refs.append(
            WorkItem(
                item_id=item_id,
                title=title if isinstance(title, str) else "",
                tags=_split_tags(tags_raw),
            )
        )
    return tuple(refs)


def _parse_item_links(payload: str) -> WorkItemLinks:
    """Parse parent / predecessor ids out of an expanded work item."""
    data: dict[str, object] = _json_object(payload)
    relations: object = data.get("relations")
    parent_id: int | None = None
    predecessors: list[int] = []
    if isinstance(relations, list):
        for entry in cast("list[object]", relations):
            if not isinstance(entry, dict):
                continue
            relation: dict[str, object] = cast("dict[str, object]", entry)
            rel_type: object = relation.get("rel")
            url: object = relation.get("url")
            target: int | None = _id_from_url(url) if isinstance(url, str) else None
            if target is None:
                continue
            if rel_type == _PREDECESSOR_REL:
                predecessors.append(target)
            elif rel_type == _PARENT_REL:
                parent_id = target
    return WorkItemLinks(parent_id=parent_id, predecessor_ids=tuple(predecessors))


def _id_from_url(url: str) -> int | None:
    """Extract the trailing work-item id from a relation URL."""
    tail: str = url.rstrip("/").rsplit("/", 1)[-1]
    return int(tail) if tail.isdigit() else None


def _split_tags(raw: object) -> tuple[str, ...]:
    """Split ADO's `;`-separated tag string into a tuple."""
    if not isinstance(raw, str):
        return ()
    return tuple(part.strip() for part in raw.split(";") if part.strip())


def _json_object(payload: str) -> dict[str, object]:
    """Parse a JSON object, returning {} for empty or non-object payloads.

    Tolerating an empty payload keeps a transient blank board read from
    crashing a whole tick (the failure mode that motivated routing reads
    through the REST API); genuinely malformed JSON still raises.
    """
    if not payload.strip():
        return {}
    raw: object = json.loads(payload)
    return cast("dict[str, object]", raw) if isinstance(raw, dict) else {}
