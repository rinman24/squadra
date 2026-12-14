# Handoff: before SQ7g2 · bring SQ7g2's handoff up to N49 (board-writes)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this file.
The session brings the SQ7g2 section of `handoffs/SQ7g-workspace-import.md`
(and row SQ7g2) up to date with what has been ruled since it was written,
settles the questions that update raises with the advisors and Rich, and
records the result. It builds nothing. A clean session then builds SQ7g2 from
the refreshed file.

Gate: the PR that added this file merged on squadra `main`, and no other
board-writes unit in flight. Fetch first, then fast-forward the
`feat/board-writes` worktree (`.claude/worktrees/board-writes`) and the main
checkout to `origin/main`. GitHub deletes the branch on merge, so if it's gone,
recreate it from `origin/main` under the same name. If either can't
fast-forward, stop and tell Rich. The dependabot PRs (#13, #14) are not
board-writes units and don't block the gate.

## Why

The SQ7g2 section (`handoffs/SQ7g-workspace-import.md`, from line 317) and row
SQ7g2 were last edited on 2026-12-05, when N45 was recorded (`6847cc3`). Since
then:

- N45's second review (PR #82): the workspace is `git init` plus a fetch of the
  one base commit from `FLEET_HOME`, not a clone.
- N46 (PR #81): Eric's _Vertical_ note. Not relevant here.
- **N47** (PR #84): parallel hosts (i′), the claim contract, the attempt
  budget, the closed set of endings, the Attempt and Relinquish glossary
  amendments (SQ12), and the review-response question it leaves to SQ7g2.
- N48 (PRs #86, #87): the ledger sync; SQ13's scope.
- **N49** (PR #88): the fleet-host layout, fleet root as host-local per
  holder, ADO frozen until SQ14, and the list of rows that must land before
  gswa-backend's first live run.

SQ7g2 is the longest item before that first live run (~2.25 d plus an
unpriced resumable exit), and SQ7g3, SQ7g5 and SQ10 wait on it. A build session
that starts from stale text either rebuilds what N47 changed or writes wording
SQ12 then has to undo.

## What to read

squadra (at `origin/main`):

1. `CLAUDE.md`; `docs/board-writes/LEDGER.md` rows SQ7g–SQ7g5, SQ7h, SQ7i,
   SQ10, SQ12–SQ14 and SQ17–SQ19; notes N41–N45 (N45 in full, with its
   second review), N47 in full and N49 in full; the session-log rows from
   SQ7g1 on.
2. `docs/board-writes/handoffs/SQ7g-workspace-import.md` in full (it's the
   file being refreshed), and ADR-0002's SQ7g addendum
   (`docs/adr/adr-0002-sandbox-containment-fleet-host.md`, §2).
3. `GLOSSARY.md` and `GLOSSARY-SETTLED.md` (Attempt, Relinquish, Workspace,
   Fleet).
4. The code the SQ7g2 section lists: `workspace.py`, `manifest.py`,
   `engines.py`, `supervisor.py` (`_build_facts`, `_read_commits_present`,
   `_retry`, `_escalate`, `_escalate_egress`, the timeout path,
   `_relinquish`, `_finalize`, `TickSeams`, `dry_run_seams`), `dry_run.py`,
   `cleanup.py`, `status.py`, `board.py` (the Reaped, Relinquished and
   Escalated texts), `domain.py` (`Escalated`, the comment records).
5. board-knowledge `sessions/`: `2026-12-07-juval-parallel-hosts-claim-contract.md`
   (section 3, "PR-stage Attempts"), `2026-12-07-juval-escalated-charged-attempt-budget.md`,
   `2026-12-07-eric-claim-lease-rehost-terms.md`,
   `2026-10-29-eric-sq7g0-quarantine-ref-entries.md` and
   `2026-10-29-juval-sq7g0-archive-or-remove.md`.

## Drift found while writing this file (verify each, don't trust it)

1. **"A host-side clone".** The handoff's Context still says each Workspace is
   "a host-side clone of `FLEET_HOME` at the base commit". Since N45's second
   review (B) it is `git init` plus a fetch of the one base commit (no tags,
   no `FETCH_HEAD`, no remote), and the ADR addendum says so. Text fix.
2. **Reading list.** The handoff's "Read only these" stops at N41–N43. The
   SQ7g2 build needs N44, N45, N47 and N49 too. Text fix.
3. **Glossary wording against N47 and SQ12.** SQ7g2 enters "Eric's
   Quarantine ref, Attempt and Relinquish entries verbatim"
   (`2026-10-29-eric-sq7g0-quarantine-ref-entries`). N47 then amended both:
   Attempt (charged means ran and failed; declined and rolled-back claims are
   not Attempts; the five endings) and Relinquish ("removes the Attempt's
   workspace"; "(carries a claim whose holder is this fleet on this host)";
   "ends the claim last (`end_claim`, Relinquished)"). Row SQ12 carries those
   amendments, as glossary-and-ADR work "before any code". Decision needed:
   - **SQ12 first** (docs only, unblocked, ~one session). SQ7g2 then enters
     only Quarantine ref and the board wording; or
   - **SQ7g2 writes N47's versions**, and SQ12 reconciles what's left.
   Whether SQ12's "before any code" covers SQ7g2 or only N47's own code
   (SQ14) is itself the question to put to Rich.
4. **Endings against the exit triggers.** SQ7g2's one exit sequence has five
   callers: retry, escalate, egress-escalate, timeout and relinquish. N47
   rules a closed set of endings (Finalized, Reaped, Escalated, Relinquished,
   Rehosted). Every ending names the Attempt that ended, n, never n + 1 (N47:
   today `EscalateExhausted` writes n + 1), and Escalated carries a cause
   (exhausted or egress-denied). SQ7g2 rewrites the Reaped, Relinquished and
   Escalated comments. Settle:
   - which ending each trigger writes (is a retry a Reaped? a timeout?);
   - whether SQ7g2's new texts already name n and carry Escalated's cause, or
     leave that to SQ14;
   - that Rehosted (built in SQ14) calls the same exit sequence, so SQ7g2
     shouldn't close that door.
5. **Attempt numbers in the tests.** The SQ7g2 tests key on Attempt numbers:
   "a stale ref from Attempt n never passes Attempt n+1", and the same-key
   test, where "a clean restart reuses Attempt 1". N47 derives the attempt
   number from the board (SQ14), reuses a rolled-back claim's number, and
   advances it on a rehost without a charge. Check that
   `refs/squadra/quarantine/<item>/<attempt>` and both tests still hold under
   N47's numbering, and say what SQ7g2 builds against today's
   `status.attempt` until SQ14.
6. **The review-response path (N47 leaves it to SQ7g2; the section doesn't
   mention it).** N47: "PR-stage Attempts stay undecided until SQ7g2 designs
   the review-response path. Juval's two cases are in his section 3." The
   cases: answering a review resumes the agent in the original workspace (the
   PR-stage Attempt is held by fleet and host until it merges), or a review
   answer is a fresh Attempt (once its PR opens, the Attempt is held by the
   fleet with no host; Juval leans this way). The choice decides whether the
   workspace outlives the PR's opening, and so what finalize and the exit
   sequence remove. It is either designed in SQ7g2 or ruled out of SQ7g2's
   scope, with a row of its own. Settle which before building.
7. **Fleet root (N49).** SQ7g2 writes the bundle copy, the persisted manifest
   result and the pending-exit marker under `fleet_root/<item>/`. N49 rules
   fleet root host-local and per holder, never copied by a rehost, at
   `/opt/squadra/fleets/<name>.fleet-root` on the fleet-host (SQ18), and
   inside the fleet home by default elsewhere until SQ7i. Check nothing in
   the section assumes fleet root sits inside `FLEET_HOME`, and that a rehost
   leaving these files behind is harmless (the destination claims afresh).
8. **ADO frozen (N49).** SQ7g2 edits the ADO texts in `board.py` ("both
   dialects"). While `ado` is registered that is required upkeep, not new
   ADO work; say so, so the build session doesn't skip it.
9. **The release gate.** The section says SQ7g2 "merges before squadra's
   first live run on the fleet-host" (N45). N49's full list for that run:
   SQ7g2, SQ13, SQ7h, SQ17, SQ18 and Rich's CODEOWNERS on gswa-backend.
   Restate it, and note gswa-backend moves to GitHub `genshift` first.
10. **The estimate.** Row SQ7g2: "~2.25 d ... plus the resumable exit,
    unpriced: recompute at its handoff (Juval wouldn't guess)". Price it now.
    If SQ7g2 no longer fits one session under the ledger's budget (~100K
    tokens, one unit per session), split it as SQ5 and SQ7g were, with a cut
    line.
11. **Names still owed.** The section's first step is `/ask-eric` for the
    bundle's filename, `increment.json`'s base field and the no-bundle
    wording (Reaped, Relinquished and Escalated variants, the `last_error`
    text). Since this session consults Eric anyway, settle them here so the
    build session starts with them.

Then look for drift this list missed: every ledger reference, code path,
function name and line number in the SQ7g2 section (and the handoff's facts
section, lines 121–180, as SQ7g2 uses them), checked against `origin/main`.

## The session

1. **Check the gate** and the drift above. Say which items were wrong and
   what else you found.
2. **`/ask-juval`** (the skill's steps by hand: a `board-juval` subagent, the
   question and the facts quoted verbatim, no recommendation). Question:
   "SQ7g2's handoff predates N47 and N49. Given these facts, what does SQ7g2
   build: the review-response path (design it in SQ7g2, or rule it out of
   scope with a row of its own), the mapping of its five exit triggers onto
   N47's endings and what SQ7g2 writes versus SQ14, the quarantine-ref keying
   and its tests under N47's attempt numbering, whether SQ12 goes first, and
   the price of the resumable exit, with a split if it doesn't fit one
   session?" Pass drift items 3–7, 9 and 10 with their quotes, plus whatever
   else the check found.
3. **Settle Juval's blocking questions with Rich** before Eric, one at a time.
4. **`/ask-eric`**, same steps with a `board-eric` subagent. Question: the
   names owed (item 11), the ending texts in light of N47 (item 4: n not
   n + 1, Escalated's cause, the no-bundle variants), and whether SQ7g2's
   glossary entries are N47's versions or wait for SQ12 (item 3). Pass Juval's
   answer as material.
5. **Put the decisions to Rich one at a time**, smallest first. Fill in the
   Choice of each session file with his words.
6. **Record.**
   - Edit `handoffs/SQ7g-workspace-import.md` in place: fix the Context and
     reading list (items 1, 2), and rewrite the SQ7g2 section to the
     rulings. Put a short "Refreshed <date> (N50)" paragraph at the top of
     the section saying what changed and why, so the build session can see
     it.
   - Update row SQ7g2 (scope, estimate, dependencies, release gate), and any
     row the rulings touch (SQ7g3, SQ7g5, SQ10, SQ12, SQ14, or a new row for
     the review-response path or a split).
   - Add ledger note **N50** (N49 is SQ11's) with the rulings, and a
     session-log row "SQ7g2 refresh" after the last row, naming the handoff
     the build session uses.
   - Commit on `feat/board-writes` with type-prefixed subjects and no Claude
     trailers, push, and open a PR. Don't merge.

Out of scope: building any of SQ7g2, SQ12 or SQ14; editing the glossary
(SQ12 or SQ7g2 does that); starting the VM.
