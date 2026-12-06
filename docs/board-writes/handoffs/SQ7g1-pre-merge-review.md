# Handoff: SQ7g1 · a second `/code-review` of PR #80 before merge (board-writes)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this
file. The session reviews PR #80 and reports to Rich. It does not merge, and it
fixes nothing without Rich's go-ahead.

Gate: PR #80 open, head `6847cc3` or a later commit, merge state `CLEAN` and
CI passing (`gh pr view 80 --json mergeable,mergeStateStatus,headRefOid`;
`gh pr checks 80`). No other board-writes unit in flight. If the head has moved,
read the new commits first and say what changed.

## Context

PR #80 builds SQ7g1, so each Attempt's workspace is a standalone repository in
`<FLEET_HOME>.workspaces` (ledger N44). A first `/code-review` found nine
problems: six important, one pre-existing, and two `CLAUDE.md` breaches. Rich
adopted Juval's approach to them (2026-12-05), and they're fixed in commit
`9a5c7b6` and recorded as N45. Juval's sessions are in board-knowledge
`sessions/`:

- `2026-12-04-juval-pr80-review-fixes.md`
- `2026-12-05-juval-agent-writable-host-state.md`
- `2026-12-05-juval-compose-teardown-approach.md`

The commits were then rewritten to drop Claude trailers and force-pushed.

Read before reviewing: the ledger's N44 and N45, rows SQ7g1, SQ7g2, SQ7h and
SQ10, and `CLAUDE.md`.

## The review

1. Run `/code-review 80`. Use the level Rich asks for. If he names none,
   use the default and say which level ran.
2. Check the first review's findings against N45. Each is either fixed in
   `9a5c7b6` or deliberately moved:
   - Fixed: findings 1, 5 and 6 (per-item refusals, `RefusedIncrement`,
     `workspace_record_refusal`), 7 (`_undo_claim_setup`,
     `remove_base_commit`), and the two `CLAUDE.md` breaches (no trailers, no
     attribution in the PR body).
   - Partly fixed: 3 and 4 are logged only (`_teardown`,
     `_remove_workspace`). The resumable exit is SQ7g2's, by ruling.
   - Fixed differently from what the first review proposed: for 2, the README
     note is corrected and nothing is forwarded to the container (Juval: per-Attempt
     facts reach the runner through one channel, at SQ10).
   - Added by Juval: the branch-traversal guard (`"branch": ".."`).
3. Don't re-raise a ruled decision as a defect. Note it only if the code
   contradicts it. Ruled decisions include:
   - 3 and 4 moving to SQ7g2;
   - `teardown(project: str)` as the one verb, a required `teardown=` on
     `DeterministicCleanup`, and only `launch` reading the compose file;
   - post-launch compose calls run from `/` with `COMPOSE_FILE` dropped;
   - the host claim record, the one channel for per-Attempt facts and the
     uid question going to SQ10;
   - and an open fact: whether `compose -p` without `-f` removes the whole
     project is unverified (SQ10's entry condition, fleet-host only).
4. Look hardest at what the fixes added:
   - `_gather`'s refused path and the held in-flight count;
   - `workspace_record_refusal` against symlinks and relative `workspace_dir`
     resolution;
   - the rollback's order against the board writes;
   - `create`'s `OSError` paths;
   - `_run_docker`'s environment and working directory;
   - whether any caller still passes a `SandboxSpec` to `teardown`;
   - `dry_run_seams` covering `remove_base_commit`.
5. Run the validation in `CLAUDE.md`, and run the hermetic shell test under
   `uv run` with `FLEET_PYTHON` set to the uv interpreter.

## After the review

- Report the findings to Rich, most severe first, each with a failure
  scenario. Say plainly if there are none.
- Fix nothing without Rich's go-ahead. If a finding contests a ruling in N45,
  offer `/ask-juval` before any fix.
- If fixes are made, commit them on `feat/board-writes` with type-prefixed
  subjects and no Claude trailers, record them in N45 (or N46 if they're a
  new decision) and add a session-log row. Then confirm PR #80 is still
  `CLEAN`, with CI passing.
- Don't merge. Rich merges by merge commit (`CLAUDE.md`).

## Wrap-up

Add a session-log row ("PR #80 re-review") with the outcome, and write
"SQ7g2 next; gate: PR #80 merged" in its handoff column.
