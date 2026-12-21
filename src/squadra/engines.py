"""Pure decision functions for the supervisor tick.

Data in, decision out — no I/O, no board calls. Branch naming, the
:class:`~squadra.domain.Lifecycle` transition rule and the subsuming
derived-state FSM live here; the orchestration and I/O that consume them stay in
``supervisor``.

:class:`LifecycleEngine` is the subsuming, derived-state FSM (ADR-0002 decision
3): one pure ``decide(facts) -> LifecycleDecision`` that projects an increment's
observed reality onto a :class:`~squadra.domain.State` plus the orchestrator
intents to execute. It subsumes the legacy finalize / reap / claim passes — and
the old ``is_parked`` / ``is_failed_park`` predicates they used — by folding the
deliberate-park / failed-park distinction directly into its fact-derivation
(:func:`_is_deliberate_park` / :func:`_is_failed_park`). The F4 cutover wired this
engine into the live tick (``squadra.supervisor.run_tick``).
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
import re

from squadra.config import DEFAULT_BRANCH_TEMPLATE, ClaimScope, parent_in_claim_scope
from squadra.domain import (
    AwaitAgent,
    EscalateEgressDenied,
    EscalateExhausted,
    FailureEdge,
    FinalizeCleanup,
    HandoffAgentDone,
    Increment,
    IncrementRequest,
    Lifecycle,
    LifecycleDecision,
    LifecycleFacts,
    NoAction,
    OriginRecord,
    ParkNeedsDecision,
    RelinquishClaim,
    RequestField,
    ResumeExit,
    RetryIncrement,
    SignalClaimable,
    State,
    StopContainer,
)

_UNSAFE_WORKSPACE_NAMES: frozenset[str] = frozenset({"", ".", ".."})


def workspace_record_refusal(
    item_id: int, branch: str, computed: Path, recorded: Path, workspace_dir: Path
) -> str | None:
    """Why the tick must leave one claimed Increment alone, or ``None``.

    ``branch`` is the branch its ``status.json`` records; ``computed`` is the
    workspace the exits would remove (``workspace_dir`` / the branch with ``/``
    turned into ``+``) and ``recorded`` is the ``workspace`` field, both
    symlink-resolved by the caller, as is ``workspace_dir``. Refused:

    - a branch that doesn't name exactly one directory directly under
      ``workspace_dir`` (``..``, ``.``, empty, a NUL, or anything resolving
      elsewhere): the exits remove ``computed``, so ``"branch": ".."`` would
      remove the directory holding ``FLEET_HOME`` (Juval, ledger N45);
    - a recorded workspace outside ``workspace_dir``: the location changed
      while the Increment was claimed, so the exits would look in the new place,
      find nothing and leave the old workspace on disk with nothing reporting
      it, and squadra must never remove whatever path a status file holds.

    The refusal is per Increment: that item gets no action this tick and the
    rest of the tick goes on, so one bad record can't stop finalize and reap
    for every other Increment (N45).
    """
    name: str = branch.replace("/", "+")
    if name in _UNSAFE_WORKSPACE_NAMES or "\x00" in name or computed.parent != workspace_dir:
        return (
            f"#{item_id}'s recorded branch {branch!r} does not name a workspace directly "
            f"under workspace_dir {workspace_dir}; nothing is removed for it. Clean the "
            "Increment up by hand"
        )
    if recorded == workspace_dir or not recorded.is_relative_to(workspace_dir):
        return (
            f"#{item_id}'s recorded workspace {recorded} lies outside workspace_dir "
            f"{workspace_dir}: the workspace location changed while it was claimed. "
            "Restore the workspace_dir it was made under until the Increment "
            "finishes, or clean the Increment up by hand"
        )
    return None


def fleet_stamp_refusal(
    stamp: str | None, fleet_name: str, *, has_increments: bool, tag_prefix_explicit: bool
) -> str | None:
    """Why the tick must refuse ``fleet_root``'s name stamp, or ``None`` when it may tick.

    A fleet's name is its identity (N34): its claims carry the tag prefix derived
    from it, so a fleet ticking with work in flight under another name reads its
    own claimed items as a human's and never finalizes or reaps them. Refused:

    - a stamp naming another fleet while increment dirs exist (a rename, or two
      units sharing one ``fleet_root``);
    - no stamp while increment dirs exist and ``tag_prefix`` is defaulted from
      the name: a ``fleet_root`` from before the name existed, whose claims carry
      the old default ``fleet:``, which is a rename the stamp cannot see.

    With no increment dirs there is nothing in flight to orphan, so any name may
    (re)stamp the root.
    """
    if not has_increments or stamp == fleet_name:
        return None
    if stamp is not None:
        return (
            f"fleet_root is stamped for fleet {stamp!r} and holds increment dirs, but "
            f"[fleet] name is {fleet_name!r}: a renamed fleet would orphan the old "
            "fleet's claims. Restore the name, or finish and move aside its increment dirs"
        )
    if tag_prefix_explicit:
        return None
    return (
        f"fleet_root holds increment dirs but no fleet name stamp, and [board].tag_prefix "
        f"now defaults to {fleet_name + ':'!r}: claims made under the old default "
        "'fleet:' would be orphaned. Set [board].tag_prefix to the prefix those "
        "claims carry, or finish and move aside the increment dirs"
    )


def verify_quarantined_tip(*, descends_from_base: bool, commits_since_base: int) -> bool:
    """Decide whether an Attempt's quarantined tip holds its commits: the ``commits`` verdict.

    The substance half of the completion triple (ADR-0002 §3). Both facts are
    read in ``FLEET_HOME`` about the Attempt's :class:`~squadra.workspace.
    QuarantinedTip`, against the base commit the claim recorded, never in the
    workspace: whether the tip descends from the base commit, and how many
    commits ``base_commit..tip`` holds. The tip counts only if it descends from
    the base commit and adds at least one commit to it, so a bundle of some
    other history, or of the base commit alone, holds no commits of this Attempt.
    """
    return descends_from_base and commits_since_base > 0


def increment_branch(
    item_id: int, title: str, attempt: int, template: str = DEFAULT_BRANCH_TEMPLATE
) -> str:
    """Derive the increment's branch name from ``template`` plus the retry suffix.

    The slug is the text after the first ``":"`` (else the whole title),
    lowercased, with runs of non-``[a-z0-9]`` collapsed to ``"-"``, capped at 32
    chars and stripped of leading/trailing ``"-"`` (``"increment"`` when empty). The
    template owns the ``{id}``/``{slug}`` layout; squadra owns the retry rule —
    a ``-a{attempt}`` suffix is appended only when ``attempt > 1``.
    """
    base: str = title.split(":", 1)[1] if ":" in title else title
    slug: str = re.sub(r"[^a-z0-9]+", "-", base.lower())[:32].strip("-")
    if not slug:
        slug = "increment"
    suffix: str = f"-a{attempt}" if attempt > 1 else ""
    return f"{template.format(id=item_id, slug=slug)}{suffix}"


class TransitionRefusedError(ValueError):
    """Raised for a :class:`~squadra.domain.Lifecycle` transition the model forbids."""


def check_transition(current: Lifecycle, target: Lifecycle) -> None:
    """Refuse a lifecycle transition that the four-bucket model does not allow.

    Only the edges touching ``WITHDRAWN`` are constrained (ADR-0004); every
    transition among QUEUED, ACTIVE and DONE stays permitted, as before:

    - QUEUED → WITHDRAWN is allowed: the increment was never started.
    - DONE → WITHDRAWN is refused: a delivered increment cannot be undelivered.
    - ACTIVE → WITHDRAWN is refused: squadra has no cancel path for a claimed,
      in-flight increment (claude-skills DB-D2). Let the attempt finish, or stop
      it by hand, then withdraw or re-plan.
    - WITHDRAWN is terminal: no transition leaves it. Withdrawing a withdrawn
      increment again is a no-op, so WITHDRAWN → WITHDRAWN is allowed.
    """
    if current is Lifecycle.WITHDRAWN and target is not Lifecycle.WITHDRAWN:
        raise TransitionRefusedError(
            f"cannot move a withdrawn increment to {target.value}: withdrawn is terminal"
        )
    if target is not Lifecycle.WITHDRAWN:
        return
    if current is Lifecycle.DONE:
        raise TransitionRefusedError("cannot withdraw a done increment: it was delivered")
    if current is Lifecycle.ACTIVE:
        raise TransitionRefusedError(
            "cannot withdraw an active increment: it is claimed and in flight; let the "
            "attempt finish (or stop it by hand), then re-plan"
        )


def requeue_refusal(current: Lifecycle) -> str | None:
    """Why an exit's requeue must not be written from ``current``, or ``None``.

    A requeue undoes the fleet's own claim, so it is narrower than
    :func:`check_transition`: it is written only from ACTIVE, or from QUEUED,
    where a human already requeued the item. A DONE item was delivered by hand
    (ADR-0004: delivery, not withdrawal), and WITHDRAWN is terminal. The ending
    itself stays as decided; only its state write is refused, by the model, on
    every board (Juval, ledger N57).
    """
    match current:
        case Lifecycle.ACTIVE | Lifecycle.QUEUED:
            return None
        case Lifecycle.DONE:
            return "the increment is done: it was delivered by hand"
        case Lifecycle.WITHDRAWN:
            try:
                check_transition(current, Lifecycle.QUEUED)
            except TransitionRefusedError as exc:
                return str(exc)
            return None  # pragma: no cover - check_transition refuses every exit from WITHDRAWN


# --- the increment verbs' rules (squadra.increments applies them) -------------


class QueueRefusedError(ValueError):
    """Raised when ``queue_increment`` refuses its arguments; nothing was written."""


class ClaimScopeRefusedError(ValueError):
    """Raised when a verb would write to an item outside the claim scope."""


class DuplicateOriginError(ValueError):
    """Raised when two board items carry one Origin (claude-skills DB-D4, A2)."""


class UnknownOriginError(ValueError):
    """Raised when a verb names an Origin that no Increment on the board carries; a partial item does not count."""


def index_by_origin(records: Sequence[OriginRecord]) -> dict[str, OriginRecord]:
    """Key ``records`` by Origin; raise on a duplicate, naming both items.

    A dict cannot hold two items with one Origin, so keying silently would
    drop one. Only squadra sees the unkeyed records, so the check lives here.
    """
    by_origin: dict[str, OriginRecord] = {}
    for record in records:
        seen: OriginRecord | None = by_origin.get(record.origin)
        if seen is not None:
            raise DuplicateOriginError(
                f"origin {record.origin!r} is carried by items {seen.item_id} and "
                f"{record.item_id}; an Origin is unique on the board"
            )
        by_origin[record.origin] = record
    return by_origin


def as_increment(
    record: OriginRecord, claim_scope: ClaimScope, parent_scope_ids: tuple[int, ...]
) -> Increment:
    """Project one complete origin record onto what ``increments_by_origin`` reports.

    An partial record has no bucket to report; the caller leaves it out.
    """
    if record.lifecycle is None:
        raise ValueError(f"item {record.item_id} is partial and has no lifecycle to report")
    return Increment(
        item_id=record.item_id,
        parent=record.parent,
        lifecycle=record.lifecycle,
        in_claim_scope=parent_in_claim_scope(record.parent, claim_scope, parent_scope_ids),
    )


def check_queue_matches(existing: OriginRecord, request: IncrementRequest) -> None:
    """Refuse a ``queue_increment`` retry whose arguments differ from the item on the board.

    claude-skills DB-D4 (A3): an Origin already on the board returns its item
    only when every argument matches; any difference names the fields and
    writes nothing, so squadra never quietly re-parents or re-links. A
    withdrawn Origin is refused too, never returned: an Origin is never reused,
    and returning a withdrawn item would let the caller link successors to work
    that will never be delivered (SQ2b, N6). The message names the way out.
    Predecessors compare as a set, since a board keeps no order of its links.
    """
    if existing.lifecycle is Lifecycle.WITHDRAWN:
        raise QueueRefusedError(
            f"origin {request.origin!r} was withdrawn (item {existing.item_id}); "
            "an Origin is never reused: queue the work again under a new Origin"
        )
    differs: list[str] = []
    if existing.parent != request.parent:
        differs.append(f"parent {existing.parent} != {request.parent}")
    if set(existing.predecessors) != set(request.predecessors):
        differs.append(
            f"predecessors {sorted(existing.predecessors)} != {sorted(request.predecessors)}"
        )
    if existing.title != request.title:
        differs.append(f"title {existing.title!r} != {request.title!r}")
    if existing.body != request.body:
        differs.append("body differs")
    if differs:
        raise QueueRefusedError(
            f"origin {request.origin!r} is already item {existing.item_id} with different "
            f"arguments: {'; '.join(differs)}"
        )


def check_queue_finishes(existing: OriginRecord, request: IncrementRequest) -> None:
    """Refuse to finish a partial item that disagrees with the ``queue_increment`` retry.

    A crash mid-create leaves an item with its Origin and some of its links
    (SQ2c, ledger N8). A retry finishes it only when what is already on the
    board is consistent with the request: title and body equal, the parent
    equal once it is set, and the predecessors present a subset of the
    requested set (the missing ones are what the create had not written yet).
    Title and body go on with the Origin's first call, so they are compared
    exactly. Anything else is real disagreement: raises
    :class:`QueueRefusedError` naming the item and what disagrees, and writes
    nothing. The rule is :func:`partial_item_disagreements`; the message is
    :func:`refusal_to_finish`, which ``squadra board partial-items`` reports
    without raising, so the read and ``queue`` share one predicate (SQ8, N31).
    """
    refusal: str | None = refusal_to_finish(existing, request)
    if refusal is not None:
        raise QueueRefusedError(refusal)


def partial_item_disagreements(
    existing: OriginRecord, request: IncrementRequest
) -> tuple[tuple[RequestField, str], ...]:
    """Each way the partial item ``existing`` disagrees with ``request``, as (field, clause).

    N14's four checks, in order: the parent once set, predecessors on the
    item that are not requested, the title, the body. Empty when a retry with
    ``request`` would finish the item.
    """
    disagreements: list[tuple[RequestField, str]] = []
    if existing.parent is not None and existing.parent != request.parent:
        disagreements.append(("parent", f"parent {existing.parent} != {request.parent}"))
    extra: set[int] = set(existing.predecessors) - set(request.predecessors)
    if extra:
        disagreements.append(
            ("predecessors", f"predecessors {sorted(extra)} on the item are not requested")
        )
    if existing.title != request.title:
        disagreements.append(("title", f"title {existing.title!r} != {request.title!r}"))
    if existing.body != request.body:
        disagreements.append(("body", "body differs"))
    return tuple(disagreements)


def refusal_to_finish(existing: OriginRecord, request: IncrementRequest) -> str | None:
    """Return the :class:`QueueRefusedError` message a retry with ``request`` raises, or ``None``.

    ``None`` exactly when :func:`partial_item_disagreements` finds none.
    """
    disagreements: tuple[tuple[RequestField, str], ...] = partial_item_disagreements(
        existing, request
    )
    if not disagreements:
        return None
    clauses: str = "; ".join(clause for _, clause in disagreements)
    return (
        f"origin {request.origin!r} is on partial item {existing.item_id}, which disagrees "
        f"with this request: {clauses}"
    )


def item_ids_carrying(
    origins: Sequence[str], records: Mapping[str, OriginRecord]
) -> tuple[int, ...]:
    """Map ``origins`` to the ids of the items carrying them, Increments or partial items.

    An Origin no item carries is dropped. The drop is sound only for N14's
    subset check: a predecessor not yet on the board gets a new id when it is
    queued, which no partial item can already carry, assuming a board never
    reuses an item id (Juval, ledger N31). So this is not a general
    Origin-to-id map, and a queue path must not use it.
    """
    return tuple(records[origin].item_id for origin in origins if origin in records)


# --- LifecycleEngine: the derived-state FSM (ADR-0002 decision 3) -------------


class LifecycleEngine:
    """A pure, zero-I/O, derived-state FSM over one increment's observed facts.

    ``decide(facts)`` projects :class:`~squadra.domain.LifecycleFacts` onto
    exactly one :class:`~squadra.domain.State` and the ordered, closed set of
    :data:`~squadra.domain.LifecycleAction` intents the orchestrator must run.
    The engine performs **no I/O** and holds **no state** between calls — the
    same facts always yield the same decision, which is what preserves the
    crash-only idempotence of the passes this engine subsumes (the state is a
    projection of board/container reality, never an independently persisted
    source of truth; ADR-0002 decision 3).

    ``decide`` is **total**: every combination of facts yields a decision and
    none raises. Guards are evaluated in a fixed priority order — a pending
    exit first (an exit an earlier tick decided outranks every other fact; its
    only action is to resume it, never a fresh classification), then a fleet-claimed
    withdrawn item first (withdrawn in flight: closure wins over the fleet's own
    parks, and the claim is relinquished),
    then already-decided board tags (escalated / decision parks are terminal),
    then the withdrawn bucket (terminal), then the done bucket (finalize vs.
    await PR, stopping a sandbox still running on a hand-closed item),
    then the in-flight classification (the completion triple, the failure edges,
    liveness), then the queued bucket (out of scope, then a withdrawn
    predecessor, then claimable vs. blocked).

    This engine folds the legacy ``is_parked`` / ``is_failed_park`` predicates
    (now retired, ADR-0002 decision 3) into its fact-derivation
    (:func:`_is_deliberate_park` / :func:`_is_failed_park`): a deliberate park (a parked tag, a
    ``phase=done`` status, or a ``phase=parked`` status whose ``parked_state`` is
    not ``failed``) is a quiescent in-flight state, while a failed park
    (``phase=parked`` + ``parked_state=failed``) is positive failure evidence
    that classifies as an agent crash.
    """

    def decide(self, facts: LifecycleFacts) -> LifecycleDecision:
        """Return the increment's derived state and the orchestrator intents to run.

        Total over the fact space (no input raises). A pending exit is checked
        above every other guard: without it, the tick after a failed teardown
        would re-classify an Attempt whose container is gone and land it in
        PROVISIONING (Juval, N50).
        """
        if facts.pending_exit:
            return LifecycleDecision(state=State.PENDING_EXIT, actions=(ResumeExit(),))
        return self._classify(facts)

    def _classify(self, facts: LifecycleFacts) -> LifecycleDecision:  # noqa: PLR0911 - guard ladder
        """Derive the state + actions of an Increment with no pending exit."""
        # 0. Closure wins over the fleet's own parks: a fleet-claimed item someone
        #    else withdrew (a human, or withdraw_increment racing a claim, N10) is
        #    relinquished. Above the tag guards, so a decision park the human
        #    closes is relinquished too: the close is the decision (ADR-0004
        #    decision 1).
        if facts.lifecycle is Lifecycle.WITHDRAWN and facts.is_fleet_claimed:
            return LifecycleDecision(state=State.WITHDRAWN_IN_FLIGHT, actions=(RelinquishClaim(),))

        # 1. Already-escalated / already-decided board tags are terminal. A
        #    tagged failed item is escalated and never auto-retried; a tagged
        #    needs-decision item is parked for a human. These dominate every
        #    other fact so a terminal item is never re-driven.
        if facts.failed_tagged:
            return _terminal(State.ESCALATED)
        if facts.needs_decision_tagged:
            return _terminal(State.PARKED_DECISION)

        # 2. The withdrawn bucket, unclaimed, is terminal: never claimed, never
        #    finalized, whatever else is true of it.
        if facts.lifecycle is Lifecycle.WITHDRAWN:
            return _terminal(State.WITHDRAWN)

        # 3. The done bucket: a fleet-claimed increment whose PR completed finalizes
        #    (deterministic cleanup); otherwise it parks awaiting the merge. A
        #    done item the fleet never claimed is a human's — invisible/terminal.
        if facts.lifecycle is Lifecycle.DONE:
            return self._classify_done(facts)

        # 4. The active bucket: an in-flight, fleet-claimed increment is classified
        #    by its container / manifest / liveness / failure-edge facts. A
        #    human's active item (unclaimed) is invisible to the fleet.
        if facts.lifecycle is Lifecycle.ACTIVE:
            if not facts.is_fleet_claimed:
                return _terminal(State.RUNNING)
            return self._classify_inflight(facts)

        # 5. The queued bucket, out of the declared claim scope: not the fleet's,
        #    whatever its predecessors. Gated on the queued bucket only (steps 2-4
        #    returned already), so an in-flight item reparented out of
        #    scope still finalizes or reaps instead of leaking.
        if not facts.in_claim_scope:
            return _terminal(State.OUT_OF_SCOPE)

        # 6. The queued bucket, behind a withdrawn predecessor: blocked for good,
        #    reported apart from an in-flight block because no tick can clear it.
        if facts.predecessor_withdrawn:
            return _terminal(State.PREDECESSOR_WITHDRAWN)

        # 7. The queued bucket: claimable when unblocked, else blocked.
        if facts.predecessors_done:
            return LifecycleDecision(state=State.CLAIMABLE, actions=(SignalClaimable(),))
        return _terminal(State.BLOCKED)

    def _classify_done(self, facts: LifecycleFacts) -> LifecycleDecision:
        """Classify an increment in the done bucket (finalize vs. await PR vs. terminal).

        A fleet-claimed done item whose PR has not completed awaits it. If its
        sandbox is still running (a human moved it to done by hand), the sandbox
        is stopped; the tag, workspace and status stay, since finalize needs them.
        """
        if not facts.is_fleet_claimed:
            return _terminal(State.DONE)
        if facts.completed_pr_url is not None:
            return LifecycleDecision(
                state=State.FINALIZING,
                actions=(FinalizeCleanup(pr_url=facts.completed_pr_url),),
            )
        if facts.container_running:
            return LifecycleDecision(state=State.AWAITING_PR, actions=(StopContainer(),))
        return _terminal(State.AWAITING_PR)

    def _classify_inflight(  # noqa: PLR0911 - the in-flight guard ladder
        self, facts: LifecycleFacts
    ) -> LifecycleDecision:
        """Classify a fleet-claimed, in-flight increment from container/manifest facts.

        Guard order (each returns early, keeping the function total):

        1. egress-denied — a security signal; escalate immediately.
        2. a deliberate park — quiescent (awaiting decision / QA / PR approval).
        3. build-failed — a retryable failure edge.
        4. container exited — the completion triple decides done / decision /
           crash; a missing-or-invalid manifest or no commits is a crash.
        5. container running — stale heartbeat is a timeout; otherwise running.
        6. container absent — a failed-park status is crash evidence; otherwise
           the runner is still provisioning.
        """
        # 1. Egress denial is a security signal: escalate immediately, naming the
        #    host, regardless of any other in-flight fact (never retried).
        if facts.egress_denied_host is not None:
            return LifecycleDecision(
                state=State.ESCALATED,
                actions=(EscalateEgressDenied(denied_host=facts.egress_denied_host),),
            )

        # 2. A deliberate park (folded from is_parked): a parked tag, a finalized
        #    status (phase done), or a parked status whose parked_state is not
        #    failed. Quiescent — never reaped, awaiting its human/PR signal.
        if _is_deliberate_park(facts):
            return _terminal(State.AWAITING_PR)

        # 3. A failed image build is a retryable failure edge.
        if facts.build_failed:
            return self._retry_or_escalate(facts, FailureEdge.BUILD_FAILED)

        # 4. The container exited: the (exit, manifest, commits) completion triple.
        if facts.container_present and not facts.container_running:
            return self._classify_exited(facts)

        # 5. The container is running: stale heartbeat → timeout; else running.
        if facts.container_present and facts.container_running:
            if facts.heartbeat_stale:
                return self._timeout(facts)
            return LifecycleDecision(state=State.RUNNING, actions=(AwaitAgent(),))

        # 6. No container yet. A failed-park status is positive crash evidence
        #    (folded from is_failed_park); otherwise the runner is provisioning.
        if _is_failed_park(facts):
            return self._retry_or_escalate(facts, FailureEdge.AGENT_CRASH)
        return _terminal(State.PROVISIONING)

    def _classify_exited(self, facts: LifecycleFacts) -> LifecycleDecision:
        """Apply the completion triple to an exited container (done/decision/crash).

        Clean completion requires exit 0 **and** a present-and-valid manifest
        **and** commits. ``needs-decision`` in the manifest routes to the
        decision park (no PR). Anything else — a non-zero exit, a missing or
        malformed manifest, or no commits — is an agent crash.
        """
        clean_exit: bool = facts.container_exit_code == 0
        if clean_exit and facts.manifest_present and facts.manifest_valid and facts.commits_present:
            if facts.manifest_needs_decision:
                return LifecycleDecision(state=State.AGENT_DECISION, actions=(ParkNeedsDecision(),))
            return LifecycleDecision(state=State.AGENT_DONE, actions=(HandoffAgentDone(),))
        return self._retry_or_escalate(facts, FailureEdge.AGENT_CRASH)

    def _timeout(self, facts: LifecycleFacts) -> LifecycleDecision:
        """Retry-or-escalate a hung-but-alive container on the timeout edge.

        The state is :attr:`~squadra.domain.State.AGENT_TIMEOUT`. No separate
        stop: the exit's own teardown is the only one (Juval, N50), so a
        teardown that fails leaves the exit pending, to be resumed.
        """
        followup: LifecycleDecision = self._retry_or_escalate(facts, FailureEdge.AGENT_TIMEOUT)
        return LifecycleDecision(state=State.AGENT_TIMEOUT, actions=followup.actions)

    def _retry_or_escalate(self, facts: LifecycleFacts, edge: FailureEdge) -> LifecycleDecision:
        """Resolve a retryable failure edge against the attempt budget.

        Attempt accounting is expressed *as transitions*, not side-channel
        bookkeeping: the just-failed ``attempt`` is retried while
        ``attempt < max_attempts`` (the next claim runs ``attempt + 1``);
        on exhaustion (``attempt >= max_attempts``) the increment escalates naming
        the Attempt that ended, n, never n + 1 (N47).
        """
        if facts.attempt >= facts.max_attempts:
            return LifecycleDecision(
                state=State.ESCALATED,
                actions=(
                    EscalateExhausted(
                        edge=edge, attempt=facts.attempt, attempt_budget=facts.max_attempts
                    ),
                ),
            )
        return LifecycleDecision(
            state=State.AGENT_FAILED,
            actions=(RetryIncrement(edge=edge, attempt=facts.attempt),),
        )


def _terminal(state: State) -> LifecycleDecision:
    """Build a decision for a state with nothing for the orchestrator to do."""
    return LifecycleDecision(state=state, actions=(NoAction(),))


def _is_deliberate_park(facts: LifecycleFacts) -> bool:
    """Whether the increment is deliberately parked (folds the legacy ``is_parked``).

    True when the item carries any parked tag, when its status phase is ``done``
    (a finalized increment is never requeued), or when its status phase is ``parked``
    with a ``parked_state`` other than ``failed`` (a deliberate stop awaiting a
    human/PR signal). A ``parked_state=failed`` status is *not* a deliberate park
    — it is positive failure evidence (see :func:`_is_failed_park`).
    """
    if facts.parked_tagged:
        return True
    if facts.phase == "done":
        return True
    return facts.phase == "parked" and facts.parked_state != "failed"


def _is_failed_park(facts: LifecycleFacts) -> bool:
    """Whether the status records a failed park (folds the legacy ``is_failed_park``).

    A ``phase=parked`` + ``parked_state=failed`` status is positive failure
    evidence (a crash, OOM, dead auth, or unhandled runner error) — reap-eligible,
    not a deliberate stop.
    """
    return facts.phase == "parked" and facts.parked_state == "failed"
