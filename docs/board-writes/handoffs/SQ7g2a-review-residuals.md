# Handoff: SQ7g2a · where review items 2 and 4 belong (board-writes)

Rich starts a fresh `claude` session in `~/Code/squadra` and gives it this
file. The session asks the board where two open findings from PR #91's review
belong, records Rich's ruling, and writes nothing to a work-item row before he
rules. It changes no code.

Gate: PR #91 merged (`482639a`) and the PR carrying this handoff merged. No
other board-writes unit in flight. Work in the `feat/board-writes` worktree
(`.claude/worktrees/board-writes`), recreated from `origin/main`.

## Context

PR #91 built SQ7g2a: once an Attempt's container has exited, the supervisor
imports the bundle its agent handed over into
`refs/squadra/quarantine/<item>/<attempt>` in `FLEET_HOME` (ledger N51). A
`/code-review high` of the PR found seven issues. Items 1 and 3 and the three
nits were fixed or scheduled after Juval's consultations, and Eric's
Quarantine ref wording landed (N52). Two findings are still open:

- **Item 2:** the bundle copy has no size bound.
- **Item 4:** the import's fetch into `FLEET_HOME` runs without `fsckObjects`.

They are recorded only in notes. N51's "Found, not fixed" names a home for
each: item 2 "for Juval with SQ10's disk measurements", item 4 "for Juval, with
SQ7g3's push contract". N52's "Open" repeats both "for Juval". Neither the
SQ10 nor the SQ7g3 row mentions them, so a session working from the rows alone
would never pick them up. That is the gap to close.

Read first:

- `CLAUDE.md`, whose hard invariant is no silent broadening in claim, reap or
  finalize. The import is security-sensitive host-side git on agent-written
  input.
- `docs/board-writes/LEDGER.md`: notes N51 (its "Found, not fixed") and N52
  in full; rows SQ7g2b, SQ7g3, SQ7g4, SQ10, SQ11 and SQ7h.
- `src/squadra/workspace.py`: `copy_bundle`, `_copy_out`, `_write_all` and
  `BundleWorkspaceAccess._fetch`.
- board-knowledge `sessions/2026-12-14-juval-pr91-quarantine-ref-loss.md` and
  `2026-12-14-juval-pr91-review-nits.md` (where nit 7 was put, on the same
  reasoning about `host_git_argv`).

The review's findings, verbatim (they are recorded nowhere else). Line numbers
are at PR #91's pre-fix head, `d875f22`:

```json
{
  "file": "src/squadra/workspace.py",
  "line": 249,
  "summary": "Unbounded bundle copy lets the agent exhaust host disk and stall the tick. `copy_bundle`/`_copy_out` read the agent's regular file to EOF with no size cap, writing to `fleet_root/<item>/commits.bundle` (and into the system temp dir on dry-run). A sparse file costs the agent almost nothing in its workspace but is materialized in full on the host. Fix: check `held.st_size` (and `st_blocks`) against a cap before copying and abort the read loop past the cap, returning BUNDLE_REFUSED.",
  "failure_scenario": "Agent runs `truncate -s 2T .squadra/commits.bundle` and exits. The next tick reads and writes ~2 TB of zeros into fleet_root, filling the host volume (which also holds status files and the tick lock) and blocking the tick for hours.",
  "severity": "important"
}
```

```json
{
  "file": "src/squadra/workspace.py",
  "line": 480,
  "summary": "The import fetches agent-crafted objects into `FLEET_HOME` (the human's working repo) without `fsckObjects`, so malformed objects can land there. The fetch passes no `-c fetch.fsckObjects=true` / `transfer.fsckObjects`, so malformed trees or a malicious `.gitmodules` that git's fsck would reject are stored permanently in a repo humans check out. Fix: add `-c transfer.fsckObjects=true` (or `fetch.fsckObjects`) to the fetch argv; already noted as open in N51.",
  "failure_scenario": "Agent builds a bundle containing a tree with a malicious `.gitmodules` or a `..` path entry. The host imports it without fsck; a human who later checks out or inspects the quarantine ref in `FLEET_HOME` is exposed to an object git would otherwise have refused.",
  "severity": "important"
}
```

Since the review: nit 5 made `_copy_out` write through short writes
(`_write_all`). The import now fetches into a scratch ref,
`refs/squadra/import/<item>/<attempt>`, and only then writes the quarantine
ref (N52). Item 4's fetch is in `BundleWorkspaceAccess._fetch`.

## The session

1. **Ask Juval** (`/ask-juval`), passing this question: "Where do PR #91's
   review items 2 (the unbounded bundle copy) and 4 (no `fsckObjects` on the
   import's fetch) belong: which work item, in what order, and is either one a
   precondition for gswa-backend's first live run?" Pass the two findings
   above verbatim, N51's two "Found, not fixed" bullets and N52's "Open"
   bullet verbatim, and the facts in "Since the review". Add no opinion of
   your own: the skill requires a blind consult. If his answer renames
   anything or adds a term, follow up with `/ask-eric` on the names only.
2. **Relay and stop.** Show the answer and ask Rich to rule. Write nothing to
   a ledger row before he rules.
3. **Record the ruling.**
   - On the row(s) Rich picks, add one line per item, citing N51, N52 and
     the session file.
   - Add ledger note N53 for the ruling (where each item went and why).
   - Add a session-log row.
   - Fill in Choice in the advisor session file(s).
   - If Rich rules that either item must be built before the next unit,
     it gets its own row and handoff rather than being built in this
     session.
4. Run the validation in `CLAUDE.md`, even though no code changes, so the
   PR's CI matches. Commit (`docs:`), push, and open a PR. Don't merge.

## Not in scope

- Building either fix. That's the unit Rich rules on.
- Changing anything else N51 or N52 left open.
