# board-writes: ledger

Branch: `feat/board-writes`
Goal: squadra owns every board write design-to-board needs (claude-skills
DB-D1): `Lifecycle.WITHDRAWN`, then the verbs frozen in DB-D4,
`queue_increment(origin, parent, predecessors, title, body) -> item_id`,
`withdraw_increment(item_id)` (by Origin since SQ2c, N7), `increments_by_origin() -> {origin: Increment}`,
behind CLI subcommands, with a registered fake provider, then the GitHub
adapter. Contract: [`verb-contract.md`](verb-contract.md).

Decisions come from claude-skills `docs/design-to-board/LEDGER.md` (DB-D1
and later DB-D<n>); cite them by ID, don't copy them. That ledger is
read-only from here. This file is the source of truth for squadra's part.

## Session budget

Under ~100K tokens per session, hard ceiling 120K, one unit per session.

## Session protocol

Start: mark the item `in progress` in Work items, in your own worktree, before
other work. The ledger dashboard reads that to keep a second session off it.
End: set the item's status and add a row to the session log.

Work items table:
- "Depends on" holds only work item IDs, separated by commas. Write
  `<repo>:<ID>` for another repo. Put every reason, trigger or deadline in "Gate".
- Order between items lives only in "Depends on". Write "X before Y" as X in
  Y's "Depends on", never only as a Gate, a status or a note on X. If only part
  of an item has to wait, split the item.
- "Handoff" holds the name of the item's file in `handoffs/`. Add `#<ID>` when
  one file covers several items.
- A session that hands off before an item is finished sets the item's "Handoff" to
  the new file and leaves its Status as it is. It is still the same item: no new row.

Statuses start with `todo`, `in progress`, `in review`, `done`, `blocked`,
`split into <IDs>` or `dropped`.

## Work items

| ID | Item | DB-D1 activity | Depends on | Gate | Handoff | Status |
|---|---|---|---|---|---|---|
| SQ1 | `Lifecycle.WITHDRAWN`, transitions, second blocked reason, unmapped states fail `validate_config`, glossary rows Origin and Withdrawn | A (part) | DB-D1 |  |  | done (PR #43, merged) |
| SQ2 | Verb contract (`IncrementBoard` + two `BoardAccess` primitives, ADR-0005) + CLI surface; Origin stored opaquely; ACTIVE → WITHDRAWN rule (DB-D2) | A (rest) | SQ1; DB-D2–DB-D5 |  |  | done (PR #44, merged) |
| SQ2b | Consult Juval on N6–N8, settle them on Rich's delegation, build what the settlement changes (`handoffs/SQ2b-settle-n6-n8.md`) | A (rest) | SQ2 |  |  | done (PR #46, merged); N7, N8 ruled by Rich, built in SQ2c |
| SQ2c | Build Rich's N7 and N8 rulings: `withdraw_increment(origin)`; crash-safe `create_increment` (completeness on `OriginRecord`, the consistency rule, `incomplete_item`, `increments_by_origin` omits incomplete items); Eric names the two new terms (`handoffs/SQ2c-build-n7-n8.md`) | A (rest) | SQ2b |  |  | done (PR #48); recorded in claude-skills as DB-D10, amending DB-D1/DB-D4 (claude-skills PR #14) |
| SQ3 | Fake provider implementing the two primitives (`create_increment`, `items_with_origin`) and the read half, registered in `PROVIDERS`; run the `BoardAccess` and increment contract suites against it | B | SQ2, SQ2b, SQ2c |  |  | done (PR #49); N16, N17 |
| SQ4 | `squadra board {queue,withdraw,origins}` as Clients over `IncrementBoard`, per `verb-contract.md` (the rules already live in `IncrementBoard`) | C | SQ2, SQ3 |  |  | done (PR #50); N18, N19 |
| SQ5 | GitHub adapter, reads and writes; `[[boards]]` and `in_claim_scope` (WSQ1). Split by the SQ5 session into SQ5a–SQ5c below | D | SQ2; after design-to-board F per DB-D1 order (claude-skills DB4, PR #16, merged) |  |  | split (PR #51, merged); see SQ5a–SQ5c |
| SQ5a | `provider = "github"` registered: transport (the unit's choice, a ledger note), `[board.github]` config, the native-state model (N20), the read half (`items_in_state`, `item_state`, `item_links`, `completed_pr_url`), `validate_config` against a real board, and the tick's writes (`set_state` into Status buckets, labels as tags, Markdown comments). The `board` contract suite runs against it offline over a stubbed transport; `create_increment` / `items_with_origin` raise `NotImplementedError` as ADO's do. Cut line if long: the tick's writes to SQ5b | D | SQ5 split; N20 ruled by Rich (after Juval, Eric) |  |  | done (PR #52); ADR-0006, N21–N23. Cut taken in part: the adapter's writes are in, the tick's half of N20 ruling 6 (report a refused requeue per item, go on) moved to SQ5b |
| SQ5b | `create_increment` (with `partial_item`) and `items_with_origin` on GitHub, proving obligations 1–4 (N15; N14's title and body on the first call), `set_state` into WITHDRAWN (closed, not planned, DB-D2); the `increment` and crash-safe contract suites against the stubbed transport with a fault after each write j < k. From SQ5a's cut: the tick reports a refused requeue of a closed issue per item and goes on (N20 ruling 6), with the contract case "an ACTIVE item closed between ticks with each reason is neither reopened nor ends the next tick, and is reported"; the first live run of the adapter's writes on the sandbox (N23). Unblocks claude-skills DB5 (G) | D | SQ5a |  |  | done (PR #53); N24. Cut taken: the tick's refused-requeue report and the live sandbox run moved to SQ5c |
| SQ5c | From SQ5b's cut, first: the tick reports a refused requeue of a closed issue per item and goes on (N20 ruling 6; settle N24's open question before building), and the first live run of the adapter's writes on the sandbox (N23, N24's unverified facts). Then WSQ1's deferred parts: `[[boards]]` with `claim_scope` per entry (the check fires wherever a board is added), adapter-owned `in_claim_scope(item_id)` (the supervisor stops reading parent links for scope), rename `seams.ado`; N10's compare-and-set if GitHub offers one, else record that it doesn't. Not needed by DB5 | D | SQ5b |  |  | done (PR #54); N25, N26. Cut taken: the release rule (N25), `[[boards]]`, `in_claim_scope`, the rename and N10 to SQ5d |
| SQ5d | From SQ5c's cut: relinquishing a fleet-claimed WITHDRAWN item and the hand-DONE sandbox stop (N25, once Rich rules on Juval's answer and Eric names the state and action); then WSQ1's deferred parts: `[[boards]]` with `claim_scope` per entry, adapter-owned `in_claim_scope(item_id)`, rename `seams.ado`; N10 closes by the relinquish rule if ruled, else GitHub's compare-and-set is checked | D | SQ5c; Rich's N25 choice |  |  | done (PR #55); N27. N10 closed. Cut taken: `[[boards]]`, `in_claim_scope` and the rename to SQ5f (after SQ5e) |
| SQ5e | claude-skills DB-D12 (Rich's Choice in board-knowledge `sessions/2026-10-27-juval-first-run-parent-scope.md`): the read verb `squadra board scope --parent ID` → `{"parent": N, "in_claim_scope": bool}`; exit 0 either way, 2 for config, 1 for provider; `validate_config()` first; never writes. Behind the one predicate `queue_increment`'s `ClaimScopeRefusedError` and `Increment.in_claim_scope` use (today `engines.parent_in_claim_scope`). Agreement test: scope ∈ {whole-board, parents [1]} × parent ∈ {1, 2}: `scope` says in scope exactly when `queue` is not refused for scope, and leaves the board unchanged. Added to `verb-contract.md`. Not wanted: exposing `claim_scope` itself, scope in `origins`, a `queue --check` flag. Requested by Rich mid-SQ5d; ordered before `[[boards]]` because design-to-board's first-run check waits on it | D | SQ5d |  |  | done (PR #57); N30 |
| SQ5f | From SQ5d's cut, WSQ1's deferred parts: `[[boards]]` with `claim_scope` per entry (the check fires wherever a board is added), adapter-owned `in_claim_scope(item_id)` (the supervisor stops reading parent links for scope), rename `seams.ado`. Keep SQ5e's `scope` verb, `queue_increment`'s scope refusal and `Increment.in_claim_scope` on one predicate through the rework | D | SQ5e |  |  | done (PR #64); N34. Cut taken: `[[boards]]` to SQ5g, its shape put to Rich (N34) |
| SQ5f2 | Before Rich rules N34: `/ask-juval` blind on the `[[boards]]` shape (N34's two facts, both options, the ruled constraints, without SQ5f's recommendation), then `/ask-eric` on the names if they move (Increment identity and Origin uniqueness across boards; "Fleet"). Recorded in N34 for Rich's ruling; no code | D | SQ5f |  |  | done (PR #65); N34. Juval: (A′), against N34's ledger-only (A) |
| SQ5g | From SQ5f's cut: `[[boards]]`, ruled (A′) by Rich (N34): one fleet per repository, no `[[boards]]`. Build a required `[fleet] name` (no default, no env or flag layer, scaffolded empty) with every host-global name derived from it (`squadra-<name>.service`/`.timer` with `install-units` refusing to overwrite a unit for another `FLEET_HOME`, compose project `squadra-<name>-increment-<id>`, `tag_prefix` defaulting to `<name>:`, `fleetctl.sh`'s tmux names); the name stamped into `fleet_root`, the tick refusing a differing stamp, or no stamp with increment dirs and no explicit `tag_prefix`, while increment dirs exist; GitHub `validate_config()` fails closed unless the board's repository is `origin`; README Scoping; Eric's Fleet glossary entry, settled row and header | D | SQ5f2; Rich's N34 ruling (2026-10-28) |  |  | done (PR #67); N35. No cut: all five items and both of Eric's additions built |
| SQ5g2 | From Rich's N34 ruling: `install-units` refuses a second fleet on the host whose board repository matches an existing fleet's (Juval's first branch: issue numbers are per repository, so two fleets on one repository would be two fleets on one issue). No `{fleet}` in the branch template | D | SQ5g |  |  | done (PR #68); N36. No cut: all three items built (the repository refusal, the installed-name check, the fleet-host acceptance and upgrade steps) |
| SQ6 | claude-skills DB7 finding (i): `squadra init --check` validated with `--provider`'s default `ado`, not the toml's provider. `--provider` now defaults to `None`; the scaffold falls back to `ado`, and the check passes `None` so `load_config`'s precedence (toml < env < flag) holds. Tests: toml wins with no flag or env, `FLEET_PROVIDER` beats the toml, the flag beats both | — (DB7) | — |  |  | done (PR #56); N29 |
| SQ7 | claude-skills DB7 finding (iii), Juval's option D (board-knowledge `sessions/2026-10-27-juval-squadra-init-preflight-findings.md`): host-side git credentials are ADO-shaped (`repo._CREDENTIAL_HELPER` supplies `$AZURE_DEVOPS_EXT_PAT`), and the claim's own fetch (`worktree.py:107`) bypasses that helper, so the preflight and the claim auth differently. Put credential acquisition for host-side git ops behind one boundary, resolved from the target remote's host rather than the board provider (an ADO board over a GitHub repo is valid). The probe and every host-side clone, fetch and push go through it, so the "exact auth path" claim is true. Keep it fail-closed. The rejection message names the credential actually used. Rename the `_ado_*` probe symbols and sweep ADO assumptions outside `board.py` (e.g. the `scaffold.py` comment on the provider PAT). Not wanted: relabelling the log line, skipping the probe when the provider isn't ADO (silent broadening on the claim path), folding into SQ5f. Latent on Rich's Mac (SSH origin, N29); must land before the first live GitHub tick over an HTTPS origin | — (DB7) | SQ5f, for order only: no design dependency, but both edit `TickSeams` on this branch |  |  | done (PR #69); N37. No cut: the boundary, the worktree fetch through it, fail-closed, the renames and the sweep all built |
| SQ7b | Before Rich rules N37's three open points: `/ask-juval` on (1) the GitHub HTTPS credential source SQ7 built (`gh auth git-credential`, one token for board and git), (2) where a GitHub fleet's token comes from on the fleet-host (Key Vault bootstraps only the ADO PAT; cloud-init installs no `gh`), (3) the two narrowings (SSH to other hosts, plain `http`). Consult and record only, no code | — (N37) | SQ7, for order only: Juval reads the merged code |  |  | done (PR #70); N37 (SQ7b), N38. Ruled by Rich 2026-10-28 |
| SQ7c | Juval's (b2) (Juval called it "SQ8"; renamed, SQ8 is taken): the fleet-host's Key Vault secret set is derived per fleet, not hardwired as the ADO pair. Fetch the ADO PAT for an ADO HTTPS remote or an `ado` board, a GitHub token into `GH_TOKEN` for a github.com HTTPS remote or a `github` board, nothing for SSH, always the Anthropic key; fail closed on any missing, fetch nothing else. Two phases in `fleet-tick`: remote's credential before the clone (from `FLEET_APP_REPO_URL`), board's after it. Pin app-backend's `az` calls as identical. Install gh in cloud-init and `fleet-host-activate.sh`; `GH_TOKEN`/`GITHUB_TOKEN` in the agent-env negative test and goss; ADR-0002 addendum; README. Secret name and knob named by `/ask-eric` when the handoff is written. ~1.5–2 d | — (N37, N49) |  | Trigger: gswa-backend moves to GitHub, or a GitHub board or remote on the fleet-host. First tick no sooner than about one working week after it. If SQ7d's trigger shares the window, one fleet-host smoke verifies both |  | todo; (b2) ruled 2026-10-28; float to the trigger. No handoff until the trigger. **N49:** rescope at the trigger: the GitHub half folds into SQ13 (c1), with Key Vault as the fleet-host's credential source (SQ13 (a) forbids a token in squadra's environment, so no `GH_TOKEN`); the per-fleet secret set stays, the values host-wide. gswa-backend's move to GitHub `genshift` (N49) is the trigger |
| SQ7d | Juval's S3, scoped by a test first: in a contained run, can the agent rewrite `FLEET_HOME`'s `remote.origin.url` / `core.sshCommand`? Then split "is this a supported remote" out of `remote_auth.credential_for` into one check shared by the probe and `install-units` (closing the N36 disagreement), with an origin-must-match-`FLEET_APP_REPO_URL` check if origin proved writable. ~1–2 h test + ~1–2 d build | — (N37) | Before the push is wired (no float against it; Rich, 2026-10-28). Triggered by SQ7e's merge |  |  | done, test only (PR #74); N41. Stop branch: the push as specified reads the agent's git dir, so S3 moved to SQ7f and the push contract went to Juval. Ruled 2026-10-28: SQ7g, then SQ7f; SQ7h with float |
| SQ7e | The small items from Rich's N37 rulings, one PR: the README upgrade line on SQ7's narrowings (wording in the SQ7b session file, Juval's point 3); a fleet-host docs line that a GitHub board or github.com HTTPS remote there needs SQ7c first (Juval, when-to-build session); Juval's gh `erase` check: probe with a bad `GH_TOKEN`, then confirm `gh auth status` still holds the stored session (dev hosts only; a fix, if needed, is for dev hosts, not SQ7c). Also the stale push-contract line in README § Host-side git hardening (`host_git_argv(*credential_helper, …)`; `git_host.py` already reads `remote_git_argv(credential, …)`). ~1.5 h | — (N37) | — |  |  | done (PR #72); N40. gh `erase` a no-op at v2.101.0; no dev-host row needed. Once SQ7e merges, Rich asks for SQ7d's handoff |
| SQ7f | SQ7d's S3, shrunk (Rich, N41): one "is this a supported remote" check (host and transport, the set SQ7 built and Rich ruled, no broadening) shared by `TargetRemote.probe`, `TargetRemote.resolve` (SQ7g) and `install-units` (closing N36's disagreement), `credential_for` left answering only "which credential"; messages name the host; README upgrade line for the `install-units` narrowing. No declared-remote check (dropped, N41). ~1 d | — (N37) | SQ7g |  |  | todo. No handoff yet |
| SQ7g | Juval's workspace row (N41, accepted by Rich): each increment gets a standalone repo, not a linked worktree (a host-side clone of `FLEET_HOME` at the base SHA, remotes stripped, base SHA recorded host-side), which fixes N41's fact 2; squadra sets `FLEET_WORKTREE` explicitly. The agent's commits reach the host by one import into `refs/squadra/quarantine/<item>` in `FLEET_HOME` (2b, Rich 2026-12-03, N43: from a bundle the agent writes, behind one workspace ResourceAccess; was 2a, fetch from the workspace path, with 2b on a test's trigger), verified there (descends from the recorded base, `base..tip` non-empty) by a pure Engine; `commits_present` counted in `FLEET_HOME`; a dry-run decorator ("WOULD import"; `bundle list-heads` under 2b). `TargetRemote.resolve()` returns `(url, credential)` as one value; the push contract (docs only, the push stays unwired) reads `remote_git_argv(r.credential, "push", r.url, <quarantine ref>:refs/heads/<branch>, work_dir=FLEET_HOME)`; a distinct type for host-owned `work_dir`. Cleanup removes the directory (no symlink follow) and the quarantine ref. ADR-0002 addendum (§1, §2, §3). Acceptance: N41's tests inverted, plus Juval's discriminating test (cross-user import, alternates, nested repo, no shared inodes); the cross-user step on the fleet-host was to settle 2a vs 2b, and N43's ruling retires it and the alternates test. Optional, Rich's call: the ADO helper answers only for its own `host=`. ~3.5 d (3–4.5) | — (N37, N41) | Before G2 and before the in-container runner is wired (no command override yet, N41), whichever comes first |  |  | split into SQ7g1–SQ7g5 (`handoffs/SQ7g-workspace-import.md`); N42, N43 |
| SQ7g0 | Rich rules N42's two questions, one at a time: Eric's archive-or-remove question (workspace archived or removed on retry and relinquish; quarantine ref kept or deleted, and its retention) and where workspaces live (Juval consulted first, Eric's location deferral), plus confirming Eric's names. Fills in Choice in every advisor session the rulings answer (Eric's SQ7g names session, any opened here). Ledger, SQ7g handoff updated; no code. ~1 session | — (N42) | PR #76 merged; before SQ7g2 (best before SQ7g1, which then builds the ruled location) |  |  | done, ruled 2026-10-29 before SQ7g1; N42 (Rich's rulings). No code |
| SQ7g1 | The Workspace (Juval's B, A for ADR-0002 §2): each Attempt's `/work` a standalone repo, `clone --no-hardlinks` of `FLEET_HOME` at the recorded base (base recorded host-side through a dry-run-wrapped seam), remotes stripped; squadra sets `FLEET_WORKSPACE` on every compose call; cleanup `remove_workspace` (no symlink follow) and `delete_quarantine` (finalize no longer depends on a branch `FLEET_HOME` won't have); Eric's renames (`workspace.py`, `WorkspaceAccess`, `BundleWorkspaceAccess` (2b, N43; was `FetchWorkspaceAccess`), `workspace_dir` with the old key refused); glossary Workspace and Attempt; N41's (a) tests inverted, Juval's tests 3 and 4. SQ7g0 (N42) adds: workspaces outside `FLEET_HOME`, default sibling `<FLEET_HOME>.workspaces` from one function, an absolute `workspace_dir` override disjoint from `FLEET_HOME` and `fleet_root`, `worktree_dir` refused with "delete the line", the tick refusing a claimed workspace recorded outside `workspace_dir`; `status.json` `worktree` → `workspace` (pre-SQ7g file refused), `--workspace`, `runner-wrap.sh` reads `FLEET_WORKSPACE`, scaffold stops writing the key; `archive`/`prune` retired for `remove_workspace`; test 3 replaced by the listing test and the refusals. ~1.75 d (was ~1.25; SQ7g0's estimate) | — (N41, N42) | SQ7g's handoff PR merged |  |  | done (PR #80); N44, N45 (review fixes, Juval's approach) |
| SQ7g2 | The import and its verification (Juval's C, A for §3), over 2b's transport (Rich, 2026-12-03, N43): `BundleWorkspaceAccess.import_commits(attempt) -> QuarantinedTip` into `refs/squadra/quarantine/<item>/<attempt>` (ref deleted first; refuses root). The host reads the agent's bundle from the workspace's `.squadra/` without following symlinks (a regular file only, copied host-side before git reads it) and fetches only `refs/heads/<branch>` from it in `FLEET_HOME`; it never opens the workspace as a repository. No bundle, no commits (Rich, 2026-12-04, N43): the ref is still deleted first, `last_error` says no bundle was handed over, the board comment says no commits were kept, and the workspace is removed; Juval's no-bundle exit test and same-key test (a stale ref from a reused Attempt number never verifies). The bundle's filename, `increment.json`'s base field and the no-bundle comment and `last_error` wording come from Eric before they're written. The pure verification Engine, `commits_present` counted in `FLEET_HOME`, the import as a dry-run-wrapped seam (`bundle list-heads`, "WOULD import"). Retired by N43: the owner-mismatch refusal, Juval's test 2 (alternates), the cross-user script and its SMOKE.md section, and Rich's fleet-host step. SQ7g0 (N42) replaces "the ref deleted with its Attempt": one exit sequence for retry, escalate, egress-escalate, timeout and relinquish (import, persist the manifest result under `fleet_root/<item>/`, remove the workspace; gated on the workspace being present), refs kept until finalize deletes the Increment's, the exit test (marker, symlink, interrupted rerun); Eric's Quarantine ref, Attempt and Relinquish entries and board-comment wording. N45 (Juval, adopted 2026-12-05) adds: each exit step runs only after the previous one worked (teardown, import, persist the manifest, remove; a failed teardown leaves the workspace), and the exit is resumable (a pending-exit marker in `fleet_root/<item>/`, kept until removal works and re-run every tick), with Juval's test (a fake sandbox whose teardown fails once: workspace and marker survive that tick, the next tick tears down and removes, the marker goes; then the same with `remove_workspace` failing once). **Release gate (N45): SQ7g2 merges before squadra's first live run on the fleet-host.** ~2.25 d (was ~2: +~0.5 d for the bundle import, less the cross-user script and test 2), plus the resumable exit, unpriced: recompute at its handoff (Juval wouldn't guess). **N50:** priced whole at ~3.4 d (the resumable exit alone ~0.9 d), so split into SQ7g2a and SQ7g2b below | — (N41, N42, N43, N45, N50) | SQ7g1; SQ7g0; refreshed by N50 (`handoffs/SQ7g2-pre-refresh.md`) |  |  | split into SQ7g2a and SQ7g2b (N50; Juval's split, SQ12 between them, Rich 2026-12-14); `handoffs/SQ7g-workspace-import.md` refreshed |
| SQ7g2a | From SQ7g2's split (N50): the import and its verification. `BundleWorkspaceAccess.import_commits(attempt)` → `QuarantinedTip` or `NoCommitsKept(cause)` (Eric's `CommitsKept`): root refused, the Attempt's ref deleted first, `.squadra/commits.bundle` read without following symlinks (regular file only) and copied to `fleet_root/<item>/` before git reads it, only `refs/heads/<branch>` fetched in `FLEET_HOME` from the copy's absolute path; the pure verification Engine; `commits_present` counted in `FLEET_HOME`; the import as a dry-run-wrapped seam (`bundle list-heads`, "WOULD import"); finalize deletes the Increment's `refs/squadra/quarantine/<item>/*` (today one Attempt's, `cleanup.py:149`); Eric's 2026-12-14 Quarantine ref entry and settled row (not Attempt or Relinquish: SQ12); ADR-0002 §3. Tests: N41's inverted, stale-ref, the same-key test with a planted `<item>/1`, root, the bundle tests run with fleet root outside `FLEET_HOME`, dry run writes no ref. Nothing cut. ~1.55 d | — (N41, N42, N43, N50) | SQ7g1; the refresh PR |  |  | done (PR #91); N51, N52 (review fixes: the claim deletes the ref, the import only adds) |
| SQ7g2b | From SQ7g2's split (N50): the resumable exit and N47's endings. Ask Juval first whether the manifest read carries `commits_kept` (then `exit-<n>.json`) or stays `manifest-read-<n>.json` (Rich, N50). The exit in four steps (decide the ending; write `pending-exit.json`; teardown → import → manifest read → remove, each only after the last worked; `_end_claim` writes the ending last, then the pending exit goes); the pending exit stores the decided ending, n, edge, `attempt_budget` and completed `ExitStep`s, never a path; the `pending_exit` fact above step 0 replaces `teardown_failed` and `SweepLeak`; four callers (egress-escalate now removes the workspace) plus timeout as an edge (`_timeout` drops `StopContainer`); every ending names Attempt n (no n + 1), Escalated's cause derived from the edge, `Escalated.cap` → `attempt_budget`, `Reaped.edge`, `commits_kept` required; `_escalate_at_claim` → `_decline_claim` writing `AttemptBudgetExhausted`; Eric's texts in both dialects; ADR-0002 §2 made true. Tests: Juval's exit test, the two fail-once tests, the no-bundle exit test, Eric's render test. Cut line: the ending records and texts may trail into SQ7g3, together. ~1.85 d | — (N45, N47, N50) | SQ7g2a; SQ12; SQ21 (N53) |  |  | done (PR #98); N57. Was: before gswa-backend's first live run. **N52 (Juval):** the stored ending carries `commits_kept`, so a re-tick never re-derives the verdict (after the workspace is removed, a re-import reads no commits though an earlier tick kept them). **N53:** `NoCommitsCause` gains `BUNDLE_TOO_LARGE` in SQ21, before its causes reach the board here |
| SQ7g3 | `ResolvedRemote` and the push contract (Juval's D, A for §1, the rest of E): `TargetRemote.resolve()` returning a `ResolvedRemote` or `None`, asserting one host, `credential()` retired (both callers moved); the unwired push argv builder from `ResolvedRemote`, `QuarantinedTip` and `FleetHome`; `FleetHome` as `host_git_argv`'s `work_dir` type; the push contract rewritten in `git_host.py`, `remote_auth.py`, README; N41's (b) tests inverted. **N52 (Juval, review nit 7):** `host_git_argv` with a `FleetHome` `work_dir` also carries a guard against auto-maintenance in the human's repository (`gc --auto` / `maintenance run --auto` after a fetch; the `-c` key or flag checked against git 2.56), covering every `FLEET_HOME` fetch (`fetch_base`, `repo.py`'s fetch, the import), with a hermetic test that every FleetHome argv carries it. ~0.75 d | — (N41, N42, N52) | SQ7g2a |  | SQ7g-workspace-import.md#SQ7g3 | todo |
| SQ7g4 | From SQ7g's cut line (Juval): the ADO helper answers only for its own `host=` (changes pinned bytes); the dry-run approximation's polish. ~0.5 d | — (N41) | SQ7g3 | Not started without Rich; the host binding waits on Rich's call |  | todo; not started without Rich |
| SQ7g5 | The agent's side of 2b (N43): the host writes the recorded base into `increment.json` before launch (`base_commit`, N44); the bundle is `.squadra/commits.bundle` (Eric, N50); squadra's runner-skill template (`_templates/runner-skill.md`) writes the bundle (the Attempt's branch from that base) just before `outcome.json`, as part of the final act, and says the bundle is how commits reach the host; a README upgrade line telling consumers to update their copy. app-backend's copy (`.claude/skills/afk-slice-runner/SKILL.md`) is a coordinated change for Rich. Not claude-skills (N43 corrects Juval's price). The template writes the bundle on every exit the runner chooses (the `needs-decision` and `failed` parks and step 6's transient-failure exit), not only in the final act; `runner-wrap.sh` is not touched (Rich, 2026-12-04, N43). ~0.5 d | — (N43, N50) | SQ7g2a | Before gswa-backend's first live run | SQ7g-workspace-import.md#SQ7g5 | todo; before gswa-backend's first live run (N50) |
| SQ7h | Juval's compose-boundary row (N41): fail closed before launch if the compose file's resolved binds include `FLEET_HOME`, its `.git` or `fleet_root` (N45: an overridden `FLEET_ROOT` outside `FLEET_HOME` isn't covered by `FLEET_HOME` alone), and, only if needed, run post-launch compose calls from a host-held copy of the compose file (or label filters) behind the shared `teardown(project)` verb. Since N45 the post-launch calls read no file at all (`compose -p <project>`, from `/`). ~0.75–1.25 d, uncertain (compose mechanics unverified) | — (N41, N45, N49) | The bind guard (N49): before gswa-backend's first live run, beside SQ13. The host-held copy: only if the fleet-host teardown check (SQ10's entry condition) fails (N45). The host-held copy changes what app-backend's `..` resolves to, so it needs app-backend's `FLEET_WORKSPACE` rename (required form) first (N42) |  |  | split into SQ7h1 and SQ7h2; was: todo; proposed by Juval, accepted with his proposal; trigger rewritten by N45. **N49:** the bind guard is an allowlist, not a denylist: bind sources, resolved, only under the Attempt's workspace (a denylist would grow with every fleet's directories and `~/.config/squadra/`); moved before the first live run (Rich: "Both", with CODEOWNERS on gswa-backend). No handoff |
| SQ7h1 | SQ7h's bind guard: before launch, refuse any compose bind that isn't on N49's allowlist. The details are in SQ7h's row. **N58 (PR #101 review round two):** the same pre-launch read also checks the interpolation contract, Juval's rule: for each variable the compose file interpolates, refuse when the host has it set but docker's environment (allowlist ∪ passthrough ∪ `FLEET_WORKSPACE` ∪ agent projection) leaves it out, naming the variable and `FLEET_DOCKER_ENV_PASSTHROUGH` (a credential-shaped name: it can never pass, stop interpolating it); unset on the host passes, its default applies. Reads whether a host variable is set, never its value. A verb on the sandbox boundary, called as a pre-claim gate beside `agent_credential`; it reads the same file bytes `up` reads. How names are extracted (a stdlib `${…}` scan handling `$$`, or a compose subcommand): the builder's, from docker's documentation | — (N41, N45, N49, N58) |  | Before gswa-backend's first live run |  | todo |
| SQ7h2 | SQ7h's host-held copy: run post-launch compose calls from a host-held copy of the compose file, or label filters. The details are in SQ7h's row | — (N41, N45) | SQ10 | Trigger: the fleet-host teardown check (SQ10's entry condition) fails (N45). Needs app-backend's `FLEET_WORKSPACE` rename first (N42) |  | todo |
| SQ7i | Where `fleet_root` (per-Increment host state: `status.json`, lock, sidecars, and after SQ7g2 the persisted manifest result) lives (Juval, SQ7g0's Q2 session; Rich, 2026-10-29). Today it defaults to `FLEET_HOME/.claude/fleet`, untracked in app-backend (not ignored), and `constants.py`'s "git-excluded there" comment is false (SQ7g1 corrects the comment). Juval: the milder form of the workspace nesting problem; a move puts state and workspaces in separate siblings of `FLEET_HOME`, never one inside the other. Eric: never inside `<FLEET_HOME>.workspaces`; state's sibling gets a name of its own (from Eric when ruled). Also: the default is derived in five places (`constants.py:55`, `cli.py:386`, `fleet-tick.sh:20`, `fleetctl.sh:39`, `runner-wrap.sh:52`), to become one function like `default_workspace_dir`; the fleet-host passes no `--fleet-root`, so a moved default moves its live state (migration for Rich). Location, name and migration unpriced; Juval and Eric consulted at its handoff. Juval (N45, second review): `fleet_root`'s single derivation follows `default_workspace_dir`'s convention (resolved) | — (N42) | SQ7g1 | Not designed yet; split by N49 |  | todo; added at Rich's request 2026-10-29, not designed. **N49: split.** The fleet-host's location is settled: `/opt/squadra/fleets/<name>.fleet-root`, passed as `--fleet-root` by SQ18's activate (no code change). The code half keeps its float (dev hosts): Eric's `FLEET_ROOT_DIR_SUFFIX = ".fleet-root"` and `default_fleet_root(fleet_home: FleetHome)` beside `default_workspace_dir`, so both use one suffix. Sites now `constants.py:57` and `runner-wrap.sh:71`. No handoff |
| SQ8 | claude-skills DB-D13 (DB11; Rich's ruling of Juval's "A second break in the same rule", board-knowledge `sessions/2026-10-27-juval-first-run-parent-scope.md`): report partial items as data, in a fixed format, instead of only `squadra board origins`' one stderr line per partial item (N18), which is not contract. The case: a first run stops mid-create of a queue, leaving a partial item; the map is revised (a title changes); `increments_by_origin` leaves the partial item out, so design-to-board's re-run takes the first-run path, its checks pass, and `queue` is refused (`QueueRefusedError`, exit 3) with a fix that loops. Each entry carries at least the item id and the Origin, and enough for a caller to tell whether a `queue_increment` with given arguments would finish it or be refused under N14's retry rule; better, keep that judgment in squadra behind `check_queue_finishes`, as SQ5e did for scope. Verb or shape is this effort's to settle (`/ask-juval`, `/ask-eric` if wanted); not in `origins`' `{origin: …}` shape, for the reason DB-D12 kept scope out of it. Add it to `verb-contract.md`; the fake answers it too. Unblocks claude-skills DB11 (S9), which first probes the loop on the fake | — (DB11) | — (scheduled around SQ5f, Rich's call; never alongside another unit on this branch) |  |  | done (PR #62); N32 |
| SQ9 | SQ8b's finding (N32): `squadra board queue --body-file PATH` read the file in text mode, whose universal newlines turned `\r\n` into `\n`, so a CRLF body was not passed exactly as given (N19) and a planner's own CRLF body would then meet an A3 or N14 refusal. Read the bytes and decode UTF-8 (shared with `partial-items --requests-file`); a body file that is not UTF-8 is exit 2 like any unreadable `--body-file`, not a traceback. Stdin already kept `\r\n` | — (SQ8b) | SQ8 |  |  | done (PR #63); N33 |
| SQ10 | The in-container runner's wiring: the agent service's command runs the runner, which until now nothing does (N44's fact 7). No design yet; this row collects what's ruled to land in it or before it (N45, Juval, adopted 2026-12-05). (1) The host's claim record is the only source of any value that names a host path, a ref or a counter: branch, workspace and Attempt number live in a record the host writes at claim, beside `claimed-at` and `base-commit`; `status.json` carries only the run's reports (phase, heartbeat, `parked_state`, `last_error`) and is validated like `outcome.json`, never a path to delete or a counter to trust. (2) Every per-Attempt fact (issue id, branch, attempt, workspace) reaches the runner through one channel, not one through the consumer's compose `environment:` (N45, finding 2). (3) Juval's test, before the wiring: one claimed item with `branch: ".."`, a workspace outside `workspace_dir`, `attempt: 0` and an unparseable compose file, among ten awaiting finalize; nothing outside its host-recorded workspace is touched, only it is parked, its project is torn down by name, the other ten finalize. (4) Entry condition, on the fleet-host (no Docker on Rich's Mac): launch a project, break and then delete its compose file, call `teardown(project)` from the tick's working directory, and confirm with docker queries that don't go through compose that no containers, networks or volumes remain for the project, each checked separately. If it fails, SQ7h's host-held copy or label filters go behind the same verb. (5) Whether the host can remove what the agent's uid writes (root-owned files under `/work`; N45, finding 4). (6) N43's (d), the bundle checkpoint, on its trigger. (7) Eric (N45, second review): add *Claim record* to GLOSSARY (host-written at claim: `claimed-at`, `base-commit`, branch, workspace, Attempt), and reserve "recorded" for it; re-point the traversal check at the claim record's branch **N57 (Juval, PR #98's second review):** acceptance item: the two-fault residual. The gather keeps a tip, the pending exit's write fails so no exit starts, and next tick both the gather's and the exit's imports fail: the record says none while the ref holds the tip. It closes once the claim record exists, because the import can then report the ref's state safely (N52's option 3). **N57 round three (Juval):** acceptance items: (a) with no status file, edit the title after the claim; a pending exit stalled at TEAR_DOWN resumes, imports from and removes the workspace made at the claim (turns `tests/test_exit_guards.py`'s strict xfail `title-edited-no-status` into a pass; remove the marker); (b) finish an orphaned pending exit (its item in no listing) host-side from the claim record, and log that its ending can't be written; (c) no board text interpolates a value read from `status.json`; (d) decide a bound on PROVISIONING (a claimed item with no container and no status never leaves it, e.g. Reaped on DONE then moved back to ACTIVE); (e) `_run_exit` and the ending take only the pending exit, the claim record and the board's current state, so no `IncrementView` crosses into them; (f) a ~35% review allowance (state that survives across ticks), and Juval's three-part admission rule from its first review round | — (N43, N44, N45, N50) | SQ7g2b, SQ7g5 | Before gswa-backend's first live run; no design yet |  | todo; row added by N45 (the wiring had none, N43). **N49:** the VM start for (4) also takes SQ11's measurements (`readlink -f /opt/squadra/app-backend`, `df -h /opt/squadra`, `lsblk`, one Attempt's workspace size, app-backend's docker image and volume footprint) and decides the data disk by Juval's rule (comfortable headroom: none now; tight: mount one at `/opt/squadra/fleets` before the first live run). (5): one OS user runs every fleet on the host. No handoff. **N50 (Juval):** item (1)'s claim record must feed `_build_facts` and `_next_attempt` before a contained agent runs: without `status.json` every contained Attempt is 1, so exhaustion never fires (a failing agent is retried without limit) and each retry replaces `<item>/1`. **N52 (Juval):** the acceptance list takes review item 1's scenario (Attempt n+1 exits before its runner writes a status, so the gather reads Attempt n's number and branch), with the sharper case: if `_remove_workspace` also failed, a stale-identity import re-keeps Attempt n's own bundle under `<item>/n` and counts it against Attempt n+1's base commit. Only the claim record closes that. **N53 (Juval):** the VM start's disk measurements also check that headroom covers SQ21's bundle size cap; rerun SQ21's fsck test (acceptance test 3) with the fleet-host's git; and settle what bounds a workspace's size, since an agent can fill the same disk with real bytes in its own workspace. **N54:** the size cap is 64 MiB; the fsck test fails on any git before 2.46, which ignores the flag on a bundle, and cloud-init installs jammy's stock `git`, so the fleet-host needs a newer git before the first live run (**Rich's action**, steps in N54; SQ22 may remove the need). **N55:** it did: the guard holds on 2.34.1 and 2.45.0, so no newer git is needed. Still rerun `tests/test_workspace_import.py` with the fleet-host's own git, and count about twice the bundle's size cap in `fleet_root` during an import. **N55 (Juval, PR #95's review):** before the first live run, a preflight beside the remote credential's: when the host's git config holds a value squadra can't run under (`protocol.file.allow=never` is the one known), refuse every claim with one line naming the setting. Never override it. **N58 (PR #101, finding 4):** the VM start also runs the passthrough smoke step: with the consumer's list set, launch one Attempt, then run `ps -q`, `exec -T`, `logs` and `down -v` against it with `FLEET_DOCKER_ENV_PASSTHROUGH` unset, and record which pass. It gates N58's launch-only follow-on |
| SQ11 | The fleet-host's layout, now that it may host many fleets (Rich, 2026-12-06: provisioned "a long time ago, before squadra", for one application, gswa-backend, called `app-backend` in squadra's docs; squadra "may be working across many repos and projects at a time"). As provisioned: `FLEET_HOME=/opt/squadra/app-backend`, `/opt/squadra` an ordinary directory cloud-init creates and hands to `azureuser`, no data disk, mount or symlink, app-backend cloned in place by the first `fleet-tick`, the default workspaces at `/opt/squadra/app-backend.workspaces` on the OS disk (N45, second review, C). One `fleet-host.env` naming one fleet, one venv and one `PINNED_VERSION` for the host, though the units are already per fleet (SQ5g, SQ5g2). `/ask-juval` on the layout (per-fleet vs host-wide, a data disk, what changes in squadra vs provisioning, and when), then `/ask-eric` on its names; Rich rules; ledger, rows and build rows follow. No code, no VM start | — (N34–N36, N42, N45, N47, N49) | The ledger-sync session (`handoffs/SQ11-pre-ledger-sync.md`) done; not alongside another board-writes unit; its note is N49 (the sync took N48) |  |  | done (PR #88); N49 (ruled 2026-12-11). Build rows SQ17–SQ19 |
| SQ12 | Glossary and ADR-0007 for N47, before any code. GLOSSARY.md: Eric's entries Host, Holder, Claim, Fleet lease and Rehost; the Attempt amendment (charged = ran and failed; declined and rolled-back claims are not Attempts; the five endings); Relinquish's three fixes; "claim budget" and "attempt budget" in full. ADR-0007, parallel hosts (i′): one host at a time through the fleet lease, the contract, the closed ending set and the records that are not endings, the charge rule, the must-do and must-not lists, deferral (ii) with its triggers, (iii) deferred indefinitely. `/domain-modeling` for the glossary, Eric reviews. No code. **N49 adds:** Eric's revised Host entry, and Fleet home and Fleet root (Fleet root with Juval's note: until SQ7i, the default on hosts without an explicit `FLEET_ROOT` is inside the fleet home); strike Fleet's last sentence ("fleet host" retires for Host; "fleet-host" names only the VM kind `docs/fleet-host/` provisions); ADR-0007 calls fleet_root "host-local, never shared, never copied by a rehost", not "cache". **N50 adds (Eric):** one Attempt entry merged from three sources: Eric's 2026-10-29 text (confirmed by Rich, never entered: the quarantine ref among its parts, "once pushed, its branch and PR", "ends the same way", "unless the fleet escalates it"), N47's (charged = Reaped or Escalated; Eric's 12-07 "Reaped" draft is superseded) and "declined"; decide whether config's `max_attempts` keeps its name | — (N47, N49, N50) | N47; after SQ7g2a and before SQ7g2b (Rich, N50) |  |  | done (PR #97); N56 |
| SQ13 | Credential, per N47 and claude-skills T2-D13, scoped by N48 (Juval, adopted 2026-12-11). **One change before the first run on any machine logged in to `gh` as `rinman24`:** (c1) the static credential Utility `token(repository) -> (token, expires_at)`, its source configured on the host; (a) no fallback to `gh`'s own login, at the transport: every `gh` and git call gets an explicit environment built from the Utility, never a copy of `os.environ`; the token never enters squadra's own environment; github.com's git helper reads an environment variable like ADO's (`remote_auth.py:89`), not `gh auth git-credential` (`remote_auth.py:92-97`); `gh`'s stored login is unreachable (e.g. its config directory pointed at an empty one); with no credential, nothing calls `gh`. It covers every squadra process that touches GitHub: `start`, the tick, `init --check` and every `squadra board` verb; (b) docker's environment as an allowlist (what `docker` needs, established by running it, plus `FLEET_WORKSPACE`), not a strip list (`sandbox.py:158-164`); (e) refuse a fleet whose `repository` owner and `project_owner` differ, case-folded (claude-skills T2-D13 (1); `config.py:148-149`); (f) the loader refuses a credential key in `squadra.toml` (it lives in the repo agents write). Fix the text that instructs the fallback: `supervisor.py:247`, `scaffold.py:182`, `github_board.py:6`, `remote_auth.py:17-19`. **Acceptance** (claude-skills T2-D15 (4) (b1) cites it): hermetic, rows 1–6 of Juval's table (board-knowledge `sessions/2026-12-11-juval-sq13-credential-gate-scope.md`, Q3), a stub `gh` logged in as `rinman24` and a recording `DockerRun`; rows 1–3 are the security gate. Live, (b1) as T2-r5's first observation: the fleet's first board edit and first PR are recorded as the App, and with the credential removed `squadra start` refuses. **After the first run:** (c2) the App-minted Utility, before T2-r5 runs unattended only if one squadra process outlives a token (Juval's 12-06 blocking question 2, unanswered); (d) README Install, one line: create an agent PR author for your trust domain before installing. **N49:** the credential source and the host id live in the unit user's `~/.config/squadra/config.toml` (`[host] id`), so goss's smoke runs as that user (SQ18); SQ7h's allowlist lands beside SQ13 before gswa-backend's first live run, and Rich adds CODEOWNERS for `/.squadra/` and `/squadra.toml` on gswa-backend's `main` (GitHub `genshift`) before it; SQ19 follows (e) | — (N47, N48, N49) |  | Before the first run on a machine logged in to `gh` as Rich |  | split into SQ13a, SQ13b and SQ13c |
| SQ13a | SQ13's (b) and (e): docker's environment as an allowlist, and the loader refuses a fleet whose `repository` owner and `project_owner` differ, case-folded. The details are in SQ13's row and the handoff. ~0.5 d | — (N38, N47, N48) |  | Before the first run on a machine logged in to `gh` as Rich. Decision 1 in the handoff ruled first | SQ13-credential-gate.md#SQ13a | done (PR #101, merged); N58 |
| SQ13b | SQ13's (c1), (a), (f), the stale texts and (d): the credential Utility and its host config, and no fallback to `gh`'s login, at the transport. The details are in SQ13's row and the handoff. ~1.5–2 d | — (N47, N48, N49) | SQ13a | Before the first run on a machine logged in to `gh` as Rich. Decisions 2 to 4 in the handoff ruled first | SQ13-credential-gate.md#SQ13b | todo |
| SQ13c | SQ13's (c2): the App-minted Utility. Not needed if the credential command (the handoff's decision 2) can mint a token itself. Not priced | — (N47, N48) | SQ13b | After the first run; only if the credential command can't mint |  | todo |
| SQ14 | The claim contract (i′), per N47: must-do items 1–7; the charged count and `AttemptBudgetExhausted`; endings name Attempt n; Escalated's cause; `Escalated.cap` → `attempt_budget`; the property test. Answer Juval's conditional-write question before the lease record's format is frozen. **N49:** the ADO board adapter is frozen until here. If no ADO-board fleet is planned within SQ14's horizon, unregister `ado` from `PROVIDERS` and remove `AzCliAdo` and its conformance tests (the seam, the registry and the contract suite stay); otherwise ADO gets the claim contract, priced at SQ14's handoff. The host id stamp is `fleet_root/host-id`, beside `fleet-name`. **N50:** PR-stage Attempts ruled (Rich): a review answer is a fresh Attempt, so once its PR opens a PR-stage Attempt is held by the fleet with no host (SQ20 designs the path). `end_claim` becomes `_end_claim`'s body (SQ7g2b). A rehost drains the source's pending exits, then runs the same exit on the source before `end_claim(…, Rehosted)`. The Escalated and declined-claim texts name the holder's host beside `FLEET_HOME` (Eric) **N56:** build ADR-0007's contract, which replaces N47's `hold_fleet`, `surrender_fleet` and two-outcome `claim`, and its must-do list, which adds to N47's seven. A rehost never touches the credential. Renewal starting values (Juval): every tick, expiring after 10 tick intervals; refuse a tick interval too long for the expiry. PR-stage Attempts stop counting against the runner cap in the same change that adds the PR-stage cap. Rename `max_attempts` → `attempt_budget` and `FLEET_MAX_ATTEMPTS` → `FLEET_ATTEMPT_BUDGET`, refusing the old variable. Board texts: Relinquished's PR-stage form (Eric); a Rehosted text with a forced form; the host in the shared commits clause, not only in Escalated and the declined claim; where a text points at `<item>/*`, say that each Attempt's own comment names its host. Juval at the handoff: ADR-0007's open list. His and Eric's test lists are in their 2026-12-16 sessions **N57 (Juval, PR #98's second review):** `end_claim` must not end a claim without a successor: a Reaped ending whose requeue is refused on DONE keeps the holder (`claimed`) for finalize, or SQ14 reintroduces the defect. Price a review allowance of about 20% for a unit whose state survives across ticks (SQ7g2b's two rounds). **N57 round three (Juval):** correct that allowance to ~35% (SQ7g2b's three rounds came to ~38%), and apply the three-part admission rule from SQ14's first review round. Acceptance: an exit whose pending-exit delete fails for k ticks writes its ending once (board-held claim; all three board shapes). Must-do 4 adds: represent "Attempt n has ended; the Increment awaits finalize" apart from "Attempt n is in flight" (test: Reaped on DONE, then DONE → ACTIVE: no cap slot, no exit, `exit-n.json` byte-identical, a state that names it). Eric: qualify the Quarantine ref entry's merge deletion to Increments the fleet still holds when the PR merges; an Escalated Attempt hands its refs to a human. `end_claim` takes no `IncrementView` | — (N47, N49, N50) | SQ12, SQ7g2b |  |  | todo |
| SQ15 | `squadra init --check` must not write: check without scaffolding, or report the missing files (N47 finding). Also `cli.py:200`'s `board` help, which lists four verbs and leaves out `partial-items` (N48) | — (N47) |  |  |  | todo |
| SQ16 | `squadra init` (and so `--check`) resolves the target repo from `--fleet-home` or the cwd, never `FLEET_HOME` (`cli.py:230`), while every other verb honours `FLEET_HOME` through `load_config`. design-to-board's exit-2 fix text sends its user to `init --check`, which then checks the wrong repo when `FLEET_HOME` is set (N48). With or after SQ15, which touches the same function | — (N48) | SQ15 |  |  | todo |
| SQ17 | Per-fleet inputs through one env file (Juval's C3 as changed, N49). `install-units --env-file PATH` renders a required `EnvironmentFile=PATH` (no `-` prefix: a missing file fails the unit closed) and reads `FLEET_REPO_URL` from it; it refuses `--env-file` together with `--app-repo-url`. The file is `KEY=value` lines, no quoting, no expansion (bash, systemd and Python all read it); only `FLEET_REPO_URL` and `FLEET_MAX_RUNNERS` are allowed, any other key refused, not shadowed. The unit stops rendering the repository URL and renders only derived or host-wide values (`FLEET_HOME`, `FLEET_ROOT`, `FLEET_INSTALLED_NAME`, `FLEET_PYTHON`, `FLEET_KEY_VAULT`). SQ5g2's discovery of an installed fleet's repository (`units.py:41-43`, `:130`) follows that unit's `EnvironmentFile=`. Rename `FLEET_APP_REPO_URL` → `FLEET_REPO_URL` throughout (Eric; nothing live, no migration); `units.py:70`'s docstring ("the app-backend checkout") and `constants.py:61` ("claim budget" → runner cap). ~0.75 d | — (N49) |  | Before gswa-backend's first live run |  | todo; before gswa-backend's first live run |
| SQ18 | Fleet-host provisioning for many fleets (N49: Juval's layout, Eric's names). cloud-init: `fleet-host.env` per host only (`FLEET_KEY_VAULT`, `FLEET_VENV`, `FLEET_USER`); `/opt/squadra/fleets/` created; app-backend's inputs in `fleets/app-backend.env`, its `FLEET_HOME` `/opt/squadra/fleets/app-backend`. `fleet-host-activate.sh`: the venv once, then per `fleets/*.env`: the name from the filename, `FLEET_HOME` `fleets/<name>`, fleet root `fleets/<name>.fleet-root`; refuse a per-fleet or per-holder key in `fleet-host.env`, a per-host key in a fleet file, and a `FLEET_HOME` whose basename isn't the name; `install-units --env-file --fleet-root` per fleet; drop both `az devops configure` lines (no ADO fleet on this host). goss and SMOKE per fleet; the dry-run tick as the unit user with the fleet's env file, not root; sections "Install a fleet on this host" and "Uninstall a fleet from this host" (drain first; the install section is also a rehost destination's runbook; never copy the fleet root) and "Upgrading a host" (stop every timer, wait for ticks, pip, `install-units` per fleet, re-enable). `disk_setup`/`mounts` only if SQ10's measurement says so, with the env files written after the mount. ADR-0002 §11 addendum: the layout, the three scopes (per fleet, per holder, per host; told apart by what a rehost does), a fleet-host carries one Host, `FLEET_*` is squadra's namespace, not "per fleet". Doc fixes: README:258 and `CLAUDE.md` (fleet home, not "target repo"), README:490 ("on a host"), ADR-0002 §12 (runner cap, per holder); README: ADO board support frozen as-is until SQ14. ~1–1.5 d **N50:** "Uninstall a fleet" says the fleet's quarantine refs go with its fleet home (Juval) **N56:** the scope is "per fleet on a host", not "per holder" (a holder can have no host). Install gains a step: a person takes the fleet lease before the timer is enabled (once SQ14 is built). Uninstall: if this was the host's last fleet and you are leaving the host, revoke the host's key | — (N49, N50) | SQ17 | Before gswa-backend's first live tick |  | todo; before gswa-backend's first live tick |
| SQ19 | One trust domain per host, enforced (Juval's C2, N49): `install-units` refuses a fleet whose owner (`repository_identity`, case-folded, the comparison SQ13 (e) uses) differs from the installed fleets', and refuses when either owner is unresolvable (SQ5g2's pattern; SQ17's discovery). Going GitHub-only doesn't retire it: a personal `rinman24` fleet on the `genshift` host under a credential that reaches both owners would span two trust domains silently. ~0.5 d | — (N47, N49) | SQ13a, SQ17 | Before a second fleet's install on any host |  | todo; before a second fleet's install on any host |
| SQ20 | The review-response path (N47 left it to SQ7g2; N50 moved it out). First question: does any agent answer reviews, or only humans ("none" is a legitimate outcome)? If agents do: how a review becomes a claim; the new Attempt's base (the PR head on the remote); how Attempt n relates to n + 1 (an amendment to N47's ending set, for Rich); whether it is charged to the attempt budget; whether handoff and the needs-decision park run the exit once G2's push reads the quarantine ref, so the workspace dies at handoff. Ruled already (Rich, N50): a review answer is a fresh Attempt; once its PR opens, a PR-stage Attempt is held by the fleet with no host. Unpriced; Juval at its handoff **N56:** until this rules otherwise, a PR-stage Attempt ends only Finalized or Relinquished (ADR-0007 decision 5) | — (N47, N50) | SQ14 | Also waits on G2, which isn't an item in this ledger |  | todo; no handoff |
| SQ21 | Bounded intake of agent-written files (Juval, N53; PR #91's review items 2 and 4, and a third finding). **Item 2:** the bundle's size cap, one constant set from gswa-backend's largest `base..tip` bundle plus a margin, checked on `st_size` and counted while copying, with its cause `BUNDLE_TOO_LARGE = "bundle too large: over the size cap"` (Eric). **Item 4:** `fsckObjects` on the import's fetch (`_fetch`) only, never in `host_git_argv`; if a test shows it has no effect on a bundle fetch, it splits out. **Manifest:** `read_manifest` bounded, no-follow and never raising (today one invalid byte in `outcome.json` aborts the tick). Unpriced | — (N51, N52, N53) | SQ7g2a; after SQ12 and before SQ7g2b (may run before SQ12) |  |  | done (PR #94); N54. Item 4 holds on git before 2.46 since SQ22 (N55) |
| SQ22 | SQ21's follow-up (Rich, 2026-12-16). First `/ask-eric` on the names SQ21 chose without Eric (N54) and on the scratch repository's, then apply Rich's ruling. Then a failed import must leave none of git's temporary packs (`objects/pack/tmp_pack_*`) in `FLEET_HOME`: fetch the bundle into a scratch repository first, which may also make the fsck guard hold before git 2.46. Unpriced | — (N54, N55) | SQ21; before SQ12 |  |  | done (PR #95, merged); N55 |
| SQ23 | Board text and pending-exit hardening (Juval, N57 round three; PR #98's third review, findings 7 and 8). Every string interpolated into a board text is escaped for its dialect, in both renderers: the branch, `runner_id`, `reason`, `pr_url` and the quarantine ref; HTML-escaping for ADO, and a code span that can't be closed early for Markdown. Test: a table of hostile strings (`<`, `>`, `"`, a backtick, a newline) × every event × both renderers. The pending-exit parser takes the item id and refuses a kept tip whose `ref` isn't `quarantine_ref(item, attempt)`, and refuses edge-and-ending pairs the engine never produces (Reaped with EGRESS_DENIED). **From PR #98's fourth review (Rich, 2026-12-21: a ledger line under the admission rule; only a hand edit of `fleet_root` reaches it):** `_orphaned_pending_exits` filters `fleet_root`'s children with `isdigit()` and then calls `int()`, so a directory named like `²` or `①` raises and ends every tick; use `isascii() and isdecimal()` and skip leading zeros (a stray `07/` is not #7). Test with `²`, `①` and `07` directories. Same review for the older `isdigit()` → `int()` sites, `board.py:839` and `:879`. ~0.25 d | — (N45, N57) | SQ7g2b | Before gswa-backend's first live run |  | todo; before gswa-backend's first live run |

## Notes from squadra sessions

Choices made while building, inside what DB-D1 settles. Not decisions in the
DB-D sense; ADR-0004 and ADR-0005 record the model and contract changes.

- N1 (SQ1): `[board.states].withdrawn` is optional. ADO-Basic has no withdrawn
  state, so a required key would break every existing config. Consequence for
  SQ2: `withdraw_increment` on a board with no withdrawn state raises
  (`set_state` into an unmapped bucket raises `BoardValidationError`).
- N2 (SQ1): `squadra.engines.check_transition(current, target)` is the rule
  `withdraw_increment` must call. WITHDRAWN → WITHDRAWN is a no-op, so a
  repeated withdraw is idempotent. SQ2 kept ACTIVE → WITHDRAWN refused, now as
  the DB-D2 ruling (no cancel path), and updated ADR-0004 decision 2.
- N3 (SQ1; **amended by SQ5d**, N27): the tick does not query the WITHDRAWN
  bucket, so withdrawn items do not appear in `states={…}`; their successors
  appear as `predecessor-withdrawn`. If design-to-board's acceptance test
  (DB-D1 step G) needs withdrawn items listed, that is a tick change, not an
  adapter one. Since SQ5d the tick queries WITHDRAWN for items still carrying
  the `claimed` tag only: each shows once as `withdrawn-in-flight`, the tick
  that relinquishes it; unclaimed withdrawn items still do not appear.
- N4 (SQ1): one native state name may map to one bucket only (`ConfigError`
  otherwise); `validate_config` fails on any Issue state the map leaves out.
- N5 (SQ2): the handoff said "`BoardAccess` gains the three verbs". SQ2 split
  them instead (ADR-0005): `BoardAccess` gains two raw primitives,
  `create_increment(IncrementRequest)` and `items_with_origin()` (unkeyed, so
  duplicates stay visible); `squadra.increments.IncrementBoard` holds the three
  verbs and applies every rule once. DB-D1 A2 puts the rules in squadra's
  orchestration, and the tick, the query and the writes now share one scope
  predicate, `engines.parent_in_claim_scope`. The ADO adapter raises
  `NotImplementedError` for both primitives.
- N6 (SQ2), **settled by SQ2b** (board-knowledge `sessions/2026-10-09-juval-increment-verb-settlement.md`): two fail-closed narrowings beyond the rulings:
  `queue_increment` refuses an Origin that is on the board as WITHDRAWN
  (glossary: never reused) instead of returning it, and `withdraw_increment`
  refuses an item outside the claim scope (Juval case 5: write nothing).
  Settlement: keep both (Juval). Each refusal now names its way out: a new
  Origin; `squadra stop`, restore scope, withdraw again, `squadra start`
  (restoring scope first lets the next tick claim the item). ADR-0005
  decision 3 amended; contract and signatures unchanged.
- N7 (SQ2), **ruled by Rich, 2026-10-09: option (iii), withdraw by Origin; built by SQ2c** (see N11). Put to him by SQ2b (board-knowledge `sessions/2026-10-09-juval-increment-verb-settlement.md`): `withdraw_increment` accepts any in-scope QUEUED item,
  including one queued by hand with no Origin. Restricting it to Origin-bearing
  items costs one board-wide read per withdraw.
  Juval: option (iii), `withdraw_increment(origin)`, CLI `--origin`. It changes
  the signature DB-D1 and DB-D4 froze, so SQ2b did not settle it (handoff
  rule). If Rich takes it, record it as reopening DB-D1/DB-D4 in claude-skills;
  Eric names the not-found refusal; the verb re-reads `item_state` just
  before `set_state`.
- N8 (SQ2), **ruled by Rich, 2026-10-09: Juval's design; contract built by SQ2c (see N12–N15), fault-injecting fake in SQ3, GitHub in SQ5**. Put to him by SQ2b (board-knowledge `sessions/2026-10-09-juval-increment-verb-settlement.md`): `create_increment` is one business write. If GitHub needs
  several calls (create issue, sub-issue link, dependencies, project status),
  the adapter must order them so no tick can claim the item before its links
  exist. Under `"whole-board"` an unlinked QUEUED issue is claimable, so links
  go on before the item enters the QUEUED status. A crash mid-create leaves
  the item with its Origin and missing links, and A3 then refuses the retry
  for good. Juval: the guarantee stays in the adapter as four obligations
  (Origin on the first call; the item in no bucket until one last write puts
  it QUEUED; visible to `items_with_origin` meanwhile), and a retry finishes
  a partial item whose fields agree with the request (predecessors a subset),
  refusing only on real disagreement; `OriginRecord` gains a completeness
  field, `create_increment` an `incomplete_item` parameter, and
  `increments_by_origin` omits incomplete items. That writes where A3 refuses
  today and changes DB-D4's "every Origin", so SQ2b did not settle it. If Rich
  takes it, it is built (contract, engines, primitive docstring, contract
  tests) before SQ3, whose fake then fails `create_increment` on demand
  mid-way (Juval's tests 1–5).
- N9 (SQ2): Juval's discriminating cases 2, 4, 5, 6 and 7 are contract tests in
  `tests/contract/test_increment_contract.py` (both fakes). Cases 1 and 3 are
  design-to-board behaviour with no squadra-side assertion.
- N10 (SQ2b; **closed by SQ5d** without a compare-and-set: the relinquish rule, N27; raised by Juval in board-knowledge `sessions/2026-10-09-juval-increment-verb-settlement.md`):
  `withdraw_increment` reads the state, then writes it, and the ticker claims
  in its own process, so a claim can land in between: WITHDRAWN on an item a
  runner is working, the ACTIVE withdrawal DB-D2 refuses. SQ2 had the same
  window. Closing it needs a compare-and-set write from the provider (an SQ5
  fact) or a tick rule for a live sandbox on a WITHDRAWN item. Does not block
  SQ3. Closed by the tick-rule route (Rich's N25 Choice, option A): the race
  leaves the same facts as a human withdrawing a claimed item, so the next
  tick relinquishes it. Contract test: a claim injected between
  `withdraw_increment`'s re-read and its write
  (`test_a_claim_racing_a_withdrawal_is_relinquished_next_tick`). GitHub's
  compare-and-set was not checked: not needed.
- N11 (SQ2c): `withdraw_increment(origin)` follows Juval's steps 1–5 and
  returns the item id (the CLI's `{"item_id": …}`). An Origin carried only by
  a partial item counts as absent: `UnknownOriginError`, nothing written, the
  same as `increments_by_origin`, which does not show it either. The message
  names the partial item. A hand-queued item with no Origin is out of reach.
- N12 (SQ2c): completeness is `OriginRecord.lifecycle: Lifecycle | None`, `None`
  for a partial item, read through the `OriginRecord.partial` property, not a
  separate flag. A flag would still need `lifecycle` to hold a bucket for an
  item in none (every bucket is wrong, per Juval's N8), so two fields could
  disagree. Pyright strict now makes every reader handle `None`;
  `as_increment` raises on it. Eric agreed.
- N13 (SQ2c): Eric named the terms (board-knowledge
  `sessions/2026-10-09-eric-increment-verb-partial-item.md`):
  `UnknownOriginError` (not `…Refused`: no rule forbids the act, there is no
  Increment to act on; it sits beside `DuplicateOriginError`), and **partial**
  (`OriginRecord.partial`, `partial_item=`, `seed_partial`). Not "incomplete":
  "complete" already means delivered here (`completed_pr_url`, FINALIZING), so
  "incomplete item" reads as "undelivered". Partial qualifies an item, never
  an Increment. Neither term enters `GLOSSARY.md`: both belong to the
  primitive's model, not the planner's language. "Partial item" is defined in
  ADR-0005 decision 1. Superseded in part by N31 (2026-10-27): "partial item" entered
  `GLOSSARY.md` and `GLOSSARY-SETTLED.md` once SQ8's read made it Published
  Language; `UnknownOriginError` stays out.
- N14 (SQ2c): `check_queue_finishes` compares title and body exactly, because
  `OriginRecord` cannot show them absent. So obligation 1 reads "the Origin,
  title and body go on with the first call". An adapter that wrote either
  later would make every finishing retry refuse: loud, not wrong. The parent
  is compared only once set, and the predecessors present must be a subset.
  `item_state` on a partial item raises `BoardValidationError` (no new class),
  so a tick that reaches one through a predecessor link fails loudly. Both
  fakes refuse `partial_item` naming anything but a partial item that carries
  the request's Origin, as a guard against a caller bug; SQ5's adapter should
  do the same.
- N15 (SQ2c), **for SQ5**: the GitHub adapter must prove obligations 1–4
  (ADR-0005 decision 1) on GitHub, with N14's title and body on the first
  call. If GitHub has no structural "in no bucket yet" that `items_with_origin`
  can still see, the fallback stays in the adapter: it writes its own
  completion marker last and filters its bucket reads on it (Juval, "Where the
  work lands"). The invariant and its owner do not change.

- N16 (SQ3): `provider = "fake"` is `squadra.fake_board.JsonFileBoard`, one
  JSON file at `<FLEET_HOME>/.squadra/fake-board.json`. No config key: the
  file goes wherever `FLEET_HOME` goes, beside the `squadra.toml` that names
  the provider, and `SquadraConfig` grows nothing provider-specific. Adding a
  key later is additive, so no ADR. A missing file is an empty board whose
  states are the configured ones; a file's own `states` list is what
  `validate_config` checks `[board.states]` against both ways (ADR-0004 rule
  3). A test seeds it by writing the file (format in the module docstring;
  every key optional, `state: null` is a partial item) or through the
  seeding methods (`add`, `seed_pr`, `seed_origin`, `seed_partial`,
  `arm_create_fault`). Two concurrent CLI calls: every write is one
  read-modify-write under an exclusive `flock` on a sidecar `.lock`, saved
  by temp file and `os.replace`; reads take no lock and see one whole
  version. The lock keeps the file whole, not the verbs atomic: two
  concurrent `queue_increment` calls with one new Origin can both create,
  and every later call then raises `DuplicateOriginError`, loud, as on any
  provider without a compare-and-set (cf. N10). POSIX only (`fcntl`), as the
  fleet already is. A malformed file raises `BoardValidationError` naming it.
- N17 (SQ3): the fake's `create_increment` is k = 3 + len(predecessors)
  separate locked writes: `create` (Origin, title, body, in no bucket),
  `parent`, one per predecessor, `commit` (QUEUED). Finishing a partial item
  writes only what is missing, then commits. `fail_create_after_step: j` in
  the file is a one-shot fault (so it crosses processes, for
  design-to-board's F tests): the next create stops after write j and raises
  `InjectedCrashError` (exit 1 in SQ4: a provider failure); j > k is refused
  before any write. Juval's tests 1–5 run for every j < k
  (`tests/contract/test_crash_safe_create_contract.py`, and test 1's tick
  half end to end through `squadra tick --dry-run` on `provider = "fake"`
  under both scopes). One case does not hold for every j, by design: after a
  crash at j = 1 nothing on the board names a parent, so a different-parent
  retry finishes the item under the new parent instead of being refused
  (N14: the parent is compared only once set). Test 4 runs for j ≥ 2, and a
  test pins the j = 1 behaviour. j = k (the commit lands, the response is
  lost) is a plain A3 retry and returns the item. The fake is also the third
  shape of the `board` and `fake_board` contract fixtures; tests record
  state writes through `tests.helpers.board_fakes.RecordingFileBoard`, so
  the production class keeps no recording.
- N18 (SQ4): `origins` needs the partial items `increments_by_origin` leaves
  out, and ADR-0005 lets nothing but `IncrementBoard` read
  `items_with_origin`, so `IncrementBoard` grew one read,
  `increments_and_partial_items() -> (dict[str, Increment],
  tuple[OriginRecord, ...])`, and `increments_by_origin` now returns its
  first half. One board-wide read serves both, so an item a concurrent retry
  finishes cannot fall between two reads (shown in neither) and a GitHub or
  ADO read is not paid twice. Additive: the three verbs, their signatures and
  the CLI surface are unchanged, so no ADR amendment. The stderr line reads
  `squadra board origins: item 1005 is partial, carrying origin "A:P": a
  create that did not finish; it is not in the output` (the Origin JSON-quoted,
  so an Origin with escape characters stays on one line).
- N19 (SQ4): readings of `verb-contract.md` the CLI makes, none a change to
  it. Every usage error is one prefixed line: argparse's own (missing or
  malformed flag, unknown verb), an unrecognized argument (named with the
  verb, not argparse's top-level prog) and an unreadable `--body-file`, all
  exit 2 before any board read. A message spanning lines is folded onto one.
  Exit 1 lines name the exception class (`InjectedCrashError`,
  `NotImplementedError`) since its message alone may not. The body is passed
  exactly as read, never stripped, since A3 and the partial-item finish
  compare it exactly (N14). `--help` keeps argparse's usual output and exit 0.
  claude-skills DB-D10 (PR #14) matches `verb-contract.md` on every point SQ4
  builds; no difference to raise.
- N20 (SQ5 split), **ruled by Rich, 2026-10-09: the proposal with seven
  changes, below; partial by commit marker (N15's fallback)**. Put to him
  after `/ask-juval` and `/ask-eric` (board-knowledge
  `sessions/2026-10-09-juval-github-native-state.md`,
  `sessions/2026-10-09-eric-github-native-state.md`). The ruling wins over
  the proposal everywhere SQ5a's handoff cites N20. Proposal as put:
  GitHub's native state. DB-D2 fixes only WITHDRAWN (closed,
  reason "not planned"); the rest is open, and the names are user-facing
  vocabulary in every GitHub `squadra.toml`, costly to change once a real
  board is configured. Proposal: an item's native state is its Projects v2
  `Status` option name while the issue is open, and `closed:<state_reason>`
  (`closed:completed`, `closed:not_planned`, `closed:duplicate`) once it is
  closed. Closure wins over Status, so a closed issue whose Status still names
  a queued column is never claimable. An open issue that is not on the
  project, or has an empty Status, is in no bucket: the structural absence
  obligation 2 asks for (N15), so no completion marker is needed. The default
  map then reads `withdrawn = ["closed:not_planned"]`, and `validate_config`
  checks `[board.states]` against the project's Status options plus the closed
  names, both ways (N4), so `closed:duplicate` must be mapped too.
  `set_state` writes a Status name onto an open issue, closes the issue with
  the reason for a `closed:` name, and refuses (`BoardValidationError`) a
  Status name on a closed issue rather than silently reopening it; no tick
  path requeues a closed issue.
  Ruling (Rich accepted all seven recommendations; both advisors agreed on
  closure wins in the adapter, the `closed:` prefix guard, raising on an
  unknown reason, no glossary term, and no silent reopen):
  1. **Partial by marker, not by structure** (Juval; Eric: "no bucket" was a
     splinter, history and current state under one word, and empty Status is
     a native state in disguise). A partial item is an Origin-bearing issue
     without the adapter's commit marker. The Origin goes on first (with
     title and body, N14), the marker last: the marker write is obligation
     4's commit, and nobody else writes either. Add-to-project and Status
     may land anywhere before it, each idempotent under `partial_item`.
     The marker gates Origin-bearing items only (an issue with no Origin
     maps from Status and closure, as on ADO; gating every item would be
     WSQ1's shelved form (b)); it lives outside `tag_prefix` (finalize
     clears that namespace by prefix; no exemption is added to finalize);
     it is an additive write, never a read-modify-write of the body; it is
     adapter-internal and never appears in `[board.states]`. Off the project
     or an empty Status is "in no bucket" only for a partial item; on any
     other item it is unmapped and `item_state` raises (ADR-0004 rule 3), so
     a committed increment a human takes off the project is loud, never
     reported partial and requeued. ADR-0005 is unchanged: this is the
     fallback N15 and its Consequences already name.
  2. **The closed names are squadra's constants** (Juval, over Eric's
     byte-for-byte raw reason): `closed:completed`, `closed:not_planned`,
     `closed:duplicate`, defined in the adapter and translated from the
     transport's spelling at the boundary. `validate_config` refuses any
     Status option whose name starts with `closed:`. `item_state` raises on
     a closed reason outside the set, never defaulting; if a closed issue
     can carry no reason, its name is the reserved `closed:` (Eric), mapped
     like the others. The precedence lives in one named function whose
     docstring states it, pinned by a test: a closed issue whose Status names
     a queued column is never QUEUED.
  3. **DONE closes the issue.** `set_state(DONE)` closes it as completed,
     `set_state(WITHDRAWN)` closes it as not planned (DB-D2), QUEUED and
     ACTIVE write a Status option: every `set_state` is one write. A Status
     option mapped to DONE is valid only on a closed issue: open + DONE
     raises in `item_state` (catches a reopened withdrawn issue whose Status
     the "Item closed" workflow left at Done, and a hand drag to Done).
     `set_state` into the bucket the item is already in writes nothing
     (finalize after a merged PR closed the issue). The default map puts
     `closed:duplicate` in `withdrawn`, never `done`; the scaffold comment
     says a hand close as completed counts as delivered.
  4. **"Item added to project" workflow:** tolerated only if the Status it
     sets maps to QUEUED, otherwise required off. `validate_config` checks it
     if the API exposes the workflow's setting; if not, the scaffold
     documents the requirement, the adapter reads Status back once after the
     marker write (detection, not a guarantee), and the ADR records that
     obligation 4 then holds on GitHub only by configuration.
  5. **"Item closed" workflow:** tolerated, safe under 3. The scaffold
     advises turning it off and says the project view is not authoritative
     for closed issues. N21's "harmless" holds only with 3's guard.
  6. **A closed issue is never reopened, and the tick goes on.** `set_state`
     still refuses a Status name on a closed issue (a reopen would be two
     writes). No tick path requeues a closed issue; a requeue that finds one
     reports it for that item and the tick continues, never ending on it.
  7. **Where it is written:** SQ5a writes an ADR for GitHub's native state
     (composition, closure wins, the closed names, the marker, both
     workflows). "Native state" is not a new term and stays out of
     `GLOSSARY.md` (Eric): it is defined once in the board-seam docs (the
     provider-side name `[board.states]` maps from; on GitHub computed, not
     stored), GitHub's rule in the adapter's docs, and a comment beside the
     default GitHub map in the scaffold. Eric's optional reason under
     Withdrawn's _Avoid_ "closed" ("a provider's word; on GitHub a closed
     issue can be done or withdrawn") is SQ5a's call. In adapter code,
     `completed` names only GitHub's reason, never delivery (N13).
  Changes to the SQ5a handoff: the reads recognise partial items, so SQ5a
  fixes how the Origin and the marker are encoded and reads both
  (`items_in_state` leaves partial items out, `item_state` raises on one);
  SQ5b writes them. `validate_config` gains the `closed:` prefix guard and,
  if the API allows, the workflow check (4). `item_state` raises on an
  unknown reason, open + DONE, and a non-partial item off the project or
  with an empty Status. `set_state` follows 3 and 6, and the tick reports a
  refused requeue per item: a tick change, in SQ5a's scope with the tick's
  writes (the existing cut line moves both to SQ5b). SQ5a writes the ADR,
  the scaffold comment and the native-state definition (7). The handoff's
  N20 unit tests become: closed beats Status; partial vs committed, each
  off the project and with an empty Status; `closed:duplicate` unmapped and
  a `closed:`-prefixed Status option each fail `validate_config`; an
  unknown reason and open + DONE raise; a Status write on a closed issue
  refuses; a same-bucket `set_state` writes nothing; plus a contract case:
  an ACTIVE item closed between ticks with each reason is neither reopened
  nor ends the next tick, and is reported. N21 gains four facts to verify:
  every `state_reason` value the transport returns and whether one can be
  null; whether the API exposes the project workflows' settings; whether a
  merged PR's closing reference closes its issue; whether add-to-project
  can set Status in one call. SQ5b gains Juval's interloper test (after each
  write j < k an outside actor adds the item to the project and sets every
  QUEUED-mapped Status: `items_in_state(QUEUED)` leaves it out,
  `items_with_origin` returns it with `lifecycle` `None`, `item_state`
  raises) and Eric's cleared-Status test (a committed ACTIVE item with its
  Status cleared, or taken off the project, raises and is not requeued).
- N21 (SQ5 split): GitHub facts each unit verifies before relying on them,
  none checked by the split session: the sub-issue and issue-dependency
  ("blocked by") APIs and whether `gh api` reaches both (SQ5a reads them,
  SQ5b writes them); the project's built-in workflows, "Item added to project"
  (sets Status on add, which would make the add the commit write: SQ5b orders
  add-to-project after every link, so either way it comes last, but it must
  say which write commits) and "Item closed" (sets Status to Done, harmless
  under N20's closure-wins rule); and any conditional write for N10 (SQ5c).
  **Verified by SQ5a, 2026-10-09** (GraphQL introspection and live reads with
  `gh api`, account rinman24):
  - Sub-issue parent (`Issue.parent`) and "blocked by" (`Issue.blockedBy`,
    also `blocking`, `subIssues`) are both readable through `gh api graphql`.
    `item_links` uses them, and a live read of `rinman24/squadra-sandbox#1`
    returned no parent and no predecessors.
  - `stateReason` (`IssueStateReason`) is nullable. Its values are
    `COMPLETED`, `NOT_PLANNED`, `DUPLICATE` and `REOPENED`; `closeIssue`
    accepts `COMPLETED`, `NOT_PLANNED` and `DUPLICATE` (`duplicateIssueId`
    with the last). A closed issue with a null reason reads as `closed:`, and
    `REOPENED` on a closed issue raises as unknown.
  - Project workflows (`ProjectV2.workflows`) expose only `name`, `enabled`
    and `number`, never the Status a workflow sets. So `validate_config`
    cannot check "Item added to project" (N20 ruling 4's fallback holds, as
    ADR-0006 records).
  - The sandbox project has six workflows, all enabled: "Item added to
    project", "Item closed", "Auto-close issue" (closes an issue whose Status
    becomes Done), "Auto-add sub-issues to project", "Pull request linked to
    issue" and "Pull request merged". Two of these were new to the split:
    - "Auto-close issue" is harmless: a Done Status on an open issue raises
      until it closes, and a close is what DONE means.
    - "Auto-add sub-issues to project" matters to SQ5b. Linking the parent
      can add the child to the project (and "Item added" then sets its
      Status) before the marker. It is tolerated only because a partial item
      is in no bucket whatever its Status.
  - `addProjectV2ItemById` takes only `projectId` and `contentId`, so it
    cannot set Status in the same call. Status is a separate
    `updateProjectV2ItemFieldValue`.
  - Not verified live: whether a merged PR's closing reference closes its
    issue. GitHub documents that it does, as completed, but only when the PR
    merges into the repository's default branch. With `base_branch` as the
    default, finalize then finds the item already DONE and writes nothing
    (ADR-0006 decision 3). A non-default `base_branch` leaves the close to
    finalize's `set_state(DONE)`.
- N22 (SQ5a): **transport is the `gh` CLI**: `gh api` for REST,
  `gh api graphql` for GraphQL, injected as `run` the way ADO takes `az`. Auth
  is `gh`'s own (keyring or `GH_TOKEN`), so no token reaches argv. Strings go
  as `-f` and integers as `-F`. Every GraphQL operation is named
  (`SquadraProject`, `SquadraProjectItems`, `SquadraIssue`,
  `SquadraCloseIssue`, `SquadraSetStatus`), which lets
  `tests/helpers/github_stub.py`'s in-memory GitHub dispatch on the name. That
  stub is the `board` fixture's fourth shape (`gh`), with pages of two to
  exercise pagination; `fake_board` and the increment suites stay three-shaped
  until SQ5b. GraphQL serves the reads, because Status and sub-issue/blocked-by
  links are GraphQL-only or GraphQL-first; REST serves labels, comments and
  PRs.
- N23 (SQ5a): choices inside N20's ruling, recorded in ADR-0006.
  - **Encoding.** The Origin is the GitHub fake's hidden body marker, now
    `squadra.github_board.with_origin_marker` / `split_origin_marker` (the
    fake imports them). A malformed marker raises rather than reading as "no
    Origin". The commit marker is the label `squadra:committed`.
  - **Partial wins over closure too.** A closed partial item is still
    partial, so obligation 2 has no exception.
  - **`validate_config` additions.** It also refuses a closed name in
    queued/active and a map without `closed:completed` in done and
    `closed:not_planned` in withdrawn: the two closes `set_state` makes, so
    WITHDRAWN can never land as "done".
  - **`set_state` refusals.** It refuses a close that would change a closed
    issue's reason, and any write onto a partial item.
  - **Listing scope.** `items_in_state` lists the project's unarchived items
    that are issues of `[board.github].repository`. `item_links` refuses
    links into another repository and more than 100 blockers.
  - **Scaffold default** (`squadra init --provider github`):
    `done = ["closed:completed", "Done"]`,
    `withdrawn = ["closed:not_planned", "closed:duplicate", "closed:"]`.
    `closed:` goes to withdrawn on purpose: a reasonless close is not taken
    as delivery.
  - **For SQ5b.** GitHub's web editor saves bodies with `\r\n`, so the body
    before the marker may not equal the request's byte for byte when SQ5b
    checks a partial item agrees with its request. The writes (close, Status,
    labels, comments) ran only against the stub in SQ5a; SQ5b runs them once
    on the sandbox.
- N24 (SQ5b): GitHub's create and Origin listing, inside ADR-0005 and ADR-0006.
  - **Write endpoints, verified 2026-10-27 by GraphQL introspection** (`gh api
    graphql`, read-only): `addSubIssue(issueId: <parent>, subIssueId: <child>)`
    (payload `subIssue`), `addBlockedBy(issueId: <blocked>, blockingIssueId)`
    (payload `issue`), `addProjectV2ItemById(projectId, contentId)` (payload
    `item { id }`). The issue itself is created by REST `POST
    repos/{repo}/issues` (title, body; returns `number`, `node_id`). The links
    take node ids, so each linked issue is fetched once for its id. **Not yet
    verified live** (they need writes; SQ5c's sandbox run): that the labels POST
    creates a missing `squadra:committed` label, that re-adding an issue to the
    project returns its existing item, and that `addSubIssue` refuses a child
    that already has a parent (the adapter never asks it to).
  - **k = 5 + n** (`squadra.github_board.create_step_count`): create (Origin,
    title, body), parent, one "blocked by" per predecessor, add to project,
    first queued Status, `squadra:committed` (the commit). Finishing a partial
    item makes only the missing writes: no parent write if one is set, only
    the absent predecessors, no project add if on the project, no Status write
    if its Status already maps to QUEUED; the commit always. A closed partial
    item is refused (`BoardValidationError`) before any write, since finishing
    it would need a reopen. A `partial_item` that is not a partial item
    carrying the request's Origin raises `ValueError` (N14's guard).
  - **Read-back** (ADR-0006 decision 7): after the commit, `item_state` once.
    Anything but QUEUED, or a refusal, raises `BoardValidationError` naming the
    "Item added to project" workflow. The issue stays committed; detection, not
    a guarantee.
  - **`items_with_origin` enumerates by GraphQL `repository.issues`** (open and
    closed, oldest first, pages of 100) and keeps the issues whose body carries
    the marker. Not search: the search index lags, so a just-created partial
    item could be missed and its retry would create a duplicate (obligation 3).
    Cost is one page per 100 issues of the repository per call. A committed
    Origin-bearing issue with no bucket (Status cleared, off the project, open
    with a done Status) makes the whole listing raise rather than read as
    partial, so a retry never "finishes" (requeues) it (Eric's cleared-Status
    test).
  - **`\r\n`** (N23): `split_origin_marker` turns `\r\n` into `\n` and
    drops whitespace after the marker before it reads the body. A web-edited
    body still carries its marker and still equals the body it was queued
    with. Consequence: a request body that itself contains `\r\n` reads back
    with `\n`, so its retry is refused as "body differs" (loud, not wrong).
  - **Tests.** The `increment` suite runs on four shapes (`gh` is now a
    `fake_board` shape, with `seed_origin` / `seed_partial` on
    `StubbedGitHubBoard`; the stub holds the suites' parents 200, 300, 999 off
    the project, since a parent must exist). The crash-safe suite runs on
    `file` and `gh`, each for every j < its own k, through a stub-wide one-shot
    fault (`InMemoryGitHub.arm_fault`, raising the fake's
    `InjectedCrashError`); "a fault past the last write is refused" stays
    file-only, being the fake's arming API (N17). GitHub only: Juval's
    interloper test (after each j < k, an outsider puts the issue on the
    project in each queued column: no bucket, `lifecycle` `None`, `item_state`
    raises, the retry still finishes it), finishing rewrites nothing already
    there, Eric's cleared-Status test, the read-back, a web-edited body.
    `withdraw_increment` runs end to end through `IncrementBoard` on `gh` in
    the increment suite (closes as not planned).
  - **Cut** (the handoff's cut line): the tick's refused-requeue report and the
    live sandbox run, to SQ5c. **Open question for SQ5c**, found while
    scoping the tick change: under closure wins an ACTIVE issue closed between
    ticks reads DONE (`closed:completed`) or WITHDRAWN at the next gather, so
    the next tick never requeues it. `_retry` and the launch rollback meet a
    closed issue only when it closes within a tick, between the gather and the
    write. The contract case as N20 words it ("closed between ticks ... is
    reported") therefore needs a reporter for a fleet-claimed item that left
    ACTIVE by closure: a WITHDRAWN one is not gathered at all, and a DONE one
    goes to finalize. Settle what "reported" means there (and whether its
    sandbox is torn down) before building.
- N25 (SQ5c): **N24's open question, settled in part.** Within a tick (the
  issue closes between the gather and the write), GitHub's `set_state` raises
  `squadra.board.StateWriteRefusedError`, a provider-neutral
  `BoardValidationError` subclass; the supervisor catches only it, at the
  requeue (`_retry`), the launch rollback and the claim's own state write
  (`_set_state_or_report`), logs `<what> refused for #N: …` for that item and
  goes on. A refused requeue posts no `Reaped`, a refused rollback no
  `RolledBack`, a refused claim launches nothing and leaves its fresh worktree.
  Contract tests: `tests/contract/test_refused_requeue_contract.py`, the three
  paths × four close reasons on the `gh` shape, each with a second item the
  same tick still claims. **Between ticks** the case N20 words does not reach
  the requeue: closed as completed reads DONE (fleet-claimed, no PR:
  `awaiting-pr`, as on ADO after a hand drag to Done), and the other reasons
  read WITHDRAWN, which the tick does not gather (N3), so the sandbox, the
  claimed label and `status.json` leak unreported. Put to Juval (board-knowledge
  `sessions/2026-10-27-juval-withdrawn-in-flight-release.md`): option A without
  board-state writes. The engine releases a fleet-claimed WITHDRAWN item at
  guard step 0 (new state and action, names by Eric), the gather adds the
  WITHDRAWN bucket filtered on the claimed tag, the release tears down,
  archives, parks the status, posts one comment and drops `claimed` last (its
  commit); a hand-DONE item stays `awaiting-pr` but its running sandbox is
  stopped (`StopContainer`); a per-gather memo of the project listing if the
  GraphQL budget is unknown. It amends ADR-0004 decision 1, N3 and N10 and
  replaces N20's contract-case wording, so it waits for Rich's Choice (SQ5d).
- N26 (SQ5c): **live run on `rinman24/squadra-sandbox` + user project #1,
  2026-10-27** (scaffold's default map, `claim_scope = "parents"`, parent #1).
  `validate_config` passed. `squadra board queue` made issue #8: Origin body,
  sub-issue of #1, on the project with Status `Todo`, `squadra:committed`;
  the read-back saw QUEUED. Then `set_state(ACTIVE)` (Status → In Progress),
  `add_tag`, a `Claimed` comment (Markdown), `remove_tag` twice (the second a
  no-op), `set_state(QUEUED)`, `squadra board withdraw` (closed as not
  planned), and `set_state(QUEUED)` on the closed issue raised
  `StateWriteRefusedError` with nothing written. N24's three facts:
  - the labels POST creates a missing label: shown with `fleet:claimed`
    (absent before); `squadra:committed` already existed, made by the
    design-to-board run's issues #3–#7 earlier that day;
  - re-adding an issue to the project returns its existing item (same
    `PVTI_…` id);
  - `addSubIssue` on a child with a parent and no `replaceParent` is refused
    (`VALIDATION`: "Sub issue may only have one parent"), the parent unchanged.
  Workflows: "Item closed" set #8's Status to `Done` on close, and #8 still
  read WITHDRAWN (closure wins, ADR-0006 decision 1). "Item added to project"
  and "Auto-add sub-issues to project" could not be told apart from the
  adapter's own writes: the create writes the queued Status itself, #8 has one
  project item, and parent #1 is off the project. #8 is left closed.

- N27 (SQ5d): **relinquishing a claim on an increment withdrawn in flight**,
  built per Rich's N25 Choice (board-knowledge
  `sessions/2026-10-27-juval-withdrawn-in-flight-release.md`). Eric named it
  (`sessions/2026-10-27-eric-withdrawn-in-flight-names.md`, Choice blank for
  Rich): "release" clashes with shipping, so the state is
  `withdrawn-in-flight` (`State.WITHDRAWN_IN_FLIGHT`), the action
  `RelinquishClaim`, the orchestrator `_relinquish`, the comment event
  `Relinquished(attempt, branch)`, the park `withdrawn`; GLOSSARY gains
  Relinquish (_Avoid_: Release) and a sentence under Attempt. ADR-0004
  decision 1 and its Consequences are amended, with N3 and N10.
  - Engine: guard step 0 above the tag guards; `_classify_done` stops a
    running sandbox on a fleet-claimed DONE item with no completed PR
    (`awaiting-pr` + `StopContainer`; `_build_facts` now inspects the sandbox
    for DONE + claimed, and reads the egress log, manifest and commits for
    in-flight items only).
  - `_relinquish` archives the worktree only if its directory exists, so a
    tick that ends after the archive does not raise on the redo.
  - Q3 (the memo): ticks run every 180 s and a real project's size is
    unknown, so per the Choice the memo is in. `GhApiGitHub` memoizes the
    project listing until its own next write; a gather lists the project
    once, not four times. The whole suite passed with it, so no test relied
    on a fresh listing from one instance without a write (Juval's check).
  - Eric found `MANIFEST_PARKED_STATES` aliased `status.PARKED_STATES`, so
    adding `withdrawn` would have let an agent's `outcome.json` declare it and
    get a PR. The manifest now has its own tuple with the four values it had.
    **For Rich:** Eric also says `failed` is a fleet-only park an agent can
    declare today (it then gets the clean handoff); removing it from the
    manifest's list narrows agent behaviour, so it was not done unruled.
  - Contract tests (`tests/contract/test_withdrawn_in_flight_contract.py`):
    `closed_between_ticks` on `gh` for not planned, duplicate and no reason,
    and on the ADO-shaped fake with `Removed` mapped (two ticks: no lifecycle
    write, sandbox torn down, worktree archived, fleet tags gone but a
    non-fleet label kept, one comment, status kept with its attempt, logged
    `withdrawn-in-flight`, then absent with no writes); the completed variant
    (`awaiting-pr`, sandbox stopped, then finalized once the PR merges); the
    N10 variant. Engine: the guard-order test over `failed`,
    `needs-decision` and parked facts. These replace N20's contract-case
    wording ("closed between ticks … is reported").
  - Seen while testing: a fleet-claimed DONE item that also carries
    `needs-decision` is `parked-decision` (guard 1 outranks the done bucket),
    so its sandbox is not stopped by the new rule. `_park_needs_decision`
    already tore it down; not changed.

- N28 (S7, claude-skills DB7): **design-to-board's acceptance run (DB5,
  claude-skills session S5, 2026-10-27) against N23, N24 and N26.** squadra
  `34a2234` (SQ5b) installed as a uv tool, on `rinman24/squadra-sandbox` +
  project #1, `claim_scope = "parents"`, `--parent 1`. It ran before SQ5c's
  live run, so the adapter's first live writes were DB5's create path, not
  N26's (N26 already saw the `squadra:committed` label DB5 made).
  - Five `squadra board queue` calls (#3; #4 blocked by #3; #5 blocked by #4;
    #6 blocked by #3; #7 blocked by #6), each making all 5 + n writes (N24),
    and two `squadra board withdraw` calls (#4, #5: closed as not planned)
    worked. Each read-back saw QUEUED (Status `Todo`). DB5 credits `Todo` to
    the "Item added to project" workflow. Per N26 the create writes the
    queued Status itself, so the two cannot be told apart.
  - The labels POST created the missing `squadra:committed` on #3's commit
    write (N24's first fact, for that label; N26 showed it with
    `fleet:claimed`).
  - DB5 left two of N24's facts unverified: re-adding an issue to the project
    and `addSubIssue` refusing a parented child. N26 verified both later the
    same day, so none of N24's facts is still open.
  - "Item closed" set #4's and #5's Status to `Done`. They still read
    WITHDRAWN (closure wins), and claude-skills DB8 turns the workflow off.
  - Re-checked by S7 on `main` `e4083e6`, against a temp `FLEET_HOME` holding
    a copy of the sandbox's `squadra.toml`: `tick --dry-run` →
    `inflight=[] claimable=[3] states={3: 'claimable', 6: 'blocked', 7:
    'blocked'}`, the same as DB5's acceptance line.

- N29 (S7, claude-skills DB7): **DB5's three squadra findings, ruled by Rich
  after Juval** (board-knowledge
  `sessions/2026-10-27-juval-squadra-init-preflight-findings.md`). Each was
  reproduced on `main` `e4083e6` in a temp `FLEET_HOME` holding a copy of the
  sandbox's `squadra.toml`.
  - (i) **Fixed (SQ6).** Without `--provider`, the check built the ADO
    adapter and failed on an ADO project's Issue states (`Doing`/`Done`/`To
    Do`). argparse put `ado` at the flag layer, so the env and toml layers
    were never reached. After SQ6 the same command reads `config OK`.
  - (ii) **Dropped, no row.** The finding's "rewrites" was wrong: the two
    templates are written only when absent and are skipped otherwise unless
    `--force`. That matches the README's `init [--check]` (scaffold, then
    validate), and the templates are inert until a consumer wires them in.
  - (iii) **SQ7.** Still logged on `main`. Juval: the log line is accurate;
    the defect is that host-side git auth is ADO-shaped and the probe and the
    claim's fetch auth differently (confirmed: `worktree.py:107` uses
    `host_git_argv` with no credential helper). His blocking question is the
    origin form and `AZURE_DEVOPS_EXT_PAT` on the host of the first live
    GitHub tick. Probe run alone on Rich's Mac, against
    `~/Code/squadra-sandbox` (`remote_auth_ok(target_remote_url(...))`, one
    read-only `ls-remote`): SSH origin (`git@github.com`), the variable
    unset, `True`. So SQ7 is latent there, not blocking. Over an HTTPS
    origin to the private sandbox it would very likely fail every tick that
    has claim work and tell the operator to rotate an ADO Key Vault secret
    (code reading, not run).
  - **DB-D12's `scope` verb is not built.** `verb-contract.md` on `main`
    `e4083e6` has no `scope`. It is SQ5e (todo, ahead of SQ5f), as SQ5d
    recorded, so S7 added no row. claude-skills DB10/S8's gate is SQ5e's
    merge on `main`.
- N30 (SQ5e, claude-skills DB-D12): **`squadra board scope --parent ID`
  built as ruled.** Juval's Blocking question 1 held on `main` `500d42a`:
  `queue_increment`, `withdraw_increment` and `as_increment` (which sets
  `Increment.in_claim_scope`) all called `engines.parent_in_claim_scope` on
  the same `[board]` scope, so no unification was needed. Readings the
  build made, none a change to the ruling:
  - `IncrementBoard._in_scope` became the public
    `parent_in_claim_scope(parent: int | None) -> bool` (Juval's name), and
    both writes' refusals call it; `as_increment` still calls the `engines`
    function directly, since the tick shares it. The CLI calls only the
    method, so it stays a Client. Additive (a new read, the three verbs and
    their signatures unchanged), so no ADR-0005 amendment, as in N18.
  - The read reads nothing from the board. The board is touched only by
    `validate_config()`, which runs first as for every verb, so a mis-mapped
    board is exit 2 before an answer, and an unreachable provider is exit 1.
  - `scope` never exits 3: an out-of-scope parent is the answer `false`,
    not a refusal. The contract's exit-code line says so.
  - Tests: Juval's agreement test in `tests/test_cli_board.py` (scope ∈
    {whole-board, parents [1]} × parent ∈ {1, 2}; `scope` says in scope
    exactly when `queue` is not refused for scope, and the board file is
    byte-identical after `scope`), checked by mutation (a `scope` that always
    says `true` fails `parents-1-out`); a contract test on all four board
    shapes tying the read, `queue`'s refusal and `Increment.in_claim_scope`
    together; `scope`'s usage, config, validation and provider exits.
  - SQ5f must keep the three on one predicate when `in_claim_scope` moves
    to the adapter; both new tests are its guard.

- N31 (SQ8, claude-skills DB-D13): **partial items as data: Juval's shape
  and Eric's names, ruled by Rich 2026-10-27 (all four taken; see the last
  bullets).** Consulted blind on the
  handoff's three options (board-knowledge
  `sessions/2026-10-27-juval-sq8-partial-items-shape.md` and
  `sessions/2026-10-27-eric-sq8-partial-items-names.md`; both Choice
  sections blank, uncommitted there). The cut line was taken: no build.
  - Juval: the handoff's design point is false. N14 refuses only on a
    predecessor the partial item carries that the request leaves out, and a
    predecessor not yet on the board gets a new id, which no partial item
    can carry, so leaving it out cannot change the verdict (assumes a board
    never reuses an item id; to be written into `verb-contract.md`). So the
    request names predecessors by Origin and squadra maps them to ids from
    the same single read (an Increment's or a partial item's id; an absent
    Origin drops out). All of N14 stays in squadra. Rejected: the listing
    (hands N14, a provider-shaped rule, to the caller), the middle way (splits
    one rule across two repos by field), one question per row (N reads).
  - Proposed: one batched read, `squadra board partial-items
    --requests-file PATH|-`. Input: a JSON list of `{origin, parent,
    predecessor_origins, title, body}`; `[]` is valid; anything else, or an
    Origin twice, is exit 2. Output: `{"partial_items": [{item_id, origin,
    queue, disagrees_on, refusal}, ...]}`, every partial item on the board,
    sorted by item id, never filtered. `queue` is `"finishes"`, `"refuses"`
    or `null` (no request names it); `refusal` is byte for byte the
    `QueueRefusedError` message `queue` would raise; `disagrees_on` ⊆
    `parent | predecessors | title | body`. It answers only N14: an
    Increment, an out-of-scope parent or a withdrawn Origin gets no entry.
    Exits 0 for any verdicts, 2 usage/config, 1 provider, and 3 only for a
    board-level `DuplicateOriginError` (as `origins`), the one departure
    from the handoff's 0/2/1. `validate_config()` first; never writes.
  - Engine: `check_queue_finishes` becomes a wrapper over
    `refusal_to_finish(existing, request) -> str | None`, built from
    `partial_item_disagreements(...) -> tuple[tuple[RequestField, str], ...]`
    (today's four checks, order and message bytes unchanged), so `queue` and
    the read share one predicate as SQ5e's scope does. `item_ids_carrying`
    maps predecessor Origins (named so the drop of absent ones is visible;
    sound only for N14's subset check). Domain: `ProposedRequest`,
    `PartialItemReport` (stores `requested` and `refusal`, derives `queue`).
    `IncrementBoard.partial_items(requests)`, so only `IncrementBoard` reads
    `items_with_origin`; ADR-0005 gets a note that squadra now maps
    predecessor Origins to ids for this read.
  - Eric: `QueuePlan` rejected ("plan" has four meanings across the seam,
    DB-D7's `Plan` among them); `differs` → `disagrees_on`; `queue` values
    in one subject and tense; no helper starting "finish" or "resolve".
    Partial item enters `GLOSSARY.md` as Published Language, reversing his
    October exclusion (N13); his entry text is in the session file.
  - Juval's blocking question (does design-to-board ever name a predecessor
    by id?) answered from claude-skills DB-D4 and DB-D7: no, steps name
    predecessor Origins and a missing one fails loudly, so
    `predecessor_origins` alone.
  - Window left open: `origins` and `partial-items` are two reads. Juval:
    it cannot recreate the loop (that needs a persistent disagreement, which
    the one read sees); a retry finishing between them costs at most one
    exit 3, and the next run settles. A read-then-read window, kin to N10's
    read-then-write one.
  - **Rich's ruling, 2026-10-27** (both session files' Choice): (1) Juval's
    shape over the listing and the middle way; (2) exit 3 on a board-level
    duplicate Origin, yes; (3) Juval's build spec with all of Eric's names
    (the merged spec is in `handoffs/SQ8b-build-partial-items.md`); (4)
    partial item into `GLOSSARY.md` and `GLOSSARY-SETTLED.md`, done in this
    PR (rejected: Incomplete item, Partial increment). This reverses N13's
    "partial stays out of the glossary": a planner now consumes partial
    items through a contracted read, so the term is Published Language.
  - Later, not SQ8 (Juval): `IncrementBoard` goes to six operations; once
    DB11 uses this read, consider dropping the partial half of
    `increments_and_partial_items` and `origins`' stderr line.

- N32 (SQ8b, claude-skills DB-D13): **`squadra board partial-items
  --requests-file PATH|-` built as ruled (N31).** Readings the build made,
  none a change to the ruling:
  - `RequestField` lives in `domain.py` (engines imports domain, so
    `PartialItemReport` could not import it from engines) and engines
    imports it. `check_queue_finishes` is a wrapper over `refusal_to_finish`,
    built from `partial_item_disagreements`; its message bytes are unchanged
    (the SQ2c refusal tests pass untouched, and a unit test asserts
    `str(exc) == refusal_to_finish(...)`).
  - Duplicate requests: the CLI refuses them (exit 2, before any board
    read), and `IncrementBoard.partial_items` raises `ValueError` too, so a
    library caller cannot get a silently last-wins answer.
  - `_run_board_verb` lost its `verb` parameter (it is `args.verb`) to stay
    within ruff's five-argument limit once the parsed requests were threaded
    through; `_read_body` became `_read_input`, shared by `--body-file` and
    `--requests-file`.
  - The agreement test's row R has two predecessors, P (an Increment) and
    OTHER (a partial item), not P alone. With P alone the "predecessor
    Origin only another partial item carries" plan cannot change a verdict,
    so a read that failed to map it would pass. With OTHER on R, the `agree`
    plan refuses at the last link unless OTHER's Origin maps to its id, and
    an `other-left-out` plan is added. Seven plans × every
    `fail_create_after_step` j < k (k = 5) on the fake file through the CLI,
    and seven plans × four stops (`seed_partial`) × four board shapes in the
    contract suite. The parent-differs plan finishes before the parent link
    and refuses after, on every shape.
  - Mutation check (as SQ5e): a read that ignores the parent once set, one
    that maps only Increments' Origins, and one that applies A3's set
    equality to predecessors each fail the agreement tests on all four
    shapes. A read that maps an absent Origin to a made-up id passes, and
    must: an id no item carries can only add to the requested set, which
    N14's subset check never refuses on. That is Juval's soundness argument,
    so it is an equivalent mutant, not a gap.
  - Found, not fixed (out of scope): `queue --body-file` reads with
    `Path.read_text`, whose universal newlines turn `\r\n` into `\n`, so a
    CRLF body is not passed "exactly as read" (N19). `partial-items` is not
    affected (JSON escapes a CR inside a string), but a planner comparing
    its own CRLF body with what `queue` stored would see A3 or N14 refuse.
    For Rich: a one-line fix (`newline=""`) plus a test, in its own unit.
    Fixed in SQ9 (N33).
- N33 (SQ9): **`--body-file` is read exactly.** `cli._read_input` decodes
  the file's bytes as UTF-8 instead of `Path.read_text`, whose universal
  newlines folded `\r\n` to `\n` (`read_text(newline=...)` needs Python
  3.13; squadra supports 3.11). Stdin (`-`) already kept `\r\n`, checked
  through a real subprocess. A body file that is not UTF-8 now exits 2 with
  one `cannot read --body-file` line, as N19 asks of an unreadable file,
  instead of an uncaught `UnicodeDecodeError`. Tests: a CRLF body file is
  stored byte for byte and an identical retry still matches (A3); a CRLF
  body on stdin; the non-UTF-8 exit. The file and UTF-8 tests fail on the
  old read. No contract change: `verb-contract.md` already says the body is
  passed exactly. Shipped with the SQ5f handoff refresh (five verbs, N32's
  per-board id assumption, SQ8b's guard tests).
- N34 (SQ5f): **adapter-owned claim scope built; `[[boards]]` cut to SQ5g
  with a question for Rich.**
  - `BoardAccess.in_claim_scope(item_id) -> bool` (WSQ1 Answer item 5). Each
    adapter (`AzCliAdo`, `GhApiGitHub`, `JsonFileBoard`) takes
    `claim_scope` and `parent_scope_ids` as required keyword arguments, no
    default (a default would be a silent broadening), and `build_board`
    passes `[board]`'s. `_queued_gates` asks the adapter and no longer takes
    the config; it still reads `item_links` for the predecessors of an
    in-scope item. Cost: under `"parents"` an in-scope queued candidate now
    has two link reads (scope, then predecessors); under `"whole-board"` the
    adapter reads nothing for scope, so the count is unchanged. Not memoized:
    no test or tick relies on it, and GitHub's project memo (N27) is a
    separate listing.
  - One predicate: `parent_in_claim_scope` moved from `engines` to
    `config`, beside `ClaimScope`, and `engines` re-exports the same function
    object (a unit test asserts `is`). Reason: the adapters are Access, and
    Access calling up into an Engine breaks the closed layering. The
    adapters call `config.item_in_claim_scope(read_parent, …)`, which reads
    the parent only under `"parents"` and then calls the predicate.
    `IncrementBoard` keeps its own `(claim_scope, parent_scope_ids)`
    arguments: SQ5e's guard test runs one board object under two
    `IncrementBoard` scopes, so `IncrementBoard` cannot read the scope from
    the adapter without changing that test. `_cmd_board` and `build_board`
    take both from one `SquadraConfig`.
  - Tests: the four named guard tests pass with their files unchanged. New:
    the adapter's `in_claim_scope` agrees with `parent_in_claim_scope` and
    the reported `Increment.in_claim_scope` on all four shapes × both scopes
    × parent ∈ {in, out, none}, checked by mutation (a file adapter that
    always says in scope fails); `item_in_claim_scope` reads the parent only
    under `"parents"`. Test fakes default to `"whole-board"`, as
    `make_config` does; two tests that inject a pre-seeded `FakeBoard` past
    `build_board` now scope it from their config (`FakeBoard.set_claim_scope`),
    as the registry would.
  - `TickSeams.ado` is `TickSeams.board` (every `seams.ado` in `supervisor.py`
    and the tests). `pat_ok`, `_ado_pat_ok` and `_dry_run_pat_ok` are
    unchanged (SQ7's).
  - **For Rich: the `[[boards]]` shape (cut to SQ5g).** Two facts settle
    most of it. First, every local artifact of the tick is keyed by the bare
    item id: `fleet_root/<id>/` (status, claimed-at marker, archive), the
    sandbox project `squadra-increment-<id>`, and the branch template
    `feat/increment-{id}-{slug}`. ADO item 105 and GitHub issue 105 would
    share all of them, so several boards in one instance is not a config
    shape: it means namespacing every artifact by board. Second, design-to-board
    never reads `squadra.toml` (DB-D5), so it cannot discover board names; a
    selector would have to come from its own caller. The options:
    - **(A) One squadra instance per board (recommended).** Keep the single
      `[board]` table. A second board is a second `FLEET_HOME` with its own
      `squadra.toml`, `fleet_root` and `tag_prefix` (WSQ1 Choice 4: fleets
      split by board, name each fleet and derive its prefix). The rule "the
      scope check fires wherever a board is added" holds already: adding a
      board means adding a `squadra.toml`, whose `claim_scope` is required.
      The contract stays per board (2026-10-09 session) with no selector, and
      N32's id assumption never crosses boards. No CLI change. SQ5g closes in
      the ledger, with WSQ1 Choice 3 recorded as answered by (A). One
      residue: two fleets delivering into one repository could push the same
      branch name for equal item ids and equal slugs; the branch template is
      per `squadra.toml`, so give each fleet its own prefix if that ever
      happens.
    - **(B) `[[boards]]` in one instance.** Each entry has a `name`,
      provider, states, scope and provider table. Every `squadra board` verb
      takes `--board NAME` (required when there is more than one entry): a
      verb-contract change, and design-to-board grows a matching argument.
      The tick iterates boards, and status, markers, archives, sandbox
      projects, worktrees and branches gain the board name, with `cap`
      shared or per board to decide. Roughly a unit for the config and verbs
      and another for the tick.
    Asked of Rich in the SQ5f report. He asked for Juval's and Eric's read
    before ruling: SQ5f2 (`handoffs/SQ5f2-consult-boards.md`).
  - **SQ5f2: Juval's and Eric's answers (2026-10-28), for Rich's ruling.**
    Juval was asked blind: the two facts, the ruled constraints and both
    options, without (A)'s "(recommended)" or its "SQ5g closes in the
    ledger" line. Eric was then given Juval's answer and the glossary.
    Session files in board-knowledge, Choice blank for Rich:
    `sessions/2026-10-28-juval-boards-instance-shape.md` and
    `sessions/2026-10-28-eric-fleet-name-boards.md`.
    - **Juval disagrees with N34's recommendation.** He takes (A) but not
      as a ledger-only close: (A′), one fleet per repository, named, with
      every host-global name derived from the name, built now. His reason is
      that N34's "one residue" (equal branch names) is the mildest of four
      collisions when two fleets share a host, and the other three are on
      the path Rich plans (one VM, several repositories). Each was checked
      in the code in this session:
      - `install-units` writes fixed `squadra.service` / `squadra.timer`
        (`units.py:30`), so a second fleet's install overwrites the first's
        `FLEET_HOME` and the first stops ticking, unreported.
      - The compose project `squadra-increment-<id>` (`supervisor.py:578`)
        is torn down with `compose down -v` (`sandbox.py:173–176`), so
        fleet A's finalize or reap of its item 105 removes fleet B's
        running item 105 and its volumes, and A's `inspect` reads B's
        container as liveness for A's 105.
      - Every fleet's `tag_prefix` defaults to `fleet:`.
      He also found an unchecked invariant: the GitHub board's
      `[board.github].repository` (where `completed_pr_url` looks) and
      `FLEET_HOME`'s `origin` (where branches go) must be one repository,
      or finalize never fires. So a fleet is one repository, and a
      `[[boards]]` entry could only be a second board over the same
      repository. The motivating case (boards across rinman24 and
      genshift-energy) is separate repositories, hence separate fleets
      under either option. (B) as stated serves no named case.
    - On WSQ1: (A′) answers Choice 3's rule (a new board is a new
      `squadra.toml`, whose `claim_scope` is required) but **reverses
      Choice 3's direction** (`[[boards]]`), whose premise the GitHub
      adapter removed. Rich should reverse it knowingly. Juval also amends
      his own Choice 4: the trigger for naming is the second fleet on any
      host, not a second VM, and on Rich's plan that comes first.
    - (A′) as SQ5g (~1 unit): (1) a required fleet name with no default,
      scaffolded empty, conservative charset; (2) units
      `squadra-<name>.service` / `.timer`, `install-units` refusing to
      overwrite a unit with a different `FLEET_HOME`, compose project
      `squadra-<name>-increment-<id>`, `tag_prefix` defaulting to `<name>:`
      (explicit still overrides); (3) the name stamped into `fleet_root`,
      and a tick that refuses when it differs while increment dirs exist;
      (4) GitHub `validate_config()` fails closed unless the board's
      repository is `origin` (via `repo.target_remote_url`; ADO gets no
      equivalent, noted in README); (5) README Scoping. SQ5g2 (~0.5 unit):
      `install-units` refuses a second fleet on the host whose board
      repository matches an existing one's. No verb-contract, design-to-board
      or N32 change. Acceptance test: two fleets both carrying item 105,
      rendered to a temp unit dir and a fake docker runner.
    - Branch template: enforce the precondition, not the template. If issue
      numbers are unique per repository, two fleets on one repository are
      two fleets on one issue, and a per-fleet branch would turn a loud
      collision into silent duplicate work (and `completed_pr_url` would
      finalize on the other fleet's PR), so refuse the configuration
      (SQ5g2). If not unique, require `{fleet}` and `{id}` in the template
      at load.
    - If Rich rules (B) anyway: `--board NAME` required on every verb even
      with one entry, plus a `squadra board list` read verb; design-to-board
      gets it by DB-D5's parent rule one level up; `cap` shared, round-robin
      across boards; split (A′) first, then B1 (config and verbs), B2 (the
      tick), B3 (claude-skills). He rejects a (C) of entries each with its
      own `fleet_home`.
    - Priced: (A) as N34 states it ~0.25 unit, all four collisions left;
      (A′) ~1.5 units, no frozen contract reopened; (B) ~3–3.5 units plus
      0.5–1 in claude-skills, two contracts reopened. His risk number can't
      separate them on a serial chain (all 1.0); float against the second
      fleet's arrival and contracts reopened (0, 0, 2) do.
    - Juval's blocking questions: (1) is any board planned in the next few
      months on the same repository as an existing fleet? If none, (B) has
      no user. (2) On GitHub, are issue numbers unique per repository, and
      can one issue sit on two Projects? From GitHub's documented model,
      not checked live here: issues and PRs share one number sequence per
      repository, so yes; and an issue can be added to several Projects, so
      yes. Under (A′) that picks "refuse the configuration" (SQ5g2), not
      `{fleet}` in the template.
    - **Eric:** the term is **Fleet**, the named claimant one `squadra.toml`
      configures, and "instance" is to be avoided (a deployment word). The
      setting is `[fleet] name`, in a new top-level `[fleet]` table, not
      `[board] name`: none of the derived names is a property of the board,
      and under (B) `[board] name` and `[[boards]] name` would be one key
      on two concepts. The name is the identity, so it has no env or flag
      layer, and a rename is a different fleet. `tag_prefix` stays in
      `[board]`, defaulting from the name. He drafted the Fleet glossary
      entry and settled row (rejected: Instance, Squadra instance,
      Deployment), a new glossary header, and "fleet host" for a host
      running one or more fleets; `FLEET_*` env names stay. Two additions
      to Juval's build: the stamp check must also refuse an **unstamped**
      `fleet_root` with increment dirs and no explicit `tag_prefix` (an
      upgrade from the default `fleet:` is a rename the stamp can't see),
      and `fleetctl.sh`'s tmux names (`fleet-ticker` at line 40; the stop
      message's `fleet` runner session at line 79, likely stale) are a
      host-global collision on the dev path. Under (B): Increment identity
      keeps its wording with key (board, item id) and one added sentence;
      Origin stays "unique on the board", never compared across boards; the
      selector names a Board by the fleet's own name for it, with a Board
      glossary entry.
    - **For Rich, in this order:**
      1. (A) as N34 states it, (A′), or (B)? Juval's blocking question 1
         decides whether (B) has a user. Ruling (A′) or (A) knowingly
         reverses WSQ1 Choice 3's direction and amends Choice 4 to
         "fleets split by repository; each fleet has one board; name each
         fleet before the second fleet on any host".
      2. Under (A′): confirm the GitHub facts above, and so the branch rule:
         refuse a second fleet on one repository (SQ5g2) rather than
         `{fleet}` in the template.
      3. Eric's names: Fleet, `[fleet] name` (no env or flag layer),
         `tag_prefix` in `[board]` defaulting to `<name>:`; the glossary
         entry, settled row and header go in with SQ5g.
      4. Eric's two additions to the build: the unstamped-`fleet_root`
         refusal, and deriving the `fleetctl.sh` tmux names (or deleting the
         stale runner line).
      5. The split: SQ5g (~1 unit), then SQ5g2 (~0.5), both before a second
         fleet lands on gswa-fleet-host.
  - **Ruled by Rich, 2026-10-28 (after PR #65 merged): (A′), all five.**
    Recorded in the Choice of both session files.
    1. (A′). WSQ1 Choice 3's rule stands (each fleet's `squadra.toml`
       requires `claim_scope`); its `[[boards]]` direction is reversed,
       knowingly, because a fleet is one repository. WSQ1 Choice 4 now
       reads: fleets split by repository, each fleet has one board, and each
       fleet is named before the second fleet on any host.
    2. Juval's blocking question 2, checked by two subagents against
       GitHub's documentation, not live:
       - Issue numbers are scoped to the repository (documented,
         `issue(number:)`). That a number names one issue or PR in a
         repository is inferred from `issueOrPullRequest(number:)`, not
         stated. Reuse after deletion, transfer or conversion to a
         discussion is not documented either way. This replaces SQ5f2's "so
         yes" above, which overstated it.
       - One issue can be on several Projects (GitHub blog, 2023-07-11),
         with field values per project item, so Status can differ per
         project. The GitHub adapter already reads Status only from the item
         on the configured project (`github_board.py` `_issue`, matching
         `project { id }`), so no change.
       So the branch rule is Juval's first branch: SQ5g2 refuses a second
       fleet on a host whose board repository matches an existing fleet's;
       no `{fleet}` in the branch template.
    3. Eric's names, all of them: Fleet (avoid instance, squadra instance,
       deployment), `[fleet] name` in a new `[fleet]` table with no env or
       flag layer, `tag_prefix` in `[board]` defaulting to `<name>:`, "fleet
       host"; his glossary entry, settled row and header go in with SQ5g.
       His (B) half is not taken.
    4. Both of Eric's additions, in SQ5g.
    5. SQ5g, then SQ5g2.

- N35 (SQ5g): **one fleet per repository, `[fleet] name`, built as Rich
  ruled N34 (A′).** N34's ruling already records WSQ1 Choice 3's rule standing
  with its direction reversed, and Choice 4's new wording, so nothing was
  added for that.
  - `[fleet] name` (`SquadraConfig.fleet_name`): required, no default, no env
    or flag layer (a test sets `FLEET_NAME` and the toml wins),
    `^[a-z0-9][a-z0-9-]{0,23}$`. The charset was checked against compose's
    project rule (lowercase alphanumerics, `-`, `_`; alphanumeric first) and
    systemd's unit-name characters. It also excludes tmux's `.` and `:`, and
    the 24-character cap keeps `<name>:awaiting-pr-approval` within GitHub's
    50-character label limit. `squadra init` scaffolds `name = ""` and leaves
    `tag_prefix` commented out. Loading resolves `claim_scope` before the
    name, so a missing scope is still the first failure (SQ5d's guard test is
    unchanged). `load_fleet_name` reads only the name, for the ticker and
    `install-units`.
  - Derived names: units `squadra-<name>.service` / `.timer` (templates keep
    their packaged names; `units.unit_filename`, the timer's `Unit=`); compose
    project `squadra-<name>-increment-<id>` (`supervisor._spec_for`, its one
    construction site); `tag_prefix` `<name>:` unless `[board].tag_prefix` or
    `FLEET_TAG_PREFIX` is set (`SquadraConfig.tag_prefix_explicit`); tmux
    ticker `squadra-<name>-ticker`, set by `squadra start|stop|status|log` as
    `FLEET_TICKER_SESSION` (an explicit value still wins; `fleetctl.sh` now
    requires it). The stop message's `fleet` runner session was stale: no
    runner uses tmux (none in `src/`), so the line is replaced by "in-flight
    increments keep running in their sandboxes".
  - `install-units` refuses (`UnitConflictError`, exit 1, nothing written)
    when an existing `squadra-<name>.service` renders a different
    `FLEET_HOME`; a re-install over its own home is allowed. **Finding for
    Rich:** `install-units` takes the name as a required `--fleet-name`,
    because on a fresh host it runs before the first tick clones `FLEET_HOME`,
    so there is no `squadra.toml` to read. When the checkout's
    `squadra.toml` exists, a different `[fleet] name` is refused (exit 2).
    It is not an override layer: the tick reads the name from the toml only.
    The residue is a fresh host whose flag disagrees with the toml it later
    clones. The unit is then misnamed, but the stamp, the projects and the tag
    prefix still follow the toml. SQ5g2 reads existing units anyway and can
    close it. `fleet-host-activate.sh` and `cloud-init.fleet-host.yaml` now
    require `FLEET_NAME` in the env file and pass it.
  - Stamp: `fleet_root/fleet-name`. `engines.fleet_stamp_refusal` (pure)
    refuses with increment dirs (`fleet_root/<digits>/`) present when the
    stamp names another fleet, or when there is no stamp and `tag_prefix` is
    defaulted (Eric's addition). `run_tick` checks it under the lock before
    any board read and returns 1. The write goes through a new seam,
    `TickSeams.write_fleet_stamp`, which `dry_run_seams` absorbs, so a dry run
    checks but never stamps. Increment dirs outlive finalize (they hold the
    archive), so a rename is refused until they are moved aside, as ruled
    ("while increment dirs exist").
  - Origin check: `GhApiGitHub` takes a required `read_origin` (no default:
    a default would skip the check). `validate_config()` checks it first and
    fails closed unless `github_repository_of(origin)` equals
    `[board.github].repository`. The comparison ignores case and the host;
    all three remote forms are parsed. The error names only the parsed
    `owner/name`, never the URL, because an HTTPS origin can carry a token.
    `_build_github` passes `repo.target_remote_url(fleet_home)`, which falls
    back to `FLEET_APP_REPO_URL` before the first clone. ADO has no check
    (README says so).
  - Tests: `tests/test_fleet_name.py` is Juval's acceptance test plus the
    unstamped case and the dry-run stamp. Each of its four guards (compose
    name, origin check, stamp refusal, unit overwrite) was mutation-checked:
    removing the guard fails a named test. The existing suites now use
    `[fleet] name = "test-fleet"` and the derived project names. One dry-run
    contract fixture seeds claims under `fleet:`, so it sets
    `tag_prefix = "fleet:"`, the documented upgrade path.
  - **Not done, for SQ5g2:** `docs/fleet-host/goss.yaml` and `SMOKE.md`
    still expect `/etc/systemd/system/squadra.service` / `.timer`, so the
    on-host acceptance fails after an upgrade until they are templated on the
    name (goss `--vars`). Deploying this to gswa-fleet-host also needs
    `FLEET_NAME` in `/opt/squadra/fleet-host.env`, removal of the old
    `squadra.service` / `.timer`, and either `tag_prefix = "fleet:"` in its
    `squadra.toml` or no increment dirs.

- N36 (SQ5g2): **one fleet per repository on a host, built as Rich ruled N34
  (Juval's first branch).** The branch template is unchanged.
  - **How repositories compare across providers (decided here).** A
    normalised key, `repo.repository_identity(url)`: Azure DevOps remotes
    (HTTPS on `dev.azure.com`, legacy `<org>.visualstudio.com` with or without
    `DefaultCollection`, SSH on `ssh.dev.azure.com` / `vs-ssh.visualstudio.com`)
    become `org/project/repo`, with the project taken from the repo when the
    URL omits it. Any other remote with a two-segment path becomes
    `owner/name`, the key `github_repository_of` reads (a test pins the two
    agreeing). Userinfo, transport, `.git`, percent-encoding and case are
    dropped. The host is not compared, as SQ5g's origin check does not compare
    it, which errs toward refusing (a github.com and a GHE repository with
    one `owner/name` refuse). The two shapes differ in segment count, so an ADO
    and a GitHub key never collide. Anything else (a local path, a GitLab
    subgroup) has no key, and the check fails closed on it. Not chosen: asking
    each fleet's provider, which would mean reading the other fleet's
    `squadra.toml`, absent on a fresh host. The parser lives in `repo.py`
    rather than reusing `github_board`'s regex, so a host-side module never
    imports an adapter. The two-segment pattern is copied; the agreement test
    guards the copy.
  - `install_units` takes a required `repository_of` (no default, for SQ5g's
    `read_origin` reason); `cli` passes `repo.fleet_repository`, which is
    `target_remote_url` with the fallback set to that fleet's own clone URL
    (the unit's rendered `FLEET_APP_REPO_URL`, or `--app-repo-url` for the
    fleet being installed), never this process's env. Before writing, after
    SQ5g's same-name check, it reads every `squadra.service` and
    `squadra-*.service` in the unit dir except its own. The unnamed pre-SQ5g
    `squadra.service` counts, so an upgrade must remove it first. A file
    naming no `FLEET_HOME` is not squadra's and is skipped. On a match it
    raises `UnitConflictError` (exit 1, nothing written). **Both sides fail
    closed:** this fleet's repository must resolve ("pass --app-repo-url or
    clone the fleet home first"), and so must every other fleet's, since an
    unresolvable one could be the same repository ("remove that unit if the
    fleet is gone, else clone its home"). The first fleet on a host is not
    asked for a repository: there is nothing to compare. Messages name the
    key, never the URL (an HTTPS URL can carry a token; tested).
  - **N35's residue closed with the check, not recorded as not worth it.** The
    service renders `Environment=FLEET_INSTALLED_NAME=<name>`; `fleet-tick`,
    after syncing the checkout and before the tick, refuses (exit 2) when
    `squadra.toml`'s `[fleet] name` differs, naming both and saying to
    reinstall under the configured name. It never sets the name, and unset
    (a tick outside the unit) checks nothing. A distinct variable, not
    `FLEET_NAME`: `FLEET_NAME` is the env file's input to `install-units`,
    and `test_the_name_has_no_env_layer` pins that the tick ignores it. The
    goss dry-run passes `FLEET_INSTALLED_NAME` from the goss var, so the smoke
    catches a flag that disagrees with the cloned toml.
  - Fleet-host acceptance: `goss.yaml` is templated on `{{.Vars.fleet_name}}`
    (`--vars-inline` from `FLEET_NAME` in `fleet-host.env`), asserts
    `FLEET_INSTALLED_NAME` in the service and asserts the unnamed
    `squadra.service` / `.timer` absent. `SMOKE.md` has the templated run, the
    renamed activation commands and "Upgrading a host from before fleet
    names": name the fleet in the toml, keep `tag_prefix = "fleet:"` or have
    no increment dirs, add `FLEET_NAME` to the env file, stop and remove the
    unnamed units, re-run `fleet-host-activate.sh`. **Not verified on a
    host:** goss is not installed here. The rendered YAML was parsed with
    the name substituted; the `--vars-inline` flag and the template render are
    goss behaviour I did not run.
  - Tests: `tests/test_one_fleet_per_repository.py` (same repository refused
    with nothing written; different repositories both install; unresolvable
    new and unresolvable other both refuse; the unnamed unit counts; real-git
    resolution of two ADO remote forms, and of each fleet's own clone URL on
    a fresh host; the identity table; the installed-name check both ways).
    Mutation-checked: removing the refusal, never matching, allowing an
    unresolvable new or other repository, ignoring the unnamed unit, and
    switching off the installed-name check each fail a named test.
  - Still out of reach: two hosts on one repository (Choice 4's shelved case),
    and a fleet whose remote is not GitHub- or ADO-shaped, which refuses
    whenever a second fleet is on the host.
- N37 (SQ7, claude-skills DB7 (iii)): **one credential boundary for
  host-side git, Juval's option D as Rich chose (N29).**
  - **The boundary.** `squadra.remote_auth` (pure): `credential_for(url)`
    returns a `RemoteCredential` (kind, host, the `-c` overrides) keyed on the
    remote's host and transport only, never `[board].provider`;
    `remote_git_argv(credential, *args, work_dir=)` wraps `host_git_argv`, so
    the hooks guard comes first on every authenticated op. `repo.TargetRemote`
    resolves `FLEET_HOME`'s remote once per call through `target_remote_url`
    and serves both `probe()` (the supervisor's `ls-remote`) and
    `credential()` (the claim's worktree fetch). `build_seams` builds one
    `TargetRemote` for both, so the probe now runs the claim's auth path.
    `GitWorktreeAccess` takes a required `credential` (no default), so a fetch
    can't fall back to ambient credentials. The bootstrap clone and fetch
    (`ensure_app_repo`) go through it too.
  - **Per remote.** ADO HTTPS (`dev.azure.com`, `<org>.visualstudio.com`):
    the `$AZURE_DEVOPS_EXT_PAT` helper, byte-for-byte (pinned by test).
    github.com HTTPS: reset inherited helpers, then `!gh auth git-credential`.
    SSH to `github.com`, `ssh.dev.azure.com` or `vs-ssh.visualstudio.com`: no
    `-c` override, so the host's ssh key (ssh-agent / `~/.ssh`) answers, and
    the probe passes on ssh-agent as N29 found on Rich's Mac. Anything else
    has no credential and fails closed (probe not-OK without running git; no
    fetch; no clone): another host, a local path, `file://`, and plain `http`
    (a narrowing: an `http://` ADO remote used to get the PAT in clear).
    An SSH remote to any other host also fails closed now, where it used to
    pass on ssh. That is a narrowing too, and deliberate.
  - **GitHub HTTPS credential source: `gh auth git-credential`, built without a
    ruling, for Rich to confirm.** The handoff said to propose an existing
    source, and put any new secret or env name to Rich first. The GitHub board
    adapter already authenticates through gh (`GH_TOKEN`/`GITHUB_TOKEN`, else
    the `gh auth login` session), so this adds no secret or env name; the git
    credential and the board credential are now the same token. Both HTTPS
    helpers reset inherited helpers first, so a keychain can't answer in their
    place, and the probe tests exactly what the fetch will use. **Open, not
    built:** the fleet-host's Key Vault bootstrap (`secrets.py`) fetches only
    the ADO PAT and the Anthropic key. A GitHub fleet on the fleet-host needs gh
    logged in for the unit's user or `GH_TOKEN` in its environment, which the
    board adapter needs already. Bootstrapping a GitHub token from Key Vault
    would be a new secret name: Rich's call, and its own row if wanted.
  - **Rejection lines name the credential tried**, by host only, never the URL
    (an HTTPS URL can carry a token; tested). ADO: the pre-SQ7 Key Vault
    rotation line, unchanged byte for byte. github.com: "github.com token from
    the gh CLI rejected …", pointing at `gh auth status` and `GH_TOKEN` / `gh
    auth login`. SSH: "ssh key for <host> rejected …", pointing at `ssh -T`.
    No credential: "no git credential for the target remote (host: <host>)",
    naming the two supported hosts.
  - **Renames.** `_ado_pat_ok` → `_remote_auth_probe`,
    `_ado_pat_rejected_message()` → `_remote_auth_rejected_message(probe)`,
    `TickSeams.pat_ok: () -> bool` → `TickSeams.remote_auth: () ->
    RemoteAuthProbe`, `_dry_run_pat_ok` → `_dry_run_remote_auth`. The dry-run
    line now reads "WOULD run the git remote auth preflight", which is
    accurate now that the probe behind it changed (Juval's point: no relabel
    on its own). `repo._CREDENTIAL_HELPER` → `remote_auth.ADO_PAT_HELPER`.
    `tests/test_supervisor_pat_preflight.py` →
    `tests/test_supervisor_remote_preflight.py`.
  - **ADO behaviour otherwise kept.** The clone, fetch and `ls-remote` argv are
    identical. One addition: `ensure_app_repo`'s fetch first reads `git remote
    get-url origin` (local) to key the credential on `origin` rather than
    assume the clone URL's. The claim's worktree fetch on an ADO HTTPS
    remote now presents the PAT instead of ambient credentials. That is the
    fix, and a dead PAT already failed the probe before any claim.
  - **Sweep.** README Supervisor section (a per-remote credential table, the
    remote preflight, per-host rejection lines), the env-only knobs line, the
    #193 threat-model paragraph, the dry-run text; the `scaffold.py` toml
    comment; `git_host`'s push contract now reads `remote_git_argv(credential,
    "push", …)` with `TargetRemote.credential()`, the seam push uses when it
    is wired; supervisor docstrings. Left as is, because they're accurate:
    `secrets.py` and `cli.py` describe the Key Vault bootstrap, which does
    fetch the ADO PAT. `git_host.with_hooks_guard` has no production caller
    any more. I kept it, since its test is part of the hook-hardening suite.
  - **Points 1–3 above** (the GitHub source, the fleet-host GitHub token, the
    two narrowings) go to Juval before Rich rules: SQ7b,
    `handoffs/SQ7b-consult-credentials.md`.
  - Tests: `tests/test_remote_auth.py` (resolution table by host and
    transport; unknown host, `http`, local path, `file://` and unknown SSH host
    have none; the ADO helper byte-for-byte; the probe and the worktree fetch
    present the same `-c` overrides for ADO HTTPS, GitHub HTTPS and SSH;
    unknown host and no remote fail closed with no git op; a rejected
    credential is named; the URL never in the result; `build_seams` with a
    GitHub board over an ADO origin and the reverse, real local git for
    `origin`, picks the credential by remote). Per-host rejection lines in
    the preflight tests; unknown-host clone and fetch fail closed in
    `test_repo.py`. The #193 hook-hardening tests pass unchanged except that
    the real-git worktree test now passes a stand-in credential (its origin
    is a local bare repo). Not run: no live tick, no probe on Rich's Mac.
  - **SQ7b: Juval's answer on points 1–3** (board-knowledge
    `sessions/2026-10-28-juval-sq7-credential-open-points.md`, method mode,
    read the merged code himself; Choice blank for Rich). He keeps what SQ7
    built on points 1 and 3, and disagrees with it in four places, below.
    - **Two facts the handoff missed, both checked against `main`
      `4a80ed5`.** (i) `fleet-tick` always fetches the ADO PAT
      (`secrets.load_fleet_secrets`); if `fleet-ado-pat` is missing it exits
      1 before the clone, so a GitHub-only fleet on the fleet-host fails at
      startup without a dummy PAT. His read: SQ7's defect one layer up, the
      secret set hardwired ADO-shaped. (ii) `agent_environ` has no caller in
      `src/`; `ComposeSandbox` runs `docker compose` with the supervisor's
      whole environment (no `env=`). What keeps the PAT off the agent is the
      consumer's compose file naming only `ANTHROPIC_API_KEY`. ADR-0002 §11
      calls `agent_environ` "the enforced projection", which claims more than
      the code does. Not SQ7's; pre-existing.
    - **Point 1, keep gh.** Board and git sharing a token is two access
      components on one resource, not coupling: `credential_for` never reads
      the provider. Splitting is a one-constant change if git and the board
      ever need different identities; that is the trigger. Priced and set
      aside: env-var helper (~0.5 d, only on the trigger), GitHub App token
      (≥3–5 d, high risk, defer), SSH deploy key (reject: git only, and a key
      on disk breaks §11). The probe proves the path, not the token's value
      over time (an ADO PAT can be revoked between probe and fetch too); a
      changed value fails closed at the fetch, before the ACTIVE write. One
      amendment, ~1 h: confirm a rejected `GH_TOKEN` doesn't make gh drop its
      stored session on git's credential `erase` (in SQ7c). He also notes the
      ADO helper never reads stdin, so it answers for any host git asks
      about; the HTTPS host gate is its only protection.
    - **Point 2, (b2): derive the secret set per fleet.** (a), operator-managed,
      rejected: `Environment=GH_TOKEN=`, an `EnvironmentFile` and a persisted
      gh login all put a secret on disk, against §11. (b1), a third secret
      behind a knob, ~0.5 d, acceptable only if Rich accepts the dummy
      `fleet-ado-pat` as a documented trap. (b2), ~1.5–2 d, medium delivery
      risk (it reorders startup for the one live fleet), lowest exposure.
      (c), a GitHub App via the managed identity, is (b) plus minting, defer.
      Must land before the first fleet-host GitHub fleet (without it that
      fleet fails closed every tick), not earlier. One SQ row (SQ7c) plus
      Rich's own step: create the secret and grant the identity `get`. The
      token stays off the agent the same way the PAT does today. Making §11's
      projection real in code (a scrubbed `docker compose` env) is a separate
      decision, as a note against ADR-0002, not in SQ7c.
    - **Point 3, keep both narrowings, but SQ7 put the SSH gate in the wrong
      place.** `http` stays refused (PAT in clear, no integrity for the base
      commit; no case for a credential-less public mirror). For SSH,
      `credential_for` returns empty overrides for every host it passes, so
      its host check isn't choosing a credential; it decides which remotes
      squadra talks to, and it disagrees with N36 (`install-units` accepts
      `git@gitlab.com:o/r` or an ssh-config alias, then every tick refuses at
      the probe). What the gate is depends on whether the agent can rewrite
      `FLEET_HOME`'s `remote.origin.url` (the #193 threat model assumes it can
      write git config): if yes, it is an egress control and must stay; if
      no, it is a support decision to merge with N36. Keep as built now (S1),
      test, then split (S3, SQ7d) before the push is wired. S2 (any SSH host
      passes) only inside S3 and only if origin proves unwritable.
    - **The narrowing was deliberate, not ruled.** He disagrees with N37
      treating it as settled: an operator on an SSH alias or GHE remote
      upgrades and stops claiming (loudly: the line names the host). Closing
      it takes Rich's ruling plus one README upgrade line (~30 min, wording
      in the session file), which can ride the next PR on this branch.
  - **Rich's rulings, 2026-10-28** (both session files' Choice):
    1. **Keep gh** as the GitHub HTTPS source. No fleet is expected to need
       separate git and board identities.
    2. **(b2)** for the fleet-host GitHub token. The secret name and knob
       are left for `/ask-eric` when SQ7c's handoff is written. When to
       build went back to Juval (board-knowledge
       `sessions/2026-10-28-juval-when-to-build-sq7c.md`): not now, since no
       date and one builder make building early speculative, and it carries
       medium risk to app-backend's startup; not after SQ7d, a false
       dependency (SSH maps to no secret whatever SQ7d allows). Rich: no one
       can move app-backend to GitHub without him, so SQ7c is todo on the
       trigger, with about a week's lead time. Juval moved the gh `erase`
       check out of SQ7c (it matters only where gh keeps a session, the dev
       hosts) and added a fleet-host precondition line; Rich took both, into
       SQ7e.
    3. **Both narrowings kept** as ruled behaviour, with the README upgrade
       line (SQ7e). **SQ7d scheduled** before the push is wired: the
       origin-writability test, then S3 scoped by it.
    4. **The `agent_environ` gap** is logged as a note against ADR-0002:
       N38. No row.
- N38 (SQ7b, Rich's ruling 4): **ADR-0002 §11 overstates what enforces the
  agent's environment.** §11 calls `secrets.agent_environ` "the enforced
  projection", but nothing in `src/` calls it (only `tests/test_secrets.py`).
  `ComposeSandbox` runs `docker compose` through `sandbox._run_docker`, which
  passes no `env=`, so compose inherits the supervisor's whole environment,
  `AZURE_DEVOPS_EXT_PAT` included (and `GH_TOKEN` once SQ7c lands). What
  actually keeps the credentials off the agent is the consumer's `.squadra/`
  compose file naming only `ANTHROPIC_API_KEY`, which goss checks. Not a leak
  while that file is right. Making the projection real in code (hand
  `docker compose` a scrubbed environment built from `agent_environ`) is a
  separate decision; no row until Rich asks for one. Found by Juval in SQ7b,
  checked on `main` `4a80ed5`.
  **Closed by SQ13a (N58):** `ComposeSandbox` hands `up` the injected
  `agent_environ` and every docker call an allowlist of the host's environment.
- N39 (claude-skills DB-D18–DB-D21, rulings after T1): **squadra builds
  structure; it doesn't design it.** Rich ruled four of Juval's answers on
  Löwy's decomposition (board-knowledge `sessions/2026-10-28-juval-where-enforce-service-decomposition.md`,
  `…-engine-calls-resourceaccess.md`, `…-layers-vs-dependencies-agents.md`).
  What they mean for squadra:
  - **Naive about structure (DB-D18).** The design document fixes services,
    layers, contracts, call edges and increment order; squadra never
    chooses any of them. It may split an increment that touches two services
    into one PR per service plus an integration PR, since the split follows
    from the document. A runner asking "which layer does this go in?" is a
    defect in the document and goes back to wayfinder, not a call squadra
    makes.
  - **Layer pulses (DB-D21).** Maps arrive ordered by layers (Utilities and
    build infrastructure, Resources, ResourceAccess, Engines, Managers,
    Clients), one service per increment within a pulse, and each pulse
    closes with a milestone increment for integration and regression that
    the next pulse depends on. To squadra these are ordinary increments with
    Predecessors; the milestone is the one kind with no new service in it.
  - **Engine→ResourceAccess allowed (DB-D20)**; the Manager owns the unit
    of work.
  - **Verification (DB-D19).** A reconciliation diff after each map (built
    modules, import edges and contract operations against the document),
    run in sandbox acceptance, plus an import-direction check in each target
    repo's CI. Who runs the diff isn't ruled.
  No row: the build is unscheduled (claude-skills ledger, Rich's queue,
  "Added S16").
  - Since (ledger sync, 2026-12-11): claude-skills DB-D23 rules who runs
    the diff (T2c proves the conformance check on fixtures, so squadra is
    off T2c's critical path), and claude-skills' T2 schedules the build
    (`docs/t2-decomposition/LEDGER.md`). DB-D21 also names an exception
    this note leaves out: a vertical increment ahead of the pulses for a
    subsystem whose decomposition hasn't been exercised. Read DB-D21 for it.
- N40 (SQ7e, Juval's gh `erase` check and Rich's N37 rulings 2–3): **a
  rejected `GH_TOKEN` doesn't log gh out.**
  - **Source.** gh 2.101.0 (Rich's Mac; tag `v2.101.0`, commit `0cf1092`),
    `pkg/cmd/auth/gitcredential/helper.go`, `helperRun`: `store` and `erase`
    both `return nil` before reading stdin or config. The `erase` comment:
    "We pretend to implement the "erase" operation, but do nothing since we
    don't want git to cause user to be logged out." Only `get` does anything,
    and it only reads (`ActiveToken`, `ActiveUser`). So git's `erase` after a
    failed fill can't drop the stored login, on any host. A later gh could
    change this; the check holds at that tag.
  - **Confirmed through squadra's path, once.** A temp `FLEET_HOME` (`git
    init`, `origin` =
    `https://github.com/rinman24/squadra-sandbox.git`, the sandbox's SSH
    remote rewritten to HTTPS), then `TargetRemote(home).probe()` with a junk
    `GH_TOKEN` and `GIT_TRACE` to a file. Result: `ok=False`, host
    `github.com`, kind `github-gh`. The trace shows git ran `gh auth
    git-credential get`, then `gh auth git-credential erase`, so the
    `erase` path really was exercised. Afterwards, with `GH_TOKEN` and
    `GITHUB_TOKEN` unset, `gh auth status` still showed the `rinman24`
    keyring login, with the same scopes as before the probe. One `ls-remote`;
    nothing written to the sandbox repo.
  - **No dev-host fix row.** Juval's worry (N37, SQ7b point 1) is closed for
    the Mac and the berths.
  - **Docs (one commit).** README § Supervisor: the upgrade line under the
    per-remote credential table (Juval's wording, plus the preflight's "no git
    credential for the target remote (host: …)" line and no claims). SMOKE.md
    § Prerequisites: a GitHub board or github.com HTTPS remote on the
    fleet-host needs SQ7c first, pointing at the row. README § Host-side git
    hardening: the push contract now reads `remote_git_argv(credential,
    "push", …)` with `TargetRemote.credential()`. `git_host.py`'s docstring
    already agreed with N37. `tests/test_git_host.py`'s comment still names
    `host_git_argv("push", …)`. That is the layer `remote_git_argv` wraps, and
    `test_remote_auth.py` pins the guard coming first, so it's consistent and
    was left as is (no change outside docs).
- N41 (SQ7d, the origin-writability test): **`FLEET_HOME`'s origin is out of
  the agent's reach, but the push as specified is not: it reads the
  worktree's git dir, which the agent owns.** S3 not built; put to Juval.
  - **How it was tested.** `tests/test_worktree_git_dir.py`, hermetic: real
    git, a temp `FLEET_HOME` whose origin is a local bare repo, the increment
    worktree made by `GitWorktreeAccess.create` at the path `_worktree_for`
    derives. The "agent" touches only files under the worktree directory, as
    the bind mount allows. Then the host-side op runs as the supervisor builds
    it. Local bare repos and one loopback HTTP listener (dummy PAT); no
    network, no container (no Docker on the Mac), so 1(c), the fleet-host
    contained run, was not needed for (a).
  - **The mount (handoff fact 1, confirmed).** `ComposeSandbox` runs `docker
    compose -p … -f <worktree>/.squadra/compose.yaml` with no
    `FLEET_WORKTREE` (nothing in `src/` sets it), so app-backend's
    `${FLEET_WORKTREE:-..}:/work` mounts the worktree, read-write, and
    nothing else.
  - **(a) `FLEET_HOME`'s config: not writable under that mount.** The
    worktree's `.git` is a file, `gitdir: <FLEET_HOME>/.git/worktrees/<name>`,
    absolute. With that path absent (as in the container), every git command
    in the worktree fails: "gitfile does not point to a valid repository".
    `git config remote.origin.url …` and `core.sshCommand` fail with it, and
    `target_remote_url` still reads the original origin. The agent's own
    repo in the worktree (below) doesn't touch `FLEET_HOME` either.
    Control: with the git dir reachable, one `git config remote.origin.url`
    in the worktree rewrites `FLEET_HOME`'s origin, since linked worktrees
    share the main repo's config. So (a) rests on the mount alone: a
    consumer compose file that mounts `FLEET_HOME` (or its `.git`) makes
    origin agent-writable.
  - **Fact 2 is a defect, separate from SQ7d: under app-backend's compose the
    agent can't commit.** The same failure covers `git commit` and `git
    status` in `/work`. ADR-0002 §2's commit-only agent has no working git.
    An agent that recovers with `git init` commits into a repo of its own
    that `FLEET_HOME` never sees. For Rich; no row, no fix here (the
    handoff's instruction). Not checked: whether the fleet-host has ever run
    a live increment to the commit step.
  - **(b) The worktree's git dir: the agent's, so the push is the agent's.**
    The "agent" replaces `.git` with its own repo (`git init`), or keeps
    `.git` a file and points `gitdir:` at a directory inside the worktree
    (relative, so it resolves the same on the host). Either way, a host-side
    op run with `work_dir=<worktree>` reads the agent's config. The push the
    README and `git_host.py` specify, `remote_git_argv(credential, "push",
    "origin", branch, work_dir=worktree)` with the ADO credential:
    - lands in an agent-chosen bare repo, not origin (both redirects);
    - follows the agent's `url.<base>.insteadOf`: an origin reading
      `https://dev.azure.com/org/proj/_git/repo` pushes to the agent's repo;
    - runs the agent's `core.sshCommand` on the host (ssh origin to
      `127.0.0.1:1`), and the agent's `remote.origin.receivepack` (local
      origin). `core.hooksPath=/dev/null` stops hooks, not these;
    - sends the ADO PAT to an agent-chosen host: the loopback listener got
      `pat:<dummy PAT>`, because the ADO helper ignores the host it's asked
      about (Juval's SQ7b note). The credential comes from `TargetRemote`
      (`FLEET_HOME`'s origin); the destination from the worktree.
    - Other ops with `work_dir=<worktree>`: only `_read_commits_present`
      (`rev-list --count base..HEAD`). It ran no command with
      `core.fsmonitor` set, but its answer is the agent's (fake
      `refs/remotes/origin/main`, then one commit, reads as 1). `cleanup`'s
      `worktree remove --force` runs from `FLEET_HOME` and fails (rc 128,
      "does not point back") on a replaced `.git`, leaving the directory:
      a cleanup that fails, not an escape. All other host-side ops use
      `work_dir=FLEET_HOME`.
    - Nothing here runs today: the push is unwired (G2). The tests pin the
      contract as specified, so the contract change flips them.
  - **Outcome: the handoff's stop branch.** (b) shows the agent can choose the
    push destination and run a command through the worktree's git dir, so
    the push contract changes before S3, and that isn't SQ7d's to decide.
    S3 (the shared "supported remote" check, and whether the
    declared-remote check is needed) waits for Rich's ruling, as SQ7f.
    Under the current mount (a) says origin is unwritable, so the
    declared-remote check isn't needed, unless the ruling widens the mount.
  - **Checked after the note, for the consult.** A host-side `git -C
    FLEET_HOME fetch <worktree> <branch>:refs/<quarantine>/<branch>` from
    the agent's repo, with `core.fsmonitor`, `core.sshCommand`,
    `uploadpack.packObjectsHook`, `core.pager` and `diff.external` set to a
    marker, ran none of them; the same over `file://` and from an
    agent-written bundle (git 2.56.0, macOS, one-off script, not in the
    suite). And no contained agent has ever run claude:
    `ComposeSandbox.launch` is `up -d --build` with no command, nothing in
    `src/` calls `sandbox.exec`, and app-backend's agent defaults to `sleep
    infinity` (its comment says squadra overrides it, as it says squadra
    sets `FLEET_WORKTREE`; neither is true). So fact 2 can't have shown up
    live. Juval found it; confirmed here by grep.
  - **Juval (board-knowledge
    `sessions/2026-10-28-juval-sq7d-push-contract.md`, method mode, Choice
    blank for Rich).** Options 3 + 2 as one row: each increment gets a
    standalone repo (a host-side clone of `FLEET_HOME` at the base SHA,
    remotes stripped), not a linked worktree, which fixes fact 2. The host
    imports the agent's branch into `refs/squadra/quarantine/<item>` in
    `FLEET_HOME`, checks there that it descends from the base SHA the
    claim recorded and that `base..tip` is non-empty, and pushes that ref
    from `FLEET_HOME` to the URL and credential one `TargetRemote.resolve()`
    returns. No host-side git op runs with `work_dir` in the workspace;
    `commits_present` is counted in `FLEET_HOME`; cleanup removes the
    directory (no symlink follow) and the quarantine ref. A distinct type
    for host-owned `work_dir` so pyright rejects a workspace path.
    Optional, Rich's call: the ADO helper answers only for its own `host=`.
    Rejected: 1 (dead either way: pushes the base, or mounting the git dir
    reopens (a)) and 4 (a denylist over keys the agent names). Transport:
    fetch from the path (2a) now, an agent-written bundle (2b) if a ~2 h
    test fails (cross-user import, which needs a berth or the fleet-host;
    alternates; nested repo; no shared inodes). ~3.5 d (3–4.5), before G2
    and before the in-container runner is wired, whichever is first.
    - **S3 shrinks to the shared supported-remote check** (probe,
      `resolve`, `install-units`), ~1 d, and gets float after that row.
      **The declared-remote check is dropped**: origin isn't writable, the
      new push never reads the workspace, and a mount that exposed
      `FLEET_HOME/.git` would need a mount guard, not a check on one key.
      That also drops the handoff's question about an unset
      `FLEET_APP_REPO_URL`. Rich asked to re-rule the order: the workspace
      row takes S3's slot before G2.
    - **A compose-boundary row with float** (~0.75–1.25 d): fail closed
      before launch if the resolved binds include `FLEET_HOME` or its
      `.git`, and run post-launch compose calls from a host-held copy of the
      compose file (today they re-read the agent-writable one).
    - **Blocking question for Rich:** does `squadra.service`'s `User=` render
      to the uid of app-backend's `AGENT_UID` (1000) on the fleet-host? If
      yes, 2a holds (the import refuses to run as root). If not, the
      cross-user test is on the critical path and likely sends it to 2b
      (+~0.5 d and a claude-skills change).
  - **No rows added for the workspace or compose-boundary work** until Rich
    rules; SQ7f (S3) added as the handoff says, its scope and order
    pending the same ruling.
  - **Rich's rulings, 2026-10-28** (after PR #74 merged; Juval's session
    Choice): (1) Juval's proposal accepted, options 3 + 2, 2a now and 2b on
    the test's trigger: row SQ7g. (2) S3 shrunk: SQ7f. (3) The
    declared-remote check dropped. (4) No preference on S3's order against
    the push, so Juval's stands: SQ7g before G2 and the runner, SQ7f after
    with float. SQ7h, the compose-boundary row, added with float.
    (5) Juval's blocking question (does `squadra.service`'s `User=` render
    to the uid of `AGENT_UID`?) is unknown to Rich, who can check if needed.
    Found: the unit renders `User=azureuser` (`units.DEFAULT_USER`),
    `AGENT_UID` defaults to 1000, nothing records azureuser's uid, and
    app-backend's SMOKE.md step 4 only expects both to be 1000.
    `gswa-fleet-host` is deallocated and was not started, since starting it
    starts live ticks. Proposed, not ruled: SQ7g doesn't block on it. The
    import fails closed when the workspace's owner isn't the importing uid,
    and the cross-user step of the acceptance test runs on the fleet-host.
    Ruled 2026-12-03, not as proposed: 2b now, 2a not built (N43).

- N42 (handoff for SQ7g, Eric's names and the split): **SQ7g is split into
  SQ7g1–SQ7g3 (Juval's A–E, ~3.25 d) and SQ7g4 (floated, ~0.5 d).** Handoff
  `handoffs/SQ7g-workspace-import.md`, one file for all three sessions.
  - **Eric's names** (board-knowledge
    `sessions/2026-10-28-eric-sq7g-workspace-names.md`, uncommitted, Choice
    blank): Workspace enters the glossary (one per Attempt; not "worktree",
    not "increment workspace"; billet's Workspace is a berth in fleet docs).
    The quarantine ref is `refs/squadra/quarantine/<item>/<attempt>`, keyed by
    Attempt so a stale ref can't pass the next Attempt's verification.
    `WorkspaceAccess.import_commits(attempt) -> QuarantinedTip(attempt, ref,
    sha)`, implementations named for transport (`FetchWorkspaceAccess`, 2a).
    `ResolvedRemote(url, credential)`, `TargetRemote.resolve() ->
    ResolvedRemote | None`, asserting one host. `FleetHome` for host-owned
    `work_dir`. Renames: `delete_branch` → `delete_quarantine`,
    `prune_worktrees` deleted, `worktree_dir` → `workspace_dir` with the old
    key refused, `FLEET_WORKTREE` → `FLEET_WORKSPACE` (app-backend's side is a
    coordinated change for Rich). Correction to his session: `TargetRemote.credential()`
    has two callers (the app-repo sync and the create's fetch), not one.
  - **For Rich: Eric's blocking question.** When an Attempt fails or is
    relinquished, is its workspace archived or removed, and does its
    quarantine ref survive? Proposed default (SQ7g2 builds it unless Rich
    rules otherwise first): archive the workspace as today, delete the ref; the
    unpushed commits live in the archived workspace, and Relinquish says so.
  - **For Rich (or Juval): where workspaces live.** Eric: the default
    `.claude/worktrees` must go (Claude Code's own worktree directory); the
    location is Juval's call. Until it's named, `workspace_dir` keeps the
    current value, and Juval's nested-repo test runs wherever it points.
  - **The uid question, carried, not blocking.** The import fails closed as
    root and when the workspace's (or its `.git`'s) owner isn't the effective
    uid. app-backend's SMOKE.md step 4 already requires the agent uid to equal
    `/work`'s owner, so a mismatch breaks the agent's writes first, and the
    cheaper fix is app-backend's `AGENT_UID`, not 2b. The cross-user check runs
    on the fleet-host as Rich's step after SQ7g2 merges (exact commands in the
    handoff; the timer fires `OnBootSec=2min`, so it's stopped first).
    `gswa-fleet-host` was not started. Superseded by N43: 2b now, and the
    cross-user check and fleet-host step are retired.
  - **Both questions ruled before SQ7g2** (Rich, 2026-10-29): SQ7g0, a ruling
    session (`handoffs/SQ7g0-rule-n42.md`), asks them one at a time, with
    Juval consulted on the location; SQ7g2 no longer falls back to the default.
  - **Found while writing it** (checked on git 2.56.0, macOS): a plain local
    `git clone` hardlinked 5 of 5 object files with its source, so the create
    needs `--no-hardlinks`. `update-ref -d` on an absent ref exits 0, and a
    fetch of a missing branch exits 128 and leaves the destination ref, so the
    import deletes the ref first. From the code: `_finalize` requires
    `branch_deleted`, which a standalone workspace would fail every tick; the
    import is a write during fact-gathering and must be a wrapped seam; the
    workspace's own setup runs git in it once, before launch, inside `create`
    only.
  - **Rich's rulings, 2026-10-29** (SQ7g0, `handoffs/SQ7g0-rule-n42.md`,
    after PR #76 merged; before SQ7g1, so SQ7g1 builds the location and
    SQ7g2 the exit sequence). Recorded in each session's Choice, in
    board-knowledge `sessions/`, uncommitted.
    - **Q1, archive or remove: Juval's option C, at Rich's request to use his
      recommendation** (`2026-10-29-juval-sq7g0-archive-or-remove.md`). Every
      exit short of finalize (retry, escalate, egress-escalate, timeout,
      relinquish) runs one sequence: import the commits into
      `refs/squadra/quarantine/<item>/<attempt>`, persist the manifest result
      under `fleet_root/<item>/`, remove the workspace (no symlink follow).
      Gated on the workspace being present, in that order, so an interrupted
      rerun keeps the ref; an import refusal goes in `last_error` and the
      workspace is removed anyway. No archive. (Re-ruled 2026-12-04 under
      2b, N43: each exit imports the Attempt's handed-over bundle; an exit
      with no bundle keeps no commits.) Retention: finalize deletes
      the Increment's refs, otherwise a human does. Board wording follows.
      Why: archiving hands a person the agent's repo, and git there runs the
      agent's config (verified below). Found by Juval: `_escalate_egress`
      leaves the workspace in place today. Built in SQ7g1 (`archive` retired)
      and SQ7g2 (the sequence).
    - **Q2, where workspaces live: Juval's option D** (Rich: "d Juval's
      recommendation; For now, squadra only runs on the fleet-host.";
      `2026-10-29-juval-sq7g0-workspace-location.md`). Outside `FLEET_HOME`,
      default sibling `<FLEET_HOME>.workspaces` (fleet-host
      `/opt/squadra/app-backend.workspaces`, created on first use; no
      cloud-init, goss or unit change). Optional `[pipeline] workspace_dir`,
      absolute, disjoint from `FLEET_HOME` and `fleet_root`; `worktree_dir`
      refused with "delete the line" (`scaffold.py` wrote it into every
      scaffolded toml); no env or flag layer; the tick refuses a claimed
      workspace recorded outside `workspace_dir`. Juval's blocking question
      (does the fleet run elsewhere?) answered no, so the default stands. No
      app-backend `.gitignore` change. Built in SQ7g1.
    - **Q3, Eric's names: confirmed as given**, including two follow-ups run
      here: "Quarantine ref" enters the glossary, with new Attempt and
      Relinquish entries and board-comment wording
      (`2026-10-29-eric-sq7g0-quarantine-ref-entries.md`); suffix
      `.workspaces`, `status.json` `worktree` → `workspace` (a pre-SQ7g file
      refused, not mapped), `--workspace`
      (`2026-10-29-eric-sq7g0-workspace-dir-suffix.md`). Choice filled in
      Eric's `2026-10-28-eric-sq7g-workspace-names.md` (Q1, Q3).
    - **Verified here** (git 2.56.0, macOS, one uid, hermetic): with marker
      `core.fsmonitor` and `core.pager` in an archived agent repo, `git
      status` there ran the fsmonitor and `git log` on a tty ran the pager; a
      host fetch into a quarantine ref and `git log <ref>`/`git status` in
      `FLEET_HOME` ran neither. Different uids not tested. **Correction to
      SQ7g0's fact 5:** `git clean -fdx` in `FLEET_HOME` spares a nested
      repo; only `-ffdx` removes it (moot under D).
    - **Found, for Rich (not ruled):** `constants.py:51-54` says
      `fleet_root`'s default is "git-excluded"; app-backend doesn't ignore
      `.claude/fleet/` (SQ7g1 corrects the comment). Juval proposes a row of
      its own for `fleet_root`'s location; Eric: never inside
      `.workspaces`. Row SQ7i added at Rich's request after PR #77 merged. Also `runner-wrap.sh:90` hardcodes
      `$FLEET_HOME/.claude/worktrees/...` and ignores `worktree_dir` (SQ7g1
      removes it), and README:160 lists a "worktree" step Eric didn't
      rename.

- N43 (Rich's ruling on N41's uid question): **2b now; 2a is not built.**
  Rich, 2026-12-03, in Juval's push-contract session, Choice 5 (board-knowledge
  `sessions/2026-10-28-juval-sq7d-push-contract.md`, merged in board-knowledge
  PR #7; item 1's "2a now, 2b on the test's trigger" marked replaced). Offered
  three ways: don't block and settle it on the fleet-host after SQ7g2 (N41 and
  N42's proposal), check the uid now, or 2b now. Rich chose 2b now.
  - **What 2b is.** The agent writes a git bundle of its branch from the
    recorded base. The host imports from that file into the Attempt's
    quarantine ref, in `FLEET_HOME`, and never opens the workspace as a
    repository, so repo config, alternates and the cross-user ownership check
    don't arise (Juval), and his "other config keys" residual under 2a goes.
    N41 already found that a fetch from an agent-written bundle ran none of
    the five marker keys (one uid, one-off script).
  - **What it retires**, all in SQ7g2: `FetchWorkspaceAccess` (Eric's table
    names `BundleWorkspaceAccess` for 2b); the owner-mismatch refusal (no
    repository is opened; the root refusal stays, so squadra never writes
    `FLEET_HOME` as root); Juval's test 2 (alternates); the cross-user script
    `docs/fleet-host/workspace-import-check.sh` and its SMOKE.md section; and
    Rich's fleet-host step, which existed to choose between 2a and 2b.
  - **What it doesn't settle: the uid itself.** The import no longer depends
    on it, but app-backend's SMOKE.md step 4 still needs the agent's uid to
    own `/work`. SQ7g1 makes the workspace as the service user (`azureuser`,
    uid unrecorded) and `AGENT_UID` defaults to 1000, so a mismatch stops the
    agent committing. That is a precondition of wiring the in-container
    runner, not of SQ7g; the `id -u azureuser` check moves there.
  - **Correction to Juval's price.** He priced 2b as +~0.5 d in squadra plus
    "a claude-skills change (the fleet-mode skill writes the bundle next to
    `outcome.json`)". `outcome.json` is written by the runner skill, which
    squadra scaffolds from `_templates/runner-skill.md` and app-backend keeps
    as its own copy (`.claude/skills/afk-slice-runner/SKILL.md`); no
    claude-skills plugin holds a runner. So the agent's side is squadra's
    template (row SQ7g5) plus app-backend's copy (Rich's coordinated change),
    and claude-skills doesn't change. Also found: `increment.json`
    (`IncrementContext`) carries no base, so today the agent can't name the
    bundle's base; SQ7g5 adds it.
  - **For Rich, before SQ7g2's exit sequence: commits on an exit with no
    bundle.** SQ7g0's Q1 ruling imports every exit's commits into the
    quarantine ref before removing the workspace, so a human keeps them.
    Under 2a the import read the workspace in whatever state the agent left
    it. Under 2b it can only import a bundle the agent wrote, and the runner
    writes it in its final act, so a crash, a timeout, egress-escalate's
    teardown or a relinquish usually leaves none, and removing the workspace
    then destroys those commits. The host can't write the bundle itself:
    that runs git in the workspace, which the contract forbids.
    - (a) Accept it. An exit with no bundle imports nothing, says so in
      `last_error` and the board comment, and removes the workspace. Commits
      survive only from runs that reached the final act. No cost.
    - (b) `runner-wrap.sh`'s exit backstop, running as the agent inside the
      container, writes the bundle when the runner left none, so a crash or
      non-zero exit still hands its commits over. A host-side stop (timeout,
      egress-escalate, relinquish) still loses them. ~0.25 d in SQ7g5; live
      only once the in-container runner is wired.
    - (c) (b), plus the supervisor has the container write the bundle
      (`compose exec`, as the agent) before stopping it. Covers all but a
      dead container. ~0.5 d more, and the exec reads the agent-writable
      compose file, which is SQ7h's ground.
    - Recommended by the recording session: (b).
    - **Juval consulted** (board-knowledge
      `sessions/2026-12-04-juval-no-bundle-exit-commits.md`, method mode,
      given the options without the recommendation). Rule (a) for SQ7g2,
      with the template writing the bundle on every runner-chosen exit;
      reject (c) (egress-escalate is the security-signal exit, `compose
      exec` reads the agent-writable compose file and pulls SQ7h forward,
      and an exec into a wedged container may not return); don't build (b)
      (it covers one exit, and `runner-wrap.sh` is still the host-pane
      script the in-container wiring will rewrite). If more commits must
      survive later, (d): a wrapper checkpoint that writes the bundle during
      the run whenever the branch tip moves, in its own loop, at the
      in-container runner's wiring (~0.25–0.5 d). (e), a contained exporter
      container at exit, held (~1–1.5 d, new containment surface). He
      corrects (a)'s "No cost": the cost is Relinquish's promise, so the
      comments must stop making it unconditionally. Why timeout can't be
      covered at exit: the heartbeat is the wrapper's, so a timeout means
      the wrapper itself died or hung. Side note: a hung claude under a
      healthy wrapper never goes stale; he read only the heartbeat path, so
      there may be a wall-clock cap elsewhere. Blocking question: has Rich
      ever continued from a reaped or escalated Attempt's leftover worktree?
    - **Rich's ruling, 2026-12-04.** Blocking question: no ("I've never used
      Squadra. I'm still in development."), so (d) waits on its trigger: the
      first time a human looks for the commits of an exit whose `last_error`
      says none were handed over. **Juval's decision adopted as written:**
      (1) SQ7g2 takes (a): on no bundle the import still deletes the ref
      first, returns `None`, `last_error` records it, the comment says no
      commits were kept, and the workspace is removed; Juval's no-bundle and
      same-key tests join SQ7g2, and Eric gives the no-bundle wording.
      (2) SQ7g5's template writes the bundle on every runner-chosen exit;
      `runner-wrap.sh` leaves SQ7g5. (3) (b) and (c) are not built. (4) (d)
      waits on its trigger, in the in-container runner's wiring (no row; the
      wiring itself has none). (5) SQ7g0's Q1 is re-ruled: every exit
      imports its handed-over bundle, not its commits (N42).
  - **Rows.** SQ7g2 rewritten for 2b and the no-bundle ruling (~2.25 d);
    SQ7g5 added for the agent's side (~0.5 d); SQ7g's transport and
    acceptance lines updated; SQ7g1 changes only the class name. SQ7g1–SQ7g3
    and SQ7g5 total ~5.25 d, SQ7g4 floating.

- N44 (SQ7g1, the Workspace and where it lives): **each Attempt's `/work` is
  now a standalone repository in `<FLEET_HOME>.workspaces`, made at a recorded
  base commit; the worktree vocabulary is retired.** `workspace.py`,
  `BundleWorkspaceAccess`, `remove_workspace`, `delete_quarantine`,
  `workspace_dir` and its refusals, `status.json` `workspace`, `--workspace`,
  `FLEET_WORKSPACE` on every compose call and in `runner-wrap.sh`, glossary
  Workspace, ADR-0002 addendum §2.
  - **First hour, fact 7 confirmed** (grep): `ComposeSandbox.launch` is `up -d
    --build` with no command, nothing in `src/` calls `sandbox.exec`, and
    app-backend's agent is `sleep infinity`. Nothing live has a workspace or a
    quarantine ref; only `FLEET_HOME`'s old linked worktrees remain.
  - **Facts verified** (git 2.56.0, macOS, hermetic): fact 1 by a control
    test (a plain local clone shares object inodes with `FLEET_HOME`; the
    `--no-hardlinks` workspace shares none, Juval's test 4); fact 2 by
    finalize against a standalone workspace (a human's branch of the same name
    survives; `update-ref -d` on an absent ref exits 0); fact 5 (the checkout
    and remote removal run only inside `create`).
  - **Eric named the base record** (`/ask-eric` by hand; board-knowledge
    `sessions/2026-12-04-eric-sq7g1-base-commit-record.md`, uncommitted, Choice
    blank): the **base commit**, file `fleet_root/<item>/base-commit`
    (`BASE_COMMIT_FILENAME`), seam `write_base_commit` (dry-run
    `_dry_run_write_base_commit`), and a `BaseCommit(sha)` Whole Value at the
    readers that refuses a ref name. He also named **`increment.json`'s field
    `base_commit`**, so SQ7g2 asks Eric only for the bundle's filename and the
    no-bundle wording. His test (origin/main advances after the claim; the
    count runs from the base commit) is in `test_workspace_git_dir.py`.
  - **Recorded choices.**
    - The base commit sits beside `claimed-at`, not in `status.json`: the
      supervisor never creates `status.json` (only `runner-wrap.sh`'s `increment
      init` does). Order: `fetch_base` → `write_base_commit` → `create`, so a
      workspace exists only if its base commit was recorded first.
      `WorkspaceAccess` is `read_base` (a read, passed through under dry-run),
      `fetch_base` and `create`.
    - Dry-run `fetch_base` logs the would-be fetch and reads `origin/<base>` as
      `FLEET_HOME` holds it; if never fetched, it plans with git's null object id
      so the claim is still reported (every write it would feed is absorbed).
    - `prune_worktrees` is deleted, not kept for a release: a README upgrade
      line tells the operator to `git worktree prune` `FLEET_HOME` once.
    - `_retry`, `_escalate` and `_relinquish` tear the sandbox down, then
      `remove_workspace` unconditionally (it's idempotent), where `archive` was
      gated on a status. SQ7g2 puts the import and manifest steps in front.
      Until then an exit removes without importing (harmless by fact 7).
      `_escalate_egress` still leaves the workspace in place (SQ7g2).
    - No recorded base commit reads as no commits (fail closed). `create`
      refuses an existing path and removes what a failed create made.
    - The location refusal runs after the gather (it needs the claimed tag and
      the status) and before any action. `supervisor.main` now reports a
      refused `status.json` as `status file refused: …` (exit 1), not a
      traceback. The disjointness rule also holds the default (a `FLEET_ROOT`
      inside `<FLEET_HOME>.workspaces` is refused).
    - `FleetHome` is a `NewType` in `git_host.py`, used so far only by
      `default_workspace_dir`; SQ7g3 types `work_dir` with it.
    - Board comments: "worktree archived" → "workspace removed" (the first half
      of Eric's wording). SQ7g2 adds the quarantine-ref clause and the
      no-bundle variants.
  - **Left for later units.** The push paragraphs in `git_host.py`,
    `remote_auth.py` and README § Host-side git hardening (SQ7g3, fact 6; N41's
    (b) push tests still pin them, now against a workspace). The glossary's
    Relinquish entry ("archives the worktree") and ADR-0002 addendum §3 (SQ7g2).
    The runner-skill template's "worktree" wording and README's runner-skill
    lines (SQ7g5's template). The addendum carries §3 and §1 as one-line
    placeholders.
  - **For Rich, a coordinated app-backend change (not written here):** in
    `.squadra/compose.yaml`, rename `FLEET_WORKTREE` to `FLEET_WORKSPACE` in its
    required form `${FLEET_WORKSPACE:?…}`, and drop "per-slice" from the comment.
    Nothing breaks meanwhile (fact 8): `..` still resolves to the workspace.
  - **Found, not fixed (in-container wiring):** `status.json` is written only by
    `runner-wrap.sh`, and nothing runs it in the contained flow, so a contained
    claim has no status file today. The recorded `workspace`, the location
    refusal and the Attempt numbering only bite once the in-container runner
    writes it; until then each claim is Attempt 1 (SQ7g2's same-key test covers
    the quarantine ref this reuses).

- N45 (PR #80's review fixes, Juval's approach): **a problem with one
  Increment stops at that Increment; teardown is one verb keyed by the project
  name; and the host's claim record will be the only source of branch,
  workspace and Attempt.** `/code-review` of PR #80 found six important
  defects, one pre-existing, and two `CLAUDE.md` breaches (Claude trailers on
  the commits and in the PR body). Rich: "If he is okay with them, then I am
  okay with them" and, after three `/ask-juval` sessions (board-knowledge
  `sessions/2026-12-04-juval-pr80-review-fixes.md`,
  `2026-12-05-juval-agent-writable-host-state.md`,
  `2026-12-05-juval-compose-teardown-approach.md`), "Go with Juval's approach
  and make the fixes in PR #80" (2026-12-05).
  - **Juval's rule:** only fleet-wide problems (config validation, the fleet
    stamp, one fleet per repository) stop the tick. Built in #80: a refused
    `status.json` (pre-SQ7g or malformed) and a claimed record the exits must
    not act on each set that item aside (`RefusedIncrement`, logged every
    tick, no facts read, no action); a refused claimed ACTIVE item still counts
    against the cap. A tick-wide refusal would have let one agent stop the
    fleet by writing one bad path, once the runner writes `status.json`.
    Juval's "one poisoned item" fixture is in `test_supervisor_lifecycle.py`.
  - **The traversal (found by Juval reading the code):** the old guard checked
    `status.workspace`, but the exits remove `workspace_dir / <status.branch>`.
    `"branch": ".."` would have removed the directory holding `FLEET_HOME`.
    `workspace_record_refusal` now checks the removed path: one component
    directly under `workspace_dir`, not `.`, `..`, empty or NUL.
  - **One teardown verb:** `SandboxAccess.teardown(project: str)`, no compose
    file in its type; `DeterministicCleanup` takes it as a required
    `teardown=` (one `ComposeSandbox` backs both in `build_seams`). Only
    `launch` reads the compose file (with `FLEET_WORKSPACE`); `ps`, `logs`,
    `down` and `exec` are `compose -p <project>` with no `-f` and no workspace
    env, run from `/` with `COMPOSE_FILE` dropped, since compose without `-f`
    looks for a file in the working directory and its parents. Juval: the
    agent can write the compose file today, so a teardown gated on it is a
    teardown the agent controls. Whether `-p` without `-f` removes the whole
    project on the fleet-host's compose is unverified: SQ10's entry condition.
  - **Also in #80:** `create` fails closed on an `OSError` (finding 5); a
    failed create, a refused claim and a failed launch undo the claim's setup
    (teardown after a launch, the workspace, the base commit through a new
    dry-run-wrapped `remove_base_commit` seam), so the next claim of the same
    Attempt isn't refused (finding 7); every teardown and workspace removal
    logs a failure (findings 3 and 4, until SQ7g2); README upgrade note
    corrected (finding 2: the compose rename is the whole consumer change for
    now; `runner-wrap.sh`'s unset-variable message names the variable).
  - **Moved, not built here:** findings 3 and 4's resumable exit to SQ7g2,
    with its release gate; the claim record, the one channel for per-Attempt
    facts, Juval's four-condition test, the fleet-host teardown check and the
    uid question to SQ10 (new row: the wiring had none). SQ7h's host-held copy
    now waits on that check failing; its bind guard also refuses `fleet_root`.
  - **For Rich, unchanged in substance:** app-backend's `FLEET_WORKSPACE`
    rename (N44) is the whole consumer change; it no longer has to hold for
    `ps`/`down`, which don't read the file.
  - **Left open:** the `CLAUDE.md` breaches need a rebase and force-push of
    `feat/board-writes` and a PR body edit, which need Rich's go-ahead.
  - **Second review (2026-12-06, after #80 merged; built in its follow-up PR).**
    A second `/code-review` found no new important defect and four nits; Juval
    (board-knowledge `sessions/2026-12-06-juval-pr80-second-review-nits.md`)
    and Eric (`2026-12-06-eric-status-workspace-field-wording.md`) were
    consulted, and Rich said go ahead with the fixes.
    - **A4, finding 7 reopened by a path the N45 fix missed:** a board error in
      the claim's context read, or an `OSError` writing `increment.json`, left
      the workspace on disk, so `create` refused the same Attempt's path every
      tick. The context is now read before `fetch_base` (a board error ends the
      tick before any host write), and a failed context write undoes the claim
      setup like a failed create.
    - **A1:** `create`'s existence probe and `mkdir` share one `OSError` guard;
      a path it can't see is never removed. A missing `git` and an unguarded
      `_write_base_commit` stay as they are: both fleet-wide, both fail before
      any workspace exists. The docstring no longer promises `create` never raises.
    - **B, a gap SQ7g2's verification can't close:** the clone carried
      `FLEET_HOME`'s local HEAD branch and tags into the workspace, so a human's
      unpushed commit on a local `main` would descend from the base and pass the
      import's verification as the agent's. The workspace is now `git init`
      plus a fetch of the one base commit from `FLEET_HOME` (no tags, no
      `FETCH_HEAD`, no remote ever added), Juval's (ii); the create fails closed
      unless `HEAD` is the base, no remote is listed and the Attempt's branch is
      the only ref. Juval's three assertions (only `refs/heads/<branch>`, the
      unpushed commit's object absent, no shared inode) pass on git 2.56;
      checked against the old clone, which fails the first.
    - **C:** the default stays beside `FLEET_HOME`'s resolved path (a
      symlinked `FLEET_HOME` keeps the per-Attempt copies on its target's
      volume); README, scaffold, `default_workspace_dir` and ADR-0002 now say
      so. Juval's blocking question (is the fleet-host's `FLEET_HOME` a
      symlink?) answered from `docs/fleet-host/cloud-init.fleet-host.yaml`:
      no, as provisioned (`/opt/squadra/app-backend`, a plain directory, no data
      disk), so wording only; not checked on the live VM (deallocated).
    - **Nit 3 (Eric):** README's `status.json` `workspace` row says who writes
      it (`squadra increment init`, when the runner starts), that nothing does
      in the contained flow yet and that the fleet never deletes that path;
      `runner-wrap.sh`'s header no longer says the supervisor sets
      `FLEET_WORKSPACE`. No *Claim record* glossary entry before SQ10 (row SQ10).

- N46 (claude-skills T2-D9 (2), Eric's ruling on build-by-layers): **a
  vertical increment need not change a service.** Under layer pulses
  (N39) the layer rows build every service, and the behaviour becomes
  observable only when the last row lands: a claude-skills `Behaviours` row,
  which merges an end-to-end test and touches no service. Vertical's
  meaning stays. GLOSSARY.md gains one note under _Vertical_, word for word
  from Eric (board-knowledge `sessions/2026-12-04-eric-t2d8-pulse-vocabulary.md`,
  section 2). Glossary text only: squadra's code never reads Vertical. No
  GLOSSARY-SETTLED row changes; Increment's row (settled 2026-10-06) still
  holds.

- N47 (claude-skills T2-auth and T2-auth-record, 2026-12-07): **parallel
  hosts ruled (i′); the claim becomes one board verb; the attempt budget
  counts failures; one agent PR author per trust domain.** Rich ruled on
  2026-12-07 and adopted each advisor text as written. Sources, in
  board-knowledge `sessions/`: `2026-12-07-juval-parallel-hosts-claim-contract.md`
  (sections 3 and 4), `2026-12-07-eric-claim-lease-rehost-terms.md`,
  `2026-12-07-juval-escalated-charged-attempt-budget.md`,
  `2026-12-07-eric-agent-pr-author-naming.md` and
  `2026-12-06-juval-github-app-host-switching.md`. No code in this note;
  rows SQ12–SQ15 carry the work. **N56 replaces parts of this note:** the
  credential revocation, the contract lines and "per-tick renewal". ADR-0007
  has the current text.
  - Code facts at `9030cf3` (claude-skills T2-auth). The tick model is
    unchanged (oneshot per tick). A claim is Status → ACTIVE, label
    `<prefix>claimed`, then a `Claimed` comment (`supervisor.py:1075-1138`).
    There is no atomic claim, so two hosts on one fleet double-claim. Host B
    relinquishes A's withdrawn items (`engines.py:400-401`) and finalizes
    A's done items as attempt 1 (`supervisor.py:740-744`). Branch names
    collide. `install-units` checks the local host only.
  - The ruling (Juval's section 4, with Eric's five renames: `release` →
    `end_claim`, move → rehost, host lock → fleet lease, `Lost` → `HeldBy`,
    "trust domain" always in full). A fleet runs on exactly one host at a
    time. A fleet lease on the board enforces this, and a named operation,
    rehost, transfers it. The claim of an Increment is a single board verb,
    `claim(increment, holder) -> Claimed | HeldBy(other_holder) |
    AttemptBudgetExhausted`. Its holder is (fleet name, host id), and the
    attempt number is derived from the board. An Engine acts only on
    increments whose claim's holder is this host's holder of this fleet.
    FLEET_MAX_RUNNERS is per holder: this fleet's runner cap on this host.
    The board is the only shared state; fleet_root is a host cache.
    Deferred: (ii), one fleet on several hosts with a lease per item, built
    behind `claim` with no contract reopened. Triggers: the oldest queued
    item waits for a sustained period while the host is at its runner cap
    and saturated, a larger host has been priced and ruled out, and the
    wait is not explained by pending PR approvals or by the GitHub API
    budget; or items at the same time need capabilities no single host
    provides. Deferred indefinitely: (iii), several fleets on one
    repository. N34 (A′) and SQ5g2 stand; (iii) is considered only for a
    named case that needs two concurrent configurations on one repository
    and that (ii) with routing can't serve.
  - The contract, on the board ResourceAccess: `claim(increment, holder)`;
    `end_claim(increment, holder, ending)`; `holder_of(increment) -> Holder
    | None`; `hold_fleet(holder) -> Held | HeldBy(other, last_renewed)`;
    `surrender_fleet(holder)`. The parameter is `ending`, not `reason`
    (`RolledBack.reason` is free text). The endings are a closed set:
    Finalized, Reaped, Escalated, Relinquished, Rehosted. The `Claimed`
    comment record (`domain.py:184`) gains `holder` and `attempt`, and
    `claim` returns it: one class, not two. A rolled-back claim is undone,
    not ended: it starts no Attempt, and its number is claimed again. The
    host id is configured once per host (for example in
    `~/.config/squadra/`), never in `squadra.toml`, and is stamped into
    fleet_root as a check. A rehost ends A's fleet lease and revokes A's
    live key in one operation: at most one live key per host id.
  - The attempt budget (Juval, names by Eric). An Attempt is charged to the
    attempt budget if and only if it ran and ended in failure (Reaped or
    Escalated). The charged count is the number of distinct Attempt numbers
    whose ending is Reaped or Escalated, derived from the board. The budget
    is compared with the charged count, never with the attempt number,
    because a rehost advances the number without a charge. A claim the
    fleet declines because the attempt budget is exhausted is not an
    Attempt: it writes `AttemptBudgetExhausted(charged, attempt_budget)`,
    which names no Attempt, and no ending. The records that are not endings
    are Claimed, RolledBack and AttemptBudgetExhausted. Every ending names
    the Attempt that ended, n, never n + 1 (today `EscalateExhausted`
    writes n + 1). Escalated carries a cause, exhausted or egress-denied;
    both are charged. A fresh budget for a reopened egress-denied item
    would be a separate ruling. Property test: for every history with no
    Rehosted ending, the board-derived charged count equals today's
    `status.attempt` at every claim and every failure decision.
  - Must do now (SQ14), Juval's items in Eric's words. (1) The claim is one
    adapter verb; the supervisor stops calling set_state, add_tag or
    add_comment to claim, and the `HeldBy` stand-down comes before
    `sandbox.launch`. (2) Every Claimed record names its holder. (3) The
    attempt number and the charged count come from the board. (4) An
    Engine acts only on its holder's increments: the relinquish, finalize
    and reap branches, the PROVISIONING classification and cap counting
    (`supervisor.py:1215-1217`). An item with another holder is foreign
    and left alone. (5) The fleet lease is a lease record (scope, holder,
    acquired_at, renewed_at), with scope fleet only for now. (6) A rehost
    re-stamps the holder on the items it hands over through `end_claim`
    and `claim`, never through direct writes. (7) The README defines
    FLEET_MAX_RUNNERS per holder.
  - Must not do now. Put the host into the fleet name, tag prefix, compose
    project or branch template. Write "one host at a time" into the Fleet
    glossary entry (it goes in ADR-0007). Infer ownership from "has my tag
    and is ACTIVE" (`engines.py:400-401, 457-461, 510-514`). Make a rehost
    depend on copying fleet_root. Build item-scope leases, per-tick
    renewal, expiry-based takeover of foreign items, a host registry or
    cross-host reaping. Pick the arbitration mechanism in the Manager.
  - Open, for SQ14 before the lease record's format is frozen (Juval): can
    an App installation token make a conditional write on GitHub (a
    Projects v2 field, a label or an issue comment) that fails when the
    current value isn't the expected one? Yes: one conditional write per
    lease. No: a server-ordered tie-break (the earliest Claimed record
    wins) after a settling read-back, and the `HeldBy` stand-down is
    needed now even for the fleet lease.
  - PR-stage Attempts stay undecided until SQ7g2 designs the
    review-response path. Juval's two cases are in his section 3.
  - Agent PR author (claude-skills T2-D13). Each trust domain (the owner of
    a repository and its board) has its own agent PR author: an App for an
    org, a machine user, or the user's own account with a PAT. A host
    holds credentials for one trust domain, and each host has its own
    credential. squadra gets its token from a credential Utility and never
    falls back to `gh`'s own login. The term enters this glossary only if
    squadra's code names it.
  - Glossary and ADR before code (SQ12). New entries: Host, Holder, Claim,
    Fleet lease, Rehost (Eric's drafts). Attempt amended with Juval's text
    and Eric's "declined". Relinquish fixed: "removes the Attempt's
    workspace"; "(carries a claim whose holder is this fleet on this
    host)"; "ends the claim last (`end_claim`, Relinquished)". Fleet stays
    as it is. "Claim budget" (`cap - inflight`) and "attempt budget" are
    always written in full, never "budget". `Escalated`'s "retry budget"
    (`domain.py:225`) becomes "attempt budget", and `Escalated.cap` becomes
    `attempt_budget` (code, SQ14).
  - Finding: `squadra init --check` writes `runner-skill.md` and
    `cleanup-skill.md` when they are missing, because `_cmd_init` scaffolds
    (`cli.py:231`) before it checks (`cli.py:243`). The README says the
    check writes nothing. A check shouldn't write (SQ15).

- N48 (ledger sync with claude-skills, 2026-12-11): **SQ13 is one gate at
  the transport, covering every squadra process; a fleet spanning two trust
  domains is refused.** The sync audited this ledger, `verb-contract.md` and
  the glossary against claude-skills' design-to-board, t2-decomposition and
  wayfinder-port ledgers, its glossaries and its `plugins/` call sites
  (handoff `handoffs/SQ11-pre-ledger-sync.md`). Every `squadra board` verb,
  flag, exit code and JSON field claude-skills relies on exists; its 235
  design-to-board tests pass against `main`. Rich ruled:
  - The two-trust-domain refusal (claude-skills T2-D13 (1)), missing from
    N47, joins SQ13 as (e).
  - SQ13's scope: Juval's text adopted as written (board-knowledge
    `sessions/2026-12-11-juval-sq13-credential-gate-scope.md`). It corrects
    his 12-06 gate, which named only (a): once the Utility puts a token in
    squadra's environment, `compose up` inherits it (`sandbox.py:158`), and
    the compose file comes from the base branch agents write to, so (a) and
    (b) are one gate. (a) sits in the transport, not a guard in `start`, so
    it covers `squadra board` (design-to-board, a Claude session, is an
    agent process under T2-D15 (2)) and `init --check` (which then checks
    the principal the fleet runs as). Credential configuration lives on the
    host, never in `squadra.toml`. Row SQ13 carries the parts, the order and
    the acceptance test. Once SQ13 lands, design-to-board's `squadra board`
    calls need the fleet credential configured on Rich's Mac.
  - Juval's blocking question, answered no (2026-12-11): the sandbox's
    `main` CODEOWNERS covers neither `/.squadra/` nor `/squadra.toml`, so an
    App-authored PR could change the compose file the credential-holding
    host runs. Both paths join T2-r5's dependencies (claude-skills). Editing
    the sandbox is Rich's admin step (T2-D15 (5)); nothing in squadra.
  - "squadra delivering through merges" (claude-skills DB-D23, T2-r5) gets
    no row now. If T2-r5 finds squadra can't, the gap comes here as a row.
  - Rows: SQ15 also fixes `cli.py:200`'s `board` help, which leaves out
    `partial-items`; new SQ16, `init` ignores `FLEET_HOME`.
  The corrections (verb contract, the seam doc's `[board]` example, N39's
  pointer, PR numbers in the log) and claude-skills PR #58 are in the session
  log row "Ledger sync (claude-skills)". SQ11 takes N49.

- N49 (SQ11, the fleet-host's layout for many fleets, 2026-12-11): **each
  fleet is one env file and three sibling directories under
  `/opt/squadra/fleets/`; the host goes GitHub-only; per-fleet inputs reach
  the unit through one file.** Handoff `handoffs/SQ11-fleet-host-layout.md`.
  Sources, in board-knowledge `sessions/` (uncommitted, Choice filled):
  `2026-12-11-juval-fleet-host-layout.md` (with two follow-ups),
  `2026-12-11-juval-ado-support-board-seam.md` and
  `2026-12-11-eric-fleet-host-names.md`. No code; rows SQ17–SQ19 carry it.
  N47 is not reopened.
  - **Facts checked** at `d57b3cd`. The handoff's facts 1–12 hold. Fact 1
    omits `FLEET_VENV` and `FLEET_USER`. SQ7i's sites moved
    (`constants.py:57`, `runner-wrap.sh:71`). Missed by fact 6: the ADO
    adapter takes its organization and project from per-OS-user
    `az devops configure` defaults (`board.py:747`), which activate writes
    once, for one fleet. `_build_ado` passes neither (`board.py:658`) and the
    WIQL is project-wide (`board.py:321`), so two ADO fleets on one host
    would claim from whichever project was set last, unreported (Juval).
    goss's dry-run tick runs as root (`systemd-run` with no `User=`) and
    clones a missing `FLEET_HOME` (`cli.py:286`). The secret names are
    overridable per process but not rendered. The VM was not started.
  - **The layout** (Juval, adopted as written; names by Eric):
    `/opt/squadra/` keeps the host-wide `venv/`, `PINNED_VERSION`,
    `PROVISIONED`, the activate script and `fleet-host.env` (per host only:
    `FLEET_KEY_VAULT`, `FLEET_VENV`, `FLEET_USER`). `fleets/` holds every
    fleet's data and is the only mount point a data disk would need:
    `<name>.env`, `<name>/` (the fleet home), `<name>.workspaces/`
    (unchanged) and `<name>.fleet-root/`. The host id and the credential
    source live in the unit user's `~/.config/squadra/config.toml`
    (`[host] id`). The venv and the version pin, Key Vault, Docker and one OS
    user stay host-wide, so a host is upgraded, never a fleet. app-backend
    moves to `/opt/squadra/fleets/app-backend` before its first live tick
    (free now: nothing is live). Flat siblings need no squadra change:
    `FLEET_NAME_PATTERN` allows no dots, so no sibling can collide.
    `<name>.env` carries no name, home or root: the filename is the name,
    activate derives the rest and refuses a `FLEET_HOME` whose basename isn't
    the name. Configuration sits on the data volume because a disk that
    didn't mount then fails the unit closed (Juval). The layout goes in an
    ADR-0002 §11 addendum, not ADR-0007.
  - **Eric's scopes:** per fleet (the same on every host: `squadra.toml`, the
    board), per holder (this fleet on this host, made fresh by a rehost:
    fleet home, fleet root, workspaces, units, `<name>.env`, runner cap) and
    per host (host id, credential, Key Vault, Docker, OS user, venv,
    `fleet-host.env`). The test: what a rehost does to the item.
  - **Rich's rulings, 2026-12-11, one at a time:**
    1. The data disk: by Juval's measurement rule, taken at the VM start
       SQ10 already needs (row SQ10). Comfortable headroom: none now, the
       next fleet or a threshold is the trigger; tight: mount one at
       `/opt/squadra/fleets` before the first live run.
    2. The second fleet: "Moot: going GitHub-only". gswa-backend moves to
       GitHub in the `genshift` organization (Rich is its admin), and no ADO
       fleet lands on this host. Rich had asked for a strategy pattern for
       board access instead of building ADO support. Juval: it exists
       (`BoardAccess`, `PROVIDERS`, ADR-0001, the contract suite), and ADO
       is its first implementation. So the seam stays, the ADO adapter is
       frozen as-is (README says so) until SQ14, and SQ14 removes it if no
       ADO-board fleet is planned then. Juval's C1 (ADO board identity in
       `squadra.toml`) and C1-min are not built. The repository migration
       itself is Rich's, outside squadra.
    3. Eric's names: `.fleet-root`; keep `fleet-host.env`, per host only,
       with activate refusing a per-fleet key in it and a per-host key in a
       fleet's file (`host.env` rejected: it would invite a `HOST_ID=` that a
       cloned VM copies); `fleets/<name>.env`, never `fleets.d/`; strike
       Fleet's "fleet host" sentence at SQ12 ("fleet-host" names only the
       VM kind `docs/fleet-host/` provisions, individual VMs go by their
       Azure name); rename `FLEET_APP_REPO_URL` → `FLEET_REPO_URL`, with the
       doc fixes (fleet home is not the "target repo"; `FLEET_MAX_RUNNERS` is
       the runner cap, per holder, not the "claim budget").
    4. After `/ask-juval` on both: Host (revised), Fleet home and Fleet root
       join SQ12, Fleet root with Juval's note (until SQ7i, the default
       without an explicit `FLEET_ROOT` is inside the fleet home). ADR-0007
       says fleet_root is "host-local, never shared, never copied by a
       rehost": a refinement of N47's "cache", whose claim records exist
       nowhere else while their Attempt runs.
    5. Juval's layout and provisioning rewrite as written (SQ18), and his
       code rows as changed: C3 (SQ17), C2 (SQ19), SQ7h's guard as an
       allowlist.
    6. Juval's blocking question (CODEOWNERS on gswa-backend's `main` on
       GitHub `genshift` for `/.squadra/` and `/squadra.toml`): "Both". Rich
       adds them before the first live run, and SQ7h's allowlist also lands
       before it, beside SQ13.
  - **Rows.** New: SQ17 (C3 and the rename, ~0.75 d), SQ18 (provisioning,
    the ADR-0002 §11 addendum, doc fixes, ~1–1.5 d), SQ19 (C2, ~0.5 d).
    Changed: SQ7c (GitHub half folds into SQ13 at its trigger, which the
    move fires), SQ7h (allowlist, before the first live run), SQ7i (split:
    fleet-host location settled, code half keeps float), SQ10 (the
    measurements; one OS user), SQ12 (the entries above), SQ13 (host config
    location; SQ7h and CODEOWNERS beside it), SQ14 (ADO's fate, the
    `host-id` stamp). Before gswa-backend's first live run: SQ7g2, SQ13,
    SQ7h, SQ17, SQ18 and Rich's CODEOWNERS. SQ19 before any second fleet.

- N50 (SQ7g2 refresh, 2026-12-14): **SQ7g2 splits into SQ7g2a (the import)
  and SQ7g2b (the resumable exit and N47's endings), with SQ12 between them;
  the review-response path leaves for SQ20; a review answer is a fresh
  Attempt.** Handoff `handoffs/SQ7g2-pre-refresh.md`. Sources, in
  board-knowledge `sessions/` (uncommitted, Choice filled):
  `2026-12-14-juval-sq7g2-refresh-scope.md` and
  `2026-12-14-eric-sq7g2-names-and-texts.md`. No code. The refreshed
  `handoffs/SQ7g-workspace-import.md` (section "SQ7g2 · split", with a
  "Refreshed 2026-12-14 (N50)" paragraph) is what the build sessions use.
  - **Drift checked** at `2dba8a9`. The handoff's eleven items held, except
    item 11: `increment.json`'s `base_commit` was already named (N44), so only
    the bundle's filename and the no-bundle wording were owed. Missed by the
    list: facts 1, 2, 5 and 8 of the SQ7g handoff are history (the workspace
    is `git init` plus a one-commit fetch; `delete_branch` is gone; finalize
    deletes one Attempt's ref, `cleanup.py:149`, not the Increment's;
    `FLEET_WORKSPACE` is passed at launch); timeout has no code of its own
    (`engines.py:540–543` routes it through `_retry_or_escalate`, tearing down
    twice, with "container exited" as its evidence); in the contained flow
    nothing writes `status.json`, so every Attempt is 1 and `last_error` is
    written nowhere; ADR-0002 §2's "every exit short of finalize removes the
    workspace" is false for egress-escalate; N41's test is
    `test_b_the_commit_count_still_reads_the_workspace_and_runs_nothing`;
    `dry_run.py` still says "clone"; `manifest.py` reads `outcome.json`
    following symlinks (`is_file`, `read_text`; found, not ruled; since
    ruled into SQ21, N53); Eric's
    10-29 clean-restart sentence and his 12-07 "charged = Reaped" draft both
    disagree with N47 as ruled.
  - **Juval** (method, blind): priced the whole at ~3.4 d (the resumable exit
    ~0.9 d), so split. SQ12's "before any code" covers code that writes N47's
    words: SQ7g2a writes none, SQ7g2b several. Exit triggers onto N47's
    endings: retry → Reaped; escalate → Escalated (exhausted); egress →
    Escalated (egress-denied); timeout is an edge (Reaped or Escalated); the
    at-claim escalation is a declined claim, not an ending. n not n + 1 and
    the declined-claim record land in SQ7g2b, not SQ14: the new texts name
    `<item>/<n>`. The resumable exit stores the decided ending, outranks every
    decision (`pending_exit` replaces `teardown_failed` and `SweepLeak`) and
    writes the ending last through one function; "gated on the workspace
    being present" retires. One source for the attempt number
    (`view.facts.attempt`) until SQ14; the same-key test plants `<item>/1`.
    Fleet root outside `FLEET_HOME` is pinned by one test (absolute bundle
    path). A rehost must drain pending exits first (SQ14). Exhaustion can't
    fire in the contained flow until SQ10's claim record lands.
  - **Eric** (method): `commits.bundle`; the pending exit
    (`pending-exit.json`, not "marker"); the manifest read
    (`manifest-read-<n>.json`); `CommitsKept = QuarantinedTip |
    NoCommitsKept(cause)` with a closed `NoCommitsCause` ("no bundle handed
    over" kept as N43's search string); `Ending`, `_end_claim`, `ExitStep`,
    `evidence_of(edge)`; `_escalate_at_claim` → `_decline_claim`; every board
    text `fleet: <ending> — Attempt n … <commits clause>`, "attempt budget"
    not "retry cap", no clean-restart recipe, no egress host on the board,
    Relinquished "sandbox torn down"; the Quarantine ref entry rewritten
    ("an attempt number can be claimed more than once"). SQ7g2a enters only
    Quarantine ref; SQ12 merges three Attempt sources into one entry.
  - **Rich's rulings, 2026-12-14, one at a time:**
    1. SQ12's order: "Between the halves". SQ7g2a → SQ12 → SQ7g2b.
    2. The exit record (does the manifest read carry `commits_kept` and
       become `exit-<n>.json`?): "Leave it to SQ7g2b + Juval".
    3. Eric's names and texts: "Confirm as given", including "sandbox torn
       down" over the 10-29 "sandbox stopped".
    4. The review-response path: "Fresh Attempt + SQ20". A review answer is a
       fresh Attempt; once its PR opens, a PR-stage Attempt is held by the
       fleet with no host. This closes N47's open item for SQ14.
    5. "First live run" means an agent completes an Increment, so SQ7g5 and
       SQ10 join N49's list. Before gswa-backend's first live run (after its
       move to GitHub `genshift`): SQ7g2a, SQ7g2b, SQ7g5, SQ10, SQ13, SQ7h's
       allowlist, SQ17, SQ18 and Rich's CODEOWNERS. (N53 adds SQ21.)
  - **Rows.** SQ7g2 split; new SQ7g2a (~1.55 d), SQ7g2b (~1.85 d), SQ20
    (unpriced). Changed: SQ7g3 and SQ7g5 depend on SQ7g2a only; SQ10 on
    SQ7g2b (and Juval's attempt-number finding); SQ12 (after SQ7g2a, before
    SQ7g2b; the Attempt merge and `max_attempts`); SQ14 (the PR-stage ruling,
    `_end_claim`, a rehost drains pending exits, the host in the texts);
    SQ18 (quarantine refs go with an uninstalled fleet home).

- N51 (SQ7g2a, the import and its verification, 2026-12-14): **an exited
  Attempt's bundle is imported into its quarantine ref in `FLEET_HOME`, and its
  commits are counted there against the recorded base commit; the host never
  opens the workspace as a repository.** `BundleWorkspaceAccess.import_commits`,
  `CommitsKept = QuarantinedTip | NoCommitsKept(cause)`, the verification Engine
  `verify_quarantined_tip`, `commits_present` counted in `FLEET_HOME`, the
  dry-run import, finalize deleting every `refs/squadra/quarantine/<item>/*`,
  the glossary's Quarantine ref entry and settled row (Eric's 2026-12-14 text,
  verbatim), ADR-0002 addendum §3. Nothing cut.
  - **Facts verified** (git 2.56.0, macOS, hermetic): `git fetch <bundle>
    refs/heads/<branch>:<quarantine ref>` lands only that ref, whatever else the
    bundle lists (another branch, a `refs/squadra/*` ref aimed at another
    Attempt's key), and leaves `FETCH_HEAD` as it was with
    `--no-write-fetch-head`; a branch the bundle lacks exits 128, a prerequisite
    `FLEET_HOME` lacks exits 1; `git bundle list-heads` runs outside a
    repository; `for-each-ref refs/squadra/quarantine/7/` doesn't match item
    70's refs. The five marker keys (`core.fsmonitor`, `core.sshCommand`,
    `uploadpack.packObjectsHook`, `core.pager`, `diff.external`) set in the
    workspace's config never fire during an import (test). Mutation check: with
    `O_NOFOLLOW` and `follow_symlinks=False` removed, both symlink tests fail.
  - **Recorded choices.**
    - The signature is `import_commits(item_id, attempt, branch, workspace)`.
      Eric's `import_commits(attempt)` names the contract; the item, the branch
      and the workspace come from the Manager with the number, since nothing
      below it reads the status file (N50). `fleet_root` is a required
      constructor keyword (no default that could assume it inside
      `FLEET_HOME`), and `geteuid` an injected seam, so the suite passes as
      root too.
    - `QuarantinedTip`, `NoCommitsKept`, `NoCommitsCause` and `CommitsKept` live
      in `workspace.py`, beside `quarantine_ref` and `BaseCommit`, as the
      `WorkspaceAccess` contract's result. SQ7g2b's code list puts `CommitsKept`
      and `NoCommitsCause` in `domain.py`; it may move them when its ending
      records require `commits_kept`. `QuarantinedTip` refuses anything but a
      full object name, like `BaseCommit`.
    - `NoCommitsCause` keeps Eric's four phrases. A failed ref delete, a failed
      copy on the host's own disk, a failed fetch and a tip that isn't a commit
      are all `IMPORT_FAILED`; a fetch or tip failure deletes the ref again, so
      a no-commits outcome never leaves an unverified ref behind. (Superseded
      by N52: the import deletes no quarantine ref; it fetches into a scratch
      ref and writes the quarantine ref only with a commit.)
    - The root refusal comes first, before the ref delete (the handoff's
      order): as root nothing in `FLEET_HOME` is written, and a ref left under
      the number can't verify, because the verdict reads only what the import
      returned.
    - The copy guards more than the handoff asked: the workspace, `.squadra`
      and the bundle are each opened relative to their parent with
      `O_NOFOLLOW`, so a symlinked `.squadra` is refused too; the bundle is
      checked as a regular file by `lstat` and again on the open descriptor
      (same inode); `O_NONBLOCK` keeps a planted FIFO from blocking the tick.
      The copy is created exclusively (`O_EXCL`, mode 0600) after any earlier
      copy is unlinked, and deleted whatever happens.
    - The import runs whenever an Attempt's container is exited, whether or not
      a base commit was recorded; with no base commit the verdict is no commits
      (fail closed, as SQ7g1). It runs again on any later tick the container is
      still exited (normally none: the exits tear it down the same tick); it is
      idempotent, because since N52 it never deletes the quarantine ref: a
      re-import with the bundle gone leaves what an earlier tick kept. (As
      first built it deleted the ref first, so it was not: review items 1 and
      3. The stale ref under the number is now the claim's to retire.)
    - The Engine and helper names were chosen here, not by Eric:
      `verify_quarantined_tip(descends_from_base, commits_since_base)` in
      `engines.py`, `quarantine_prefix(item_id)` (the one builder of the
      Increment's prefix; `quarantine_ref` now uses it), `copy_bundle`, and
      `run_git` (was `_run_git`, now shared with `cleanup.py` and
      `dry_run.py`). For SQ12 or SQ7g2b's `/ask-eric` to confirm or rename.
    - Dry run: `DryRunWorkspace.import_commits` makes the same no-follow copy,
      but into a temporary directory removed at once, never into `fleet_root`,
      so a dry run writes no fleet state; it lists heads read-only and reports
      "WOULD import refs/heads/<branch> of #<id> into <ref> at <tip>". The root
      refusal isn't applied (goss's dry-run tick runs as root, N49; the plan
      shows what the bundle holds). The verdict can't be counted from a ref the
      absorbed import never wrote, so `dry_run_seams` replaces
      `commits_present` with the approximation ("tip ≠ base"); the
      exhaustiveness test now asserts that, and that the import is the
      decorator's.
    - Finalize: `CleanupAccess.delete_quarantine(item_id)` and
      `finalize(item_id, workspace, project)` drop the attempt number. The
      refs are listed with `for-each-ref` under the trailing-slash prefix and
      each deleted; every delete is tried, and any failure keeps finalize's
      retry. `DeterministicCleanup` gains a `list_refs` runner seam.
    - Every import logs `import: #<id> Attempt <n>: <commits clause>` in Eric's
      clause words (since N52 the import logs it, not the tick). In the contained flow that log line is the only record of
      a no-bundle exit until SQ7g2b's board texts.
    - ADR-0002 §2's interim sentence ("`commits_present` still counts … in the
      workspace") became false here, so it now says the interim that holds
      until SQ7g2b (egress-escalate leaves the workspace; no resumable exit).
      `domain.py`'s `commits_present` fact is redefined to match.
  - **Between the halves** (as the handoff rules): retry and escalate follow a
    gather that imported, so their Attempt's commits are kept; relinquish,
    timeout and egress-escalate import nothing until SQ7g2b. Glossary
    Relinquish still says "archives the worktree" beside the new Quarantine ref
    entry (Rich's ordering accepts it until SQ12).
  - **Found, not fixed:**
    - `git_host.py`'s module docstring and README § Host-side git hardening
      still list "the `base..HEAD` commit count" among host-side ops on the
      worktree (SQ7g3's rewrite, fact 6), and the runner-skill template says
      the supervisor pushes "the commits in `base..HEAD`" (SQ7g5).
    - The copy has no size bound: an agent can hand over a bundle that fills
      fleet root's disk. Not in the handoff; for Juval with SQ10's disk
      measurements. (Placed by N53: SQ21.)
    - The import's fetch doesn't set `fetch.fsckObjects`, so malformed objects
      from the bundle reach `FLEET_HOME`'s object store unchecked (the push
      reads only the verified ref, and the remote checks on receive). For
      Juval, with SQ7g3's push contract. (Placed by N53: SQ21.)
    - No handoff exists for SQ12, which runs next (N50).

- N52 (SQ7g2a review fixes, 2026-12-14): **the claim deletes an attempt
  number's quarantine ref; the import only adds.** This reverses N51's
  delete-first choice. A `/code-review high` of PR #91 found seven issues; Juval
  was consulted on items 1 and 3 and the three nits (board-knowledge
  `sessions/2026-12-14-juval-pr91-quarantine-ref-loss.md` and
  `2026-12-14-juval-pr91-review-nits.md`), and Rich accepted every
  recommendation.
  - **Items 1 and 3, one root cause (Juval):** `import_commits` did two jobs that
    change at different rates. Retiring what an earlier claim left under an
    attempt number is once per claim; importing can happen on any tick the
    container shows as exited. The delete ran on every tick, keyed by an
    identity rebuilt from `status.json`: with no replacement bundle it
    destroyed a ref an earlier tick kept (item 3: a failed teardown, the
    workspace removed, then `remove_tag` raised), and under a stale status it
    destroyed Attempt n's ref (item 1: Attempt n+1 exits before its runner
    writes a status). Option 2, built: `CleanupAccess.delete_quarantine_ref(
    item, attempt)` runs in the claim after `fetch_base` and before
    `write_base_commit`; a failed delete claims nothing and there is nothing to
    undo. The import fetches into `refs/squadra/import/<item>/<attempt>`
    (forced, outside the quarantine prefix), resolves it `^{commit}`, then
    `update-ref`s the quarantine ref; the scratch ref is deleted whatever
    happened. Option 1 (reorder only) was rejected because an Attempt with no
    bundle would keep an earlier claim's ref under its number, breaking the
    glossary's "no bundle, no quarantine ref"; option 3 (a re-import with no
    bundle returns the existing ref) waits for SQ10's claim record, since
    before then it swaps data loss for misattribution. The reviewer's "skip if
    the ref exists" (the stale-ref-passes failure, N42) and "record the attempt
    beside `base-commit` now" (a second source for the number, against N50)
    were rejected too.
  - **Interim cost (accepted, N50):** in the contained flow every Attempt is 1,
    so a requeued Increment loses its earlier claim's `<item>/1` at the next
    claim rather than at the next exit, one tick sooner.
  - **Nit 6:** the tick no longer states what the import kept. The line moves
    into `BundleWorkspaceAccess.import_commits` (`commits_clause` in
    `workspace.py`, wording unchanged); `DryRunWorkspace` keeps its `[dry-run]
    WOULD import` line, so no tick logic learns about dry run. The counterfeit
    `QuarantinedTip` under dry run stays (harmless; `commits_present` is
    replaced) for SQ7g4.
  - **Nit 5:** `_copy_out` writes each chunk through a memoryview until it is
    all written; a zero write fails the copy (`IMPORT_FAILED`, copy unlinked).
    `NoCommitsCause` is unchanged: whether a host-caused `IMPORT_FAILED` should
    use up an Attempt is a lifecycle question, not decided in a nit.
  - **Nit 7:** not patched here; moved to SQ7g3's row (the guard belongs in
    `host_git_argv` for every `FleetHome` argv, and SQ7g3 already changes its
    signature and pinned bytes).
  - **Tests:** the same-key test is re-aimed through a real claim and fails for
    an import that only reorders its delete; items 1 and 3 run as ticks; the
    git assumption is pinned (a failed fetch leaves the quarantine ref's value;
    a tip that isn't a commit never reaches it); the claim's delete under dry
    run and a failed delete claiming nothing; the exact import log line; under
    dry run every line naming a quarantine ref carries `[dry-run]`; short and
    zero writes. Mutation check: putting the delete-first import back fails
    the items 1 and 3 tests and the fetch pin; taking out the claim's delete
    fails the re-aimed same-key, claim-order and dry-run tests.
  - **Glossary and names (Eric, ruled by Rich 2026-12-15;** board-knowledge
    `sessions/2026-12-14-eric-quarantine-ref-wording.md`**):** changing only
    the subject ("the claim deletes…") would have left the entry contradicting
    itself, since it also said refs "stay until a human deletes them" after
    the merge. The entry now lists every deletion: "at two moments only", the
    merge and the claim deleting the ref under the number it takes, then
    "Otherwise they stay until a human deletes them". GLOSSARY-SETTLED's row
    is superseded by one dated 2026-12-15. The claim's verb, first built as
    `retire_quarantine_ref`, is `delete_quarantine_ref(item_id, attempt)`:
    "retire" already means finalize's cleanup of a merged Increment in
    `cleanup.py` (a false cognate), and it softens a destructive act. Each
    delete verb's noun names the builder of its target
    (`delete_quarantine_ref` → `quarantine_ref`, `delete_quarantine` →
    `quarantine_prefix`). `_fetch_base_and_retire` is
    `_fetch_base_and_delete_stale_ref`; the log line says "deleting".
    `import_scratch_ref` and `commits_clause` keep their names; when SQ7g2b's
    board texts use the commits clause, its docstring says so.
  - **Open:**
    - The residuals Juval recorded: SQ7g2b's stored ending carries
      `commits_kept` (row); SQ10's acceptance list takes item 1's scenario
      (row).
    - Review item 2 (no size bound on the bundle copy) and item 4 (no
      `fsckObjects` on the import's fetch) stay as N51 found them, for Juval.
      No row carries them yet: `handoffs/SQ7g2a-review-residuals.md` asks
      Juval where each belongs before any row is written. (Closed by N53:
      both are SQ21's.)

- N53 (PR #91's review items 2 and 4 placed, 2026-12-15): **both go in a new
  row, SQ21, with a third finding in `read_manifest`; SQ21 lands before SQ7g2b
  and before gswa-backend's first live run.** Juval was consulted blind
  (board-knowledge `sessions/2026-12-15-juval-pr91-review-residuals.md`), then
  Eric on the names only (`2026-12-15-eric-bundle-size-cause.md`). Rich:
  "Accept all".
  - **Why one row:** both guards answer one question, what the host accepts from
    a file the agent wrote. N51's suggested homes don't hold.
    - Item 2 (the size cap) isn't SQ10's: the number depends on how big an
      honest `base..tip` bundle is, not on the disk. SQ10 keeps the check that
      the disk has headroom for it.
    - Item 4 (`fsckObjects`) isn't SQ7g3's: SQ7g3 isn't on the first-live-run
      list, and this guards one untrusted source, not every operation in
      `FLEET_HOME` (unlike nit 7). On `fetch_base` it could let one old
      malformed object upstream block every claim.
  - **Why before the first live run:** item 2, because the tick is shared, so
    one sparse file stalls finalize and reap for the whole fleet. Item 4, on
    weaker grounds: N51's "the remote checks on receive" needs a push, which is
    unwired until G2, so until then readers take the quarantine ref directly.
  - **Why before SQ7g2b:** item 2 adds a `NoCommitsCause`, and SQ7g2b puts those
    causes on the board.
  - **The third finding (Juval), accepted into SQ21:** `read_manifest` runs
    before the import, has no size bound, follows symlinks (N50's "found, not
    ruled") and can raise despite its docstring. Confirmed at `9547f64` by
    calling it directly, not through a tick: invalid UTF-8, deeply nested JSON,
    a 5,000-digit integer and an unreadable file all raise, and neither
    `_gather` nor `main` catches any of them.
  - **Names (Eric):** `BUNDLE_TOO_LARGE = "bundle too large: over the size
    cap"`; `BUNDLE_REFUSED` is unchanged. Always "size cap", never bare "cap"
    (`config.cap` is the runner cap). "Intake" is row prose, never a glossary
    entry or a name in code.
  - **Unverified:** whether `fsckObjects` acts on a fetch from a bundle. SQ21's
    test 3 decides, with a control; if it doesn't, item 4 splits out and the
    rest of SQ21 goes ahead.
  - **Rows:** SQ21 added; SQ7g2b depends on it; SQ10 takes the headroom check,
    the fsck rerun on the fleet-host and the workspace-size question; SQ7g3 is
    unchanged. N50's first-live-run list and the SQ7g handoff's release gate
    gain SQ21.

- N54 (SQ21, the bounded intake built, 2026-12-16): **the bundle has a 64 MiB
  size cap, the manifest a 1 MiB one, `read_manifest` never raises, and the
  import's fetch sets `fetch.fsckObjects`, which works only from git 2.46.**
  All three parts of N53 are built; nothing split out.
  - **The bundle's size cap: 64 MiB** (`BUNDLE_SIZE_CAP_BYTES`). Measured on
    `~/Code/gswa-backend` (read-only, its `origin/main` as last fetched,
    2026-10-01), one bundle per first-parent change of `main` and per open remote
    branch, 393 in all: the largest is 263,852 bytes (PR 107, a squash), the
    largest multi-commit branch 165,382 (PR 184), the median merged branch 3,098.
    All of `main` is 2,023,417. So the margin is about 250 times the largest
    honest bundle and 33 times the whole history.
  - **The manifest's size cap: 1 MiB** (`MANIFEST_SIZE_CAP_BYTES`), chosen here.
    Its one long field is `pr_body`. GitHub takes at most 65,536 characters
    (from memory, not checked), and JSON spends at most 12 bytes on one, 768 KiB.
  - Both are fixed constants, not env-tunable like the rest of `constants.py`:
    they bound an agent's file and don't vary by host (Eric's reason against "the
    host's size cap").
  - **Test 3 (fsck on a bundle), run first, with its control.** The same bundle,
    a tree with a `..` entry:

    | git | no flag | `fetch.fsckObjects` | `transfer.fsckObjects` |
    |---|---|---|---|
    | 2.45.0 (built from source) | imports | **imports** | **imports** |
    | 2.46.0 (built from source) | imports | refused | refused |
    | 2.56.0 (macOS) | imports | refused | refused |

    git's `unbundle` passes `--fsck-objects` from 2.46.0 and not before. Built
    with `fetch.fsckObjects`, which outranks `transfer.fsckObjects` for a fetch.
    **On the fleet-host the flag does nothing yet:** cloud-init installs jammy's
    stock `git`, which is older (2.34, from memory; not checked on the VM), and
    an older git ignores it silently. On SQ10's row. The suite's test fails,
    rather than skips, on such a git.
  - **Test 5 (no false refusals), one-off:** 150 of 150 bundles import through
    `BundleWorkspaceAccess` with the flag on: gswa-backend's 145 merged branches,
    4 open ones and all of `main` after its root (git 2.56.0). Each went into a
    repository holding only its base's history.
  - **The shared open** is `manifest.open_squadra_file(workspace, filename,
    size_cap)`, so no new module was needed. The manifest now gets every guard the
    bundle had (N51): no-follow at each component, regular file only, the same
    inode, no blocking on a FIFO. Something at the path that isn't a regular file
    (a directory, a dangling link) used to read as absent and now reads as present
    but invalid; the engine only asks for `present and valid`, so no decision
    changes.
  - **Names for `/ask-eric` to confirm or rename:** `open_squadra_file`,
    `OverSizeCapError`, `NotRegularFileError` and the two constants. The handoff
    asks for Eric first, but only Rich can invoke that skill.
    **Ruled (Eric, accepted in full by Rich, 2026-12-16; board-knowledge
    `sessions/2026-12-16-eric-agent-file-names.md`):** `open_squadra_file` is now
    `open_agent_written_file`; `OverSizeCapError`, `NotRegularFileError` and the
    two constants stay. A file swapped between the check and the open raises a
    plain `OSError`, since it may well be regular. `BUNDLE_REFUSED`'s phrase is now
    "bundle refused: not a regular file the host could open" (it also covers a
    regular file the host can't open). "Refused" is what the host does to either
    file at the open; "present but invalid" stays the manifest's result. git's
    `tmp_pack_*` file is a "temporary pack", never a "partial pack" (a Partial item
    is something else), and an import git rejects is a "failed import"
    (`IMPORT_REFUSED` means running as root). The repository SQ22 adds is the
    "scratch repository"; never bare "scratch" or bare "repository".
  - **Mutation check:** taking out the flag, either size check on the bundle, the
    manifest's count while reading or the wider `except` each fails its tests.
  - **Found, not fixed:** a refused fetch leaves git's partial pack
    (`objects/pack/tmp_pack_*`) in `FLEET_HOME`. No object in it can be read. It
    isn't new (a corrupt bundle leaves one without the flag) and is now at most
    the size cap per import, but an Attempt whose teardown keeps failing
    re-imports every tick and leaves one each time. `git prune` removes them. Placed
    in SQ22 (Rich, 2026-12-16), `handoffs/SQ22-names-and-partial-pack.md`.
  - **Rich's action, before gswa-backend's first live run: the fleet-host's git
    must be 2.46 or later.** Until then the fsck guard is silently off there: git
    2.45.0 accepts the flag, ignores it on a bundle and imports the malformed
    object with exit 0, and nothing logs it.
    1. Run `git --version` on the VM (never checked).
    2. If it is older, install a newer git, and change
       `docs/fleet-host/cloud-init.fleet-host.yaml` so a rebuilt host gets it too
       (today it installs Ubuntu jammy's stock `git`).
    3. Rerun the fsck test there (SQ10).

    **No longer needed (N55):** since SQ22 the guard holds on 2.34.1 and 2.45.0
    too. Only step 3 stays, in SQ10.

- N55 (SQ22, no temporary pack left in `FLEET_HOME`, 2026-12-16): **the import
  goes through a scratch repository, and the fsck guard now holds on git 2.34.1
  and 2.45.0 as well as 2.56.0, so the git 2.46 floor (N54) is gone.** Eric's
  names, accepted by Rich, are under N54.
  - **Built:** `import_scratch_repository_path(fleet_root, item_id)`, a bare
    repository at `fleet_root/<item>/import-scratch.git` whose alternates file
    names `FLEET_HOME`'s objects. In order: `git index-pack --stdin --fix-thin
    --fsck-objects` there, fed the copy's pack; the branch fetched into it from the
    copy; the branch fetched on into the scratch ref in `FLEET_HOME`. It is deleted
    whatever happened, and one a crash left is cleared first (or the import fails).
    Every cause is unchanged: a bundle git rejects stays `IMPORT_FAILED`.
  - **The `index-pack` check is what closes git before 2.46.** Taken out, 2.45.0
    rejects the `..` tree only at the fetch into `FLEET_HOME` and leaves a
    temporary pack there.
  - **Tested on 2.34.1 (jammy's upstream version, built from source), 2.45.0
    (built from source) and 2.56.0 (macOS):** `test_workspace_import.py` passes on
    all three. One-off, on all three unless said: a good bundle imports when
    `FLEET_HOME` is shallow, is a linked worktree, no longer has the base commit
    under any ref, or already holds a malformed tree from upstream that the agent's
    work is a delta against (no false refusal). SHA-256: 2.34.1 and 2.56.0.
  - **Cost at the size cap:** a 59.5 MiB bundle of random bytes imports in 0.3 to
    0.6 s on Rich's Mac and adds 59.5 MiB to `FLEET_HOME`. While it runs,
    `fleet_root` holds the copy and the scratch repository's pack: about twice the
    bundle, for one import at a time.
  - **`fetch.fsckObjects` also keeps the size cap true.** It makes git keep the
    fetched commits as one pack; a small fetch would otherwise be unpacked into
    loose objects, each at full size. A test pins it.
  - **Found, not fixed:** `WorkspaceAccess.create` fails on a SHA-256 `FLEET_HOME`
    (its `git init` doesn't pass the object format), so no claim works there. No
    fleet uses one.
  - **Not covered:** temporary packs already in a `FLEET_HOME`, and one left by a
    host that dies during the fetch into `FLEET_HOME`.
  - **The host's own git policy** (`/code-review high` of PR #95, one finding on two
    settings; Juval, accepted in full by Rich, 2026-12-16; board-knowledge
    `sessions/2026-12-16-juval-pr95-review-host-git-config.md`). squadra complies
    with a host's policy and never overrides what its operator denied.
    - **`safe.bareRepository=explicit`: fixed in PR #95.** The import failed there
      after the claim had worked, so the Attempt's commits were lost.
      `host_git_argv` now takes `git_dir=` for a bare repository (`--git-dir=`
      instead of `-C`). It also closes a second hole Juval suspected and a test
      confirmed: with `-C`, a scratch repository missing its `HEAD` sent git up into
      a `FLEET_HOME` that encloses it (the default fleet root does sit inside).
    - **`protocol.file.allow=never`: the proposed override (`-c
      protocol.file.allow=always`) is rejected** as silent broadening. It isn't a
      regression either: `create` already fails there, so no agent runs, and on
      `main` the import failed there too (2.34.1 and 2.56.0). A preflight that
      refuses every claim and names the setting goes to SQ10.
    - `test_the_import_under_a_host_git_policy` holds one row per policy squadra has
      met. The next one found is a new row.

- N56 (SQ12, the glossary and ADR-0007, 2026-12-17): **the words for parallel
  hosts are in `GLOSSARY.md` and the ruling is ADR-0007; a rehost leaves the
  host's credential alone, and a tick never takes the fleet lease.** Docs only.
  Sources, in board-knowledge `sessions/` (uncommitted, Choice filled):
  `2026-12-16-juval-parallel-hosts-text-conflicts.md`,
  `2026-12-16-eric-parallel-hosts-glossary-review.md`,
  `2026-12-16-juval-tick-takes-surrendered-lease.md`,
  `2026-12-16-eric-fleet-lease-verb-names.md`,
  `2026-12-16-juval-expired-holder-claim-unheld.md` and
  `2026-12-16-eric-sq12-glossary-drafts.md`. Rich adopted all six, the last on
  2026-12-17.
  - **The handoff's three conflicts** (Juval):
    1. A rehost never touches the credential. Revoking the key removes the host
       from its trust domain, a separate act by the domain's owner, outside
       squadra. This replaces N47's "revokes A's live key in one operation".
    2. The must-not list's "per-tick renewal" means item leases. The fleet lease
       is renewed; SQ14 sets the interval and the expiry.
    3. Once the board records that its PR has opened, an Attempt is a PR-stage
       Attempt and its claim's holder is the fleet with no host. The host the
       fleet lease names acts on it.
  - **The contract** (Juval; names by Eric) replaces N47's. `hold_fleet` splits
    into `take_fleet_lease`, run by a person, and `renew_fleet_lease`, run by the
    tick. `surrender_fleet` becomes `surrender_fleet_lease`. `claim` also returns
    `Unheld` and `ClaimedBy`. A forced take names the expired holder. Installing a
    fleet gains a manual step: taking the lease.
  - **The runner cap** (Rich, an explicit yes because it broadens claiming):
    PR-stage Attempts stop counting against it. SQ14 adds the PR-stage cap in the
    same change, and an Attempt whose PR was closed unmerged counts against that.
  - **Glossary:** new Host, Fleet home, Fleet root, Claim, Holder, Fleet lease and
    Rehost; Attempt and Relinquish rewritten; Fleet's last sentence struck.
    Quarantine ref was reopened by Rich and settled again: both deletes reach only
    the fleet home on the host the fleet runs on. Increment's identity sentence
    fixed (a claim starts an Attempt, not the reverse). ADR-0004 decision 1 has a
    dated amendment.
  - **`max_attempts`** keeps its name until SQ14, which renames it
    `attempt_budget`.
  - **Open, for Juval at SQ14's handoff; none blocks SQ7g2b:** what `claim` returns
    when this holder's own claim, or the fleet's with no host, is already there;
    where the PR-stage cap is set (Eric: `squadra.toml`); whose holder `end_claim`
    takes in a forced rehost; clock skew in the expiry; a needs-decision park at a
    rehost; the conditional write (N47).
  - **Found, not fixed:** Quarantine ref still says that an Attempt ending short of
    delivery has its workspace removed and its ref kept. A forced rehost does
    neither, as Attempt says. Rich's accepted text doesn't cover that sentence.
  - Nine of the new settled rows' one-line rulings (all but Quarantine ref and
    PR-stage Attempt) were written from the accepted entries, and Eric hasn't seen
    them.

- N57 (SQ7g2b, the resumable exit and N47's endings, 2026-12-18): **every exit
  short of finalize runs one resumable sequence and writes its ending last; each
  leaves an exit record, `exit-<n>.json`, that the tick never reads.** Sources, in
  board-knowledge `sessions/` (uncommitted, Choice filled):
  `2026-12-17-juval-sq7g2b-exit-record.md` and
  `2026-12-18-eric-sq7g2b-exit-record-names.md`.
  - **The exit record** (Juval; Rich, 2026-12-18: "Adopt as written"). The
    persisted file carries `commits_kept` and becomes the Attempt's exit record.
    Five rules: (1) the tick never reads it; (2) it holds n, the ending, the edge,
    the attempt budget, `commits_kept` as structured data and the manifest read;
    (3) the manifest is read in the exit's own step, after teardown, from the
    workspace; (4) it is written atomically; (5) retention is per key, like
    `status.json`, and the claim never deletes it (a later Attempt with the same
    n overwrites it). It is the host's only trace of a quarantined tip once the
    next claim deletes `<item>/n`. **N43's (d) trigger** now reads "an exit
    record or `last_error`" until SQ10 writes `status.json`: in the contained
    flow `last_error` is written nowhere, so `grep -l "no bundle handed over"
    <fleet_root>/*/exit-*.json` is the search.
  - **Names** (Eric; Rich: "Confirm as given", both answers). `ExitRecord`,
    `exit_record_filename(attempt)` (no constant), seam `write_exit_record` with
    no read or delete seam, field `manifest_read`, `ExitStep.WRITE_EXIT_RECORD`.
    Follow-up: `ResumeExit`; `State.PENDING_EXIT` ("pending-exit", so one grep
    finds the state, the file and the item); `_run_exit`; `Escalated.cause ->
    EscalationCause`, a closed `StrEnum` matched exhaustively on the edge;
    `FailureEdge.TEARDOWN_FAILED` deleted, not reused. The Fleet root glossary
    entry and settled row now name the exit records (amended here, per Eric).
  - **Built.** The pending exit (`PendingExit`, strict parser: an ending in
    Reaped/Escalated/Relinquished only, completed steps a prefix of the order,
    `commits_kept` present iff the import is done); the `pending_exit` fact above
    every other, whose only action is `ResumeExit`; the four steps, each only
    after the one before worked, with the pending exit rewritten after each;
    `_end_claim` writes the ending last, then the pending exit is deleted. All
    four callers plus timeout (`_timeout` no longer emits `StopContainer`;
    egress-escalate now removes the workspace). Endings name Attempt n;
    `Reaped.edge` worded by `evidence_of`; `Escalated.attempt_budget` and its
    derived cause; `commits_kept` required on all three; `_decline_claim` writes
    `AttemptBudgetExhausted(charged, attempt_budget)`. Eric's texts verbatim in
    both dialects (the renderers now take the item id, for the quarantine glob);
    `last_error_of` gives the `last_error` lines. ADR-0002 §2's interim sentence
    is gone; README, ADR-0004's and ADR-0007's status lines updated.
  - **Placement (mine, flagged for review).** `PendingExit`, `CommitsKept` and
    their JSON live in `domain.py` (`CommitsKept` moved from `workspace.py`).
    `ExitRecord` and the pending-exit file I/O live in `supervisor.py`, beside
    `base-commit` and `claimed-at`: `domain.py` can't import `manifest.py`
    (cycle), and `manifest.py` owns `manifest_read_as_json` (Juval's boundary).
    The pending-exit read is bounded like SQ21's intake (no-follow, regular file,
    64 KiB cap) though the host writes it.
  - **Behaviour to know.** The gather imports while no exit is pending, for the
    commits verdict, and an Attempt's exit imports only while nothing is kept: a
    tip the gather kept is carried into the pending exit (review fixes, round
    two). The gather includes an
    unclaimed withdrawn item when a pending exit exists for it. An unreadable
    pending exit is a `RefusedIncrement` (that item only) and still counts
    against the runner cap. A failed write of the pending exit starts no exit.
    Escalated now writes `last_error` when a status file exists. Dry run writes
    neither file and logs WOULD lines for both.
  - **Cut:** nothing from the cut line.
  - **Found, not fixed.** (1) ADR-0004's amendment still says "once board-writes
    SQ7g2b is built"; it is now true, and the dated text is left as written. (2)
    Two N52 tick tests in `test_workspace_import.py` encoded the old exit (a
    teardown failure followed by board writes); they now test the same intent
    under the resumable exit. (3) Nothing removes `fleet_root/<item>/` when an
    Increment finalizes, so exit records accumulate per item, as `status.json`
    does; fine at today's volume, for SQ18's uninstall section to mention.
  - **Review fixes** (`/code-review high` of PR #98, three findings; Juval,
    board-knowledge `sessions/2026-12-19-juval-pr98-review-findings.md`; Rich,
    2026-12-19: "Adopt as written"). All three were introduced by #98 and are
    fixed in it.
    1. *A resumed Reaped exit requeued an item withdrawn or delivered by hand
       meanwhile* (ADO writes without a check; GitHub refuses). The ending stays
       as decided; its requeue is a model-gated transition,
       `engines.requeue_refusal(current)`: written only from ACTIVE or QUEUED,
       refused for DONE ("delivered by hand", which `check_transition` allows)
       and WITHDRAWN (its wording is `check_transition`'s). A refusal is
       reported per item as N25, on every adapter, with no Reaped comment.
       Rejected: ending it Relinquished (false on DONE, and turns a charged
       ending into an uncharged one); making `AzCliAdo` refuse (a model rule in
       the board, and N49 froze the ADO adapter). Escalated and Relinquished
       write no state and need nothing. The pending exit stays first in
       `decide`.
    2. *An unclaimed item with a pending exit skipped `workspace_record_refusal`.*
       One predicate, `_still_the_fleets` (claimed, or a pending-exit file),
       decides both the gather's WITHDRAWN filter and the guard's trigger. Not
       gathering such items was rejected: it would strand their pending exits
       and running containers.
    3. *A refused item with a pending exit didn't count against the runner
       cap.* One predicate, `_may_be_up` (ACTIVE and claimed, or a pending-exit
       file, readable or not), now backs both `_is_inflight` and
       `_held_inflight`, so a refusal never changes the count.
    - Found while testing 2, older than #98 and fixed here: a NUL in a status
      file's branch or workspace raised from `Path.resolve()` before the guard
      saw it, ending the tick for every Increment. `_refusal_for` now refuses it
      per item first.
    - Tests: the three-board-shape contract test (ending × bucket × ado, gh,
      file; tick 3 never claims an item left DONE or WITHDRAWN), the
      `requeue_refusal` table, the guard over bucket × claimed × five bad
      branches with a sentinel, and the cap over bucket × claimed × readable.
      Each was checked against a mutation of its fix.
    - Residuals, not fixed: (a) on ADO a close landing between the gather and
      `_end_claim`'s write still goes through (no conditional write, N10; not
      new). (b) A refused, claimed DONE item with a running sandbox never gets
      its `StopContainer` and isn't counted against the cap (from N45, ACTIVE
      only; not new). (c) A requeue-refused variant of the Reaped text, so the
      board says what was kept, is Eric's wording and SQ14's; until then the
      commits clause is in `exit-<n>.json`, `last_error` and the log.
  - **Review fixes, round two** (a second `/code-review high` of PR #98, two
    findings; Juval, `sessions/2026-12-19-juval-pr98-second-review.md`; Eric,
    `sessions/2026-12-19-eric-gather-import-name.md`; Rich, 2026-12-19: "Adopt as
    written" and "Confirm as given"). Both introduced by #98, fixed in it.
    1. *The exit could record "no commits kept" while the ref held commits.*
       The gather's import keeps a tip; the exit's own import then fails (in
       the same tick, or the next after a failed teardown, which the reviewer
       missed) and its result overwrote the record, while the ref, which only
       grows, kept the tip. **Rule:** what an exit records as kept is monotone,
       like the ref. `_begin_exit` carries a tip the gather kept this tick
       (`IncrementView.gather_import`, Eric's name: `None` means no gather
       import, never "nothing kept") into the pending exit, and
       `IMPORT_COMMITS` then calls no seam. A no-commits result is not carried,
       so the exit's import still retries it. The parser now refuses a missing
       result after the import step, a no-commits result before it, and a
       kept tip of another Attempt. Rejected: checking the ref after a failed
       re-import (N52's option 3: a ref under n can be an earlier claim's
       until SQ10's claim record) and dropping the gather's import (handoff's
       only import, and the completion triple needs it).
    2. *A resumed exit on an item delivered by hand dropped `claimed`, so
       finalize never ran and its quarantine refs stayed.* **Rule:** an ending
       drops `claimed` only when it hands the item to a successor: the queue
       (a written requeue) or a human (Escalated's `failed` tag and text,
       Relinquished's text). A Reaped ending on DONE has only finalize, so it
       keeps `claimed`, writes `last_error` with no `failed` park (a later
       DONE → ACTIVE would read that park as crash evidence and start a second
       exit) and posts no comment. Reaped on WITHDRAWN drops it as before.
       Escalated and Relinquished end as decided. The 12-19 test cell
       "`claimed` is gone for every bucket" was wrong for (Reaped, DONE).
    - Juval's audit: every read of the view in `_run_exit` and `_end_claim` is
      marked decided-then or observed-now, with its reason, in `_run_exit`'s
      docstring.
    - Found while testing, test-only: the GitHub adapter memoizes its listing
      until its own next write, so the round-one contract test's GitHub cases
      for DONE and WITHDRAWN passed on a stale listing (the board refused the
      requeue, not the model). Each real tick runs in a fresh process; the
      test now drops the memo when an outsider moves the item.
    - Tests: the invariant table on real git ({gather: tip, no bundle, import
      failed} × {exit import: works, fails} × {one tick, resumed}: "no commits
      kept: " exactly when the ref is absent; a carried tip is never
      re-imported); the parser cases; (Reaped, DONE) finalizes on all three
      boards once its PR merges; the park hazard; Escalated on DONE keeps its
      refs for a human. Each fix checked against Juval's mutations.
    - Schedule: SQ7g2b ran about 2.25 d against a ~2 d ceiling. Rich accepted
      the overrun as calibration (SQ14's row).
  - **Review fixes, round three** (a third `/code-review high` of PR #98, eight
    findings; Juval, `sessions/2026-12-21-juval-pr98-third-review.md`; Rich,
    2026-12-21: "Adopt as written"). **The admission rule** for this and any
    later review of a unit: a finding goes into the unit only if (1) the unit
    owns it (introduced the behaviour, or states the invariant it breaks), (2)
    it's reachable without a model-forbidden human action or a fleet-wide host
    fault, and (3) it gets a fix or a narrowing there; otherwise a ledger line
    on a named row.
    1. *Fixed:* a Reaped ending dropped `claimed` before the board took the
       requeue; a refusal (an issue closed during the tick) then left the item
       unclaimed, and finalize never ran. The requeue is now written first; on
       a board refusal nothing more is written, `_end_claim` returns `False`,
       the pending exit stays, and next tick's bucket decides. Keeping
       `claimed` on a refusal was rejected: a not-planned close would then
       start a Relinquish over the ended exit.
    2. *Narrowed:* an undeletable pending exit rewrites the ending every tick.
       It needs a fleet-wide fault. `PendingExit` and `_end_claim` now say the
       ending is at least once (only the comment repeats); SQ14's board-held
       claim makes it once.
    3. *Narrowed, and pinned:* the round-two audit said the resume's branch
       comes from the status file; in the contained flow it comes from the
       title, which a human can edit (a defect older than #98, unreachable
       until SQ10 runs an agent). The docstring now says so, and a strict
       xfail (`title-edited-no-status`) tracks SQ10's fix.
    4. *As ruled* (Escalated on DONE drops `claimed`; a human is the
       successor). The glossary's Quarantine ref merge-deletion sentence was
       already imprecise; Eric's rewording is on SQ14.
    5. *As ruled* (Reaped on DONE, then DONE → ACTIVE, sits in PROVISIONING;
       older than #98). SQ14 must-do 4 and SQ10's provisioning bound.
    6. *Fixed:* a pending exit whose item left every listing was neither
       resumed nor counted. `_orphaned_pending_exits` scans
       `fleet_root/<digits>/pending-exit.json`; each such id counts against the
       runner cap and is logged every tick; nothing else is done for it
       (SQ10 finishes it host-side).
    7. and 8. New row SQ23 (escaping in both dialects; a stricter parser).
    - Juval's guard, stronger than a docstring: a test that changes one input
      between the deciding tick and the resume (claimed removed, another tag,
      the title with and without a status file) and asserts the decided
      ending and the claim's workspace. Every fix is checked against a
      mutation of it.
    - **Stopping rule (Rich adopted):** #98 merges once these are built and the
      four validations pass. No fourth full review; any further review is
      scoped to round three's commits and admitted only by the rule above.
    - Schedule: SQ7g2b came to ~2.55 d against the ~2 d ceiling (~28% over);
      review fixes ran ~38% of the build. SQ14 and SQ10 carry a ~35% allowance.

- N58 (SQ13a, docker's environment and the owner check, 2026-12-28): **every
  docker call gets an allowlist of the host's environment; only `up` adds the
  agent's secrets, injected from `agent_environ`; a fleet's repository and board
  share an owner.** Source: board-knowledge
  `sessions/2026-12-28-juval-sq13a-docker-api-key.md` (uncommitted).
  - **Decision 1** (Juval, method; Rich, 2026-12-28: "Go with option B"). The
    API key is not in docker's allowlist. The allowlist is what the docker client
    needs; the agent's secrets are a separate projection that changes for other
    reasons. `ComposeSandbox(agent_env=...)` merges it into `up`'s environment
    only, beside `FLEET_WORKSPACE`. Option A (`launch` reading
    `os.environ["ANTHROPIC_API_KEY"]`) was rejected: it leaves `agent_environ`
    dead and N38 open. A compose `secrets:` file or an env file was rejected: a
    new Resource, a changed consumer contract, a secret on disk.
  - **Juval's blocking question, answered from the code.** `squadra tick` and
    the tmux ticker (`start` → `fleet-tick.sh` → `python -m squadra.supervisor`)
    launch real sandboxes without Key Vault. So there are two sources:
    `fleet-tick` passes `secrets.agent_environ(fleet_secrets)` to
    `supervisor.main(agent_env=...)`; with none, `main` uses
    `secrets.agent_environ_from_host()`, the same projection over the operator's
    environment (the key alone, `{}` when unset). Juval's shape was a secrets
    ResourceAccess with two adapters both returning `FleetSecrets`; that type
    requires the ADO PAT, which a GitHub or fake fleet doesn't have, so both
    projections live in `secrets.py` instead and return the agent's environment
    directly. **Flagged for Rich's review.** The supervisor's own environment is
    unchanged (Juval: reducing it is a separate row; the host-side `claude`
    preflight may need the key).
  - **Built.** `DOCKER_ENV_ALLOWLIST` (`PATH`, `HOME`, `DOCKER_HOST`,
    `DOCKER_CONTEXT`, `DOCKER_CONFIG`, `DOCKER_CERT_PATH`, `DOCKER_TLS`,
    `DOCKER_TLS_VERIFY`, `DOCKER_API_VERSION`, `DOCKER_DEFAULT_PLATFORM`, the
    three proxy variables, from the docker CLI's reference) and
    `docker_environ(host)`; `_COMPOSE_FILE_ENV` is gone, every `COMPOSE_*`
    dropped. The seam: `DockerRun` now receives docker's whole environment, built
    by `ComposeSandbox._environ` above it (`host_env` injectable, default
    `os.environ` read per call); `_run_docker` inherits nothing. (e):
    `config.same_trust_domain` and `trust_domain_refusal` (for SQ19), called by
    `_resolve_github`; the `ConfigError` names both owners and says a fleet
    serves one trust domain. ADR-0002 §11 now says what enforces the projection.
  - **Tests.** Acceptance row 3 (`GH_TOKEN`, `GITHUB_TOKEN`, a made-up name,
    the PAT, `DOCKER_CUSTOM_HEADERS` and the host's own API key: no value in any
    call's environment, keys within the allowlist, `up` adds exactly
    `FLEET_WORKSPACE` and the key). Juval's layer 1 (the agent's key in exactly
    one call, `up`) and layer 2 (`_run_docker` hands `subprocess.run` exactly
    its `env`). Row 5 (refused; accepted when only case differs). The wiring:
    `fleet-tick` passes `{ANTHROPIC_API_KEY}` alone, `main` projects the host,
    `build_seams` gives it to `ComposeSandbox`.
  - **The agent-credential claim check** (Juval, method,
    `sessions/2026-12-29-juval-sq13a-secrets-shape.md` and
    `-agent-key-claim-check.md`; Rich, 2026-12-29: "Build the check Juval
    suggested"). Juval kept the deviation above: `ado_pat: str | None` would
    mix where secrets come from with which credentials a provider needs, and an
    `EnvironSecrets` adapter would have to translate Key Vault names into
    environment names. Required before merge: with no key, the as-built
    `squadra tick` claimed and launched an agent that failed its own auth,
    while `fleet-tick` exited 1. One contract, two behaviours. His blocking
    question (does a logged-in `claude -p` pass without the key?) can't be
    answered from the code, since the probe inherits the host's environment and
    login. He withdrew it: either answer leads to the same decision, and a
    protection that holds only on some hosts can't be pinned. Built:
    `secrets.agent_credential_present(agent_env)` (a blank value counts as
    absent, which also covers an empty Key Vault value); `TickSeams.agent_credential`,
    fail-closed by default; `build_seams` checks the same mapping it hands the
    sandbox; the claim guard checks it first, before the remote and claude
    probes, then logs `no agent credential (…)`, runs the non-claim decisions and
    returns 0. A dry run assumes it passes and logs what a real tick would do.
    README's preflight list is now three checks. Test fixtures that model a
    healthy host set `agent_credential` as they already set `auth_ok`. The
    mutation check (guard removed) fails four of the new tests.
  - **Next row, not built** (Juval's preferred half): one provider-neutral
    `AgentSecrets` (`FleetSecrets(agent, ado_pat)`), consumed by both the
    presence check and the claude probe, so the probe tests the credential the
    agent will hold rather than the host's login (how to keep the CLI off a
    stored login: from its documentation). Also for SQ13b: the `ADO_PAT`
    preflight line names Key Vault on `squadra tick`, where there is none;
    `load_fleet_secrets` fetches the PAT for a GitHub fleet that never uses it.
    No row yet; Rich's call. **PR #101 review round two:** when it is built, the
    supervisor calls its presence verb and logs the reason it returns, so
    `supervisor.py` names no variable (today `_NO_AGENT_CREDENTIAL` does).
    Adding a credential form should then touch only that module and its tests.
  - **Not checked live.** No docker on Rich's Mac (SQ10). Juval's correction:
    a missing allowlist variable fails `up` safe (claim rolled back) but fails
    `down -v` as `teardown-failed`, a non-blocking leak; SQ10's VM start must run
    `down -v` under the allowlist as well as `up`.
  - **Consumers' compose files, for Rich (not added to the allowlist).**
    gswa-backend `.squadra/compose.yaml` (`origin/main` `03b8e53`, 2026-06-24)
    interpolates `${CLAUDE_VERSION:-stable}`, `${AGENT_UID:-1000}`,
    `${AGENT_GID:-1000}` and `${FLEET_WORKTREE:-..}`. All have defaults, so the
    allowlist changes nothing for them unless a host set them. Two findings
    there, older than this unit: it mounts `${FLEET_WORKTREE:-..}`, but squadra
    sets `FLEET_WORKSPACE`, so `/work` is the repository root, not the Attempt's
    workspace; and its `agent` service names no `ANTHROPIC_API_KEY`, so the
    agent gets no key either way. `~/Code/squadra-sandbox` has no `.squadra/`.
    No row; Rich's call before gswa-backend's first run (beside SQ7h1).
  - **PR #101 review fixes (2026-12-29).** (1) The allowlist adds the lowercase
    proxy names and `ALL_PROXY`/`all_proxy`; `SSH_AUTH_SOCK` passes only when
    `DOCKER_HOST` is `ssh://` (elsewhere a compose file could bind the host's
    agent; an ssh docker context needs `DOCKER_HOST` set). (2) A host lists
    extra non-secret variables in `FLEET_DOCKER_ENV_PASSTHROUGH` (gswa-backend's
    `AGENT_UID`/`AGENT_GID`/`CLAUDE_VERSION`, a credential helper's
    `DBUS_SESSION_BUS_ADDRESS`/`GNUPGHOME`), on every docker call. It is an
    environment variable, not a `squadra.toml` key, because of SQ13 (f). Names
    that look like a credential, `COMPOSE_*`, `DOCKER_*`, `FLEET_WORKSPACE` and
    `SSH_AUTH_SOCK` refuse the tick (`configuration invalid`); the check reads
    the name, not the value. (3) Proxy URLs pass without `user:pass@`; an
    authenticating proxy is configured in docker's own config. (4) No code: the
    pushed remote's owner is already held to `project_owner` by N34's origin
    check (`validate_config`, each tick, no `FLEET_APP_REPO_URL` fallback);
    `same_trust_domain` now says so and a test pins `other-org/widgets`.
    Still to confirm on SQ10's VM start: the allowlist under `up` and `down -v`.
  - **PR #101 review round two (2026-12-30).** `/code-review high` (Rich): six
    findings. Fixed in #101 (`89d2cd4`): a passthrough name on the allowlist is
    refused and the allowlist's stripped values win, so a proxy's `user:pass@`
    can't come back through the passthrough; `strip_userinfo` strips up to the
    last `@` (a password may hold `/`; an `@` in a proxy URL's path is
    over-stripped, which fails safe); `PASSPHRASE`, `DSN`, `JWT`, `BEARER`,
    `SAS` and connection-string names refused (`SESSION` stays allowed for
    `DBUS_SESSION_BUS_ADDRESS`). Two put to Juval (method; board-knowledge
    `sessions/2026-12-30-juval-agent-credential-compose-interpolation.md`,
    uncommitted). His shared root: what a compose file may interpolate is the
    consumer's contract with squadra, and nothing checks it.
    - **The agent credential: API-key-only** (Juval's (a); Rich, 2026-12-30: no
      host has run a live claim with another credential). Stated in ADR-0002
      §11, README's preflight list and the log line. The passthrough's refusal
      of `CLAUDE_CODE_OAUTH_TOKEN` is the design working: another form comes in
      through the agent projection, never docker's environment; a mounted
      `~/.claude` stays out of the contract. `AgentSecrets` stays the next row
      (above).
    - **Compose interpolation: a check, in SQ7h1** (Juval's (c); Rich,
      2026-12-30, on the recommendation of least friction). Not shipping a
      consumer's names (one consumer's volatility in squadra), not failing on
      "unset" (wrong condition). SQ7h1 already reads the compose file before
      launch and lands before gswa-backend's first live run, as SQ10 does, so
      nothing is reordered. Its row has the rule. #101 adds a README migration
      line for the window. The same check also turns an interpolated OAuth
      token into a named refusal.
    - **A bad passthrough list refuses claims, not the tick** (Juval, method,
      twice: `sessions/2026-12-30-juval-passthrough-refusal-halts-tick.md` and
      `-passthrough-blocking-questions.md`; Rich, 2026-12-30: no opinion on his
      blocking questions, "build it that way"). Before, `main` returned 1
      before `run_tick`, so reap, finalize and teardown stopped too. Only `up`
      reads the compose file the list feeds, so the list is a property of
      `launch`. Built: `main` splits the `try` (`load_config` stays fatal);
      on `DockerEnvConfigError` it hands `build_seams` an empty passthrough,
      never the names that passed, and the reason. `TickSeams.docker_env`
      carries the reason; `run_tick` logs it every tick, claim work or not,
      and the claim preflight checks it first (it's pure), then degrades to
      `_execute_non_claim` and returns 0. The four preflights now live in
      `_claim_preflight_refusal`. Dry run: `_dry_run_docker_env` logs what a
      real tick would do and plans on. `ComposeSandbox`'s own refusal stays,
      as defence in depth. Tests: `tests/test_supervisor_docker_env.py`.
    - **The tick's exit status, written down** (README): 1 means the tick did
      not run its non-claim duties (config, fleet stamp, board validation, a
      board or status failure); 0 means it did, whether or not claims were
      refused. Nothing at runtime reads it (`fleet-tick.sh` and the tmux loop
      discard it; the unit has no `OnFailure=`); goss's install gate does, on a
      dry run.
    - **Follow-on, gated on SQ10's VM start** (Juval): make the passthrough a
      parameter of `launch` only, so non-`up` calls get `docker_environ(host)`
      alone. A deliberate contract change (today's docstrings promise "every
      docker call"), so not in #101. Its gate is a smoke step on the first live
      host, with the consumer's list set: launch one Attempt, then run `ps -q`,
      `exec -T`, `logs` and `down -v` against it with
      `FLEET_DOCKER_ENV_PASSTHROUGH` unset. All pass: build it. Any fails:
      record which name it needed and why, and keep the passthrough on every
      call.
    - **The dry run's exit certifies the host's pure claim preconditions**
      (Juval, method, `sessions/2026-12-30-juval-dry-run-exit-status.md`,
      option C; Rich, 2026-12-30: "adopt Juval's recommendation"). Juval
      corrected his own lean first: "exit non-zero if a pure preflight would
      stop a real tick" depends on the board, since the agent-credential check
      ran only with claim work pending, so a keyless host passed on an empty
      queue (the normal state at install) and failed with one item queued.
      The rule, one decision across every preflight: a *pure* claim
      precondition reads only the process's own configuration and environment
      and has no side effect; a *probe* runs a process. Built:
      `supervisor.pure_claim_refusals(agent_env, docker_env_refusal)` is the
      one list (passthrough, then agent credential), returning every reason;
      `TickSeams.claim_preconditions` replaces `agent_credential` and
      `docker_env` and is wired from it; the tick logs every failing pure
      precondition every tick and refuses claims on any (so an idle tick with
      no key now says so, which it didn't before). Under dry run the seam
      returns `()` so the plan shows what would be claimed, and `main`, after a
      tick that returned 0, checks `pure_claim_refusals` on its own inputs,
      logs `[dry-run] claims would be refused: …` per reason and returns
      `DRY_RUN_CLAIMS_REFUSED_EXIT` (3; 1 is the tick's, 2 argparse's). The
      queue-dependent `a real tick would stop here` lines are gone. A real
      tick's exit is unchanged. README, `goss.yaml`'s comment and `SMOKE.md`
      say what exit 0 certifies and that the probes are not certified.
      `test_tick_dry_run_contract.py` now sets a key: it had been passing on a
      host that couldn't claim. Tests: `tests/test_dry_run_exit.py` (Juval's
      cases; the empty-queue blank-key case tells option C from the ledger's
      first wording); forcing the exit to 0 fails four of them.
    - **Pure checks report every tick; probes only when a claim is pending**
      (Juval, method, `sessions/2026-12-30-juval-idle-log-remote-check.md`;
      Rich, 2026-12-30: go ahead). The old test comment ("Claim-only, like the
      probes") treated them as one class. Probes cost a network call or a
      spawned `claude`; a pure check costs nothing and the misconfiguration it
      catches doesn't go away. So an idle tick with no key says so.
    - **The remote is certified by the sync's fetch** (Juval, method, the same
      session and `-remote-sync-blocking-questions.md`; Rich, 2026-12-30: go
      ahead, the 120s timeout, build in #101). Juval corrected his flagged gap:
      goss runs `fleet-tick --dry-run`, whose sync fetches `origin` through
      `TargetRemote`, the claim's own remote and credential, before the tick.
      A separate goss `ls-remote` would be a second entry point onto the auth
      path, needing the PAT outside `fleet-tick`. His two blocking questions,
      answered from the code: (1) no fleet host opts out of the sync
      (`fleet-tick` is fleet-host-only, `ensure_app_repo_from_env` has one
      caller), so an unset URL is a refusal, not an opt-out; (2) no non-claim
      duty needs the remote or a fresh checkout (no push is wired; finalize and
      the exits are local git, docker and disk, and the board), so a dead
      remote refuses claims only, finding 4's shape. Built:
      `repo.SyncResult` (`SYNCED`, `UNCONFIGURED`, `NO_CHECKOUT`,
      `REMOTE_UNAVAILABLE`, `LOCAL_FAILED`) and `SyncOutcome` replace
      `bool | None`. `fleet-tick`: unset `FLEET_APP_REPO_URL` or `FLEET_HOME`
      exits 2, no checkout or a failed reset exits 1, an unavailable remote
      passes `remote_refusal` to `supervisor.main`, which adds it to
      `pure_claim_refusals` (logged every tick, claims refused, dry run exits 3;
      the fetch has already run, so reporting it costs nothing). The fetch runs
      with `GIT_TERMINAL_PROMPT=0` and `FETCH_TIMEOUT_SECONDS` (120, Rich; goss's
      limit on the dry-run tick), a timeout reading as unavailable, so a stalled
      remote can't hang the oneshot service. `install-units` without
      `--app-repo-url` adopts the fleet home's origin, except one with a
      password or an HTTP(S) user (an ADO PAT can sit there, and the unit is on
      disk), and otherwise refuses (exit 2). README, `goss.yaml`, `SMOKE.md`:
      the sync certifies read access, not write. Tests:
      `tests/test_fleet_tick_sync.py`, `test_repo.py`, `test_cli.py`; removing
      the `UNCONFIGURED` refusal or the remote refusal each fails tests.
      **Revisit if the host-side push is wired:** a push that finalize or an
      exit depends on moves that duty onto the remote, and it must then refuse
      on `REMOTE_UNAVAILABLE` too. The clone (a fresh host) has no timeout: a
      first clone can be large; goss's own 120s bounds the gate.
    - **PR #101 review round three (2026-12-30, `/code-review high`, Rich:
      fix all seven).** (1) An unset `FLEET_APP_REPO_URL` on an existing
      checkout is `SyncResult.URL_UNSET`: no fetch, claims refused, reap,
      finalize and teardown still run, a dry run exits 3. An upgraded host whose
      unit predates the URL no longer stops every duty; the gate still can't
      pass without the fetch. No checkout, or `FLEET_HOME` unset, stays
      `UNCONFIGURED` (exit 2). README's upgrade note: re-run activation. (2) A
      timed-out fetch gets SIGTERM to its process group, SIGKILL after
      `FETCH_TERM_GRACE_SECONDS` (10), so git removes its `.lock` files; a fetch
      blocked by a stale lock names it in the reason. Never deleted
      automatically: a claim's git may hold it. (3) `install-units
      --docker-env-passthrough` renders `FLEET_DOCKER_ENV_PASSTHROUGH` into the
      unit, checked at install; activation passes it from `fleet-host.env`. (4)
      goss's dry run takes the installed unit's `Environment=` lines, not
      `fleet-host.env`, so an adopted origin or the passthrough list is what
      the gate checks. (5) `UnitContext.as_mapping` doubles each `%` and refuses
      whitespace, quotes, backslashes and control characters (exit 2);
      `rendered_fleet_home` and the clone URL read back unescaped. (6) A given
      `--app-repo-url` with userinfo that could be a credential refuses, as an
      adopted origin does. (7) `URL`/`URI` names are credential words for the
      passthrough: `DATABASE_URL`, `FLEET_APP_REPO_URL` refuse.
    - **PR #101 review round four (2026-12-30, `/code-review high`, Rich:
      fix all three).** (1) Round three's (3) rendered the names only, and
      docker forwards a name only when the tick has it, so on the fleet host
      the passthrough did nothing. `install-units --docker-env NAME=VALUE`
      renders each name's value as its own `Environment=` line; a name with no
      value, a value holding `@`, or a name the tick reads or systemd sets
      (`FLEET_*`, `SQUADRA_*`, `GIT_*`, `LD_*`, `PYTHON*`, `USER`, …) refuses
      (exit 2). Activation passes each value from its own `fleet-host.env`
      line. (2) Round three's (6) refused Azure DevOps' own clone URL
      (`https://<org>@dev.azure.com/<org>/…`): a user equal to the path's
      organization, or the `<org>.visualstudio.com` subdomain, is a name, not a
      PAT. A refused origin now says so, not "no origin". (3) `URL` and `PROXY`
      match anywhere in a passthrough name and `URI` as a suffix, so
      `FTP_PROXY`, `npm_config_https_proxy` and `REPOURL` refuse.
    - **PR #101 review round five (2026-12-30, `/code-review high`, Rich:
      fix all three).** (1) Round four's (1) rendered each value under its own
      name, so the whole tick inherited it, and the tick-owned denylist missed
      `XDG_CONFIG_HOME`, `AZURE_CONFIG_DIR`, `GH_CONFIG_DIR`, `SSL_CERT_FILE`,
      `BASH_ENV` and more, which redirect the tick's own git, az and gh. The
      unit now renders each value as `FLEET_DOCKER_VALUE_<NAME>`;
      `ComposeSandbox` reads that first (`sandbox.passthrough_values`) and gives
      docker the value under `NAME`. The tick-owned refusal stays, as defence
      in depth for docker's client and compose's builds. (2) The trust-domain
      check raised in `load_config`, so an upgraded fleet with split owners
      exited 1 before `run_tick`: no reap, finalize or teardown. Loading now
      carries it (`SquadraConfig.trust_domain_refusal`); it is a pure claim
      precondition in `pure_claim_refusals`, so the dry run's exit 3 still
      certifies it, and `squadra init --check` and `squadra board` refuse
      outright (`require_one_trust_domain`). (3) A malformed `--docker-env`
      entry is named by position (`--docker-env #2`), never by its text, which
      may be the value.
    - **PR #101 review round six (2026-12-30, `/code-review high`, Rich:
      fix both; merged 2027-01-01).** (1) `passthrough_refusal` skipped the
      tick-owned check, so on a `squadra tick` or `start` host
      `FLEET_DOCKER_ENV_PASSTHROUGH` let through names docker's client and
      compose's builds read (`LD_PRELOAD`, `GIT_SSH_COMMAND`, `PYTHONPATH`,
      `FLEET_*`) that `install-units` refused. The check moves to
      `sandbox.tick_owned_refusal`, and `passthrough_refusal` runs it, so every
      path that reads the list refuses the same names; `install-units`' copy in
      `cli.py`, which could no longer be reached, goes. (2) The credential check
      missed `SSHPASS`, `*_WEBHOOK` and `KUBECONFIG`. `PASS` now also refuses at
      the end of a name (`SSHPASS`, `MYSQLPASS`), never as a fragment
      (`PASSENGER_COUNT`, `COMPASS_HOME` pass), and `WEBHOOK` and `KUBECONFIG`
      are fragments. A denylist never names every credential; the list itself
      is still the operator's to keep short (`2b012c7`).

## Session log

| Session | Date | Unit | Outcome | Handoff written |
|---|---|---|---|---|
| SQ1 | 2026-10-09 | SQ1 | `Lifecycle.WITHDRAWN` (terminal), `check_transition`, `predecessor-withdrawn` tick state, unmapped states fail `validate_config` and `item_state`, fakes + `[board.states].withdrawn`, ADR-0004, glossary Origin + Withdrawn. ruff, pyright, 399 tests green | `handoffs/SQ2-verb-contract.md` |
| SQ2 | 2026-10-09 | SQ2 | Gate checked (DB-D2–DB-D5 ruled, PR #43 merged). `IncrementBoard` verbs, `BoardAccess.create_increment` / `items_with_origin`, engine rules (scope, A2, A3), DB-D2 in `check_transition` and ADR-0004, ADR-0005, `verb-contract.md` with the SQ4 CLI surface. ruff, pyright, 462 tests green | `handoffs/SQ3-fake-provider.md` |
| SQ2b | 2026-10-09 | SQ2b | Juval consulted on N6–N8 (method). N6 settled: both refusals kept, each naming its way out; ADR-0005 decision 3, `verb-contract.md`, contract tests (Juval's 9, 10). N7 (withdraw by Origin) and N8 (crash-safe create) put to Rich: both change DB-D rulings. N10 opened. ruff, pyright, tests green | `handoffs/SQ3-fake-provider.md` (gate: SQ2b merged + Rich's N7/N8 ruling) |
| SQ2b (ruling) | 2026-10-09 | SQ2b | Rich ruled N7 (withdraw by Origin) and N8 (Juval's crash-safe create), both reopening DB-D1/DB-D4; recorded in the session file's Choice, ADR-0005 and `verb-contract.md`. Build deferred to SQ2c (session budget) | `handoffs/SQ2c-build-n7-n8.md` |
| SQ2c | 2026-10-09 | SQ2c | Gate checked (PR #47 merged). Eric named `UnknownOriginError` and *partial* (N13). `withdraw_increment(origin)` (N11); crash-safe create contract: `OriginRecord.lifecycle` `None` for a partial item (N12), `create_increment(request, partial_item=None)` with the four obligations, `check_queue_finishes` (N14), `increments_by_origin` omits partial items; both fakes with `seed_partial`; Juval's tests 2–8 plus a subset-finish retry. ADR-0005 decisions 1–2 amended, `verb-contract.md` rewritten. claude-skills DB-D1/DB-D4 still owed. ruff, pyright, tests green | `handoffs/SQ3-fake-provider.md` (gate: SQ2c's PR merged) |
| SQ3 | 2026-10-09 | SQ3 | Gate checked (PR #48 merged). `provider = "fake"` registered: `JsonFileBoard` over `<FLEET_HOME>/.squadra/fake-board.json`, flock + atomic replace (N16); create as k locked writes with a one-shot, file-carried fault (N17). Third shape in the `board`/`fake_board` contract fixtures; Juval's tests 1–5 for every j < k, test 1 also end to end through `tick --dry-run` under both scopes; test 4 holds for j ≥ 2 only (N14, pinned). README provider row. ruff, pyright, 617 tests green | `handoffs/SQ4-board-cli.md` |
| SQ4 | 2026-10-09 | SQ4 | Gate checked (PR #49 merged). `squadra board {queue,withdraw,origins}` in `cli.py` as Clients over `IncrementBoard` (config → `build_board` → `validate_config` → verbs); own argparse tree, every error one prefixed stderr line; exits 0/2/3/1 per `verb-contract.md` (N19). `IncrementBoard.increments_and_partial_items()` for `origins`' partial-item lines (N18). `tests/test_cli_board.py` (22 tests): every exit code, every refusal leaves the file byte-identical, crash and retry across two processes, DB-D7 (QUEUED → ACTIVE → DONE and a duplicate Origin written between calls by the test). DB-D10 checked: matches. README row. ruff, pyright, 639 tests green | `handoffs/SQ5-github-adapter.md` (gate: SQ4 merged + claude-skills DB4) |
| SQ5 (split) | 2026-10-09 | SQ5 | PR #51. Gate checked (squadra PR #50 merged; claude-skills DB4 merged as PR #16). Branch fast-forwarded to `main` (`c36fe8f`). Split SQ5 into SQ5a (read half, `validate_config`, the tick's writes, `[board.github]`), SQ5b (the two primitives, obligations 1–4, WITHDRAWN as closed / not planned; unblocks DB5) and SQ5c (`[[boards]]`, `in_claim_scope`, `seams.ado` rename, N10). Order not a real choice: DB5 needs a and b, not c. N20 (native-state model) put to Rich with a proposal; N21 lists the GitHub facts to verify. No code: the handoff's reading took the session's budget, so SQ5a goes to a fresh session | `handoffs/SQ5a-github-read.md` |
| SQ5a | 2026-10-09 | SQ5a | PR #52. Gate checked (PR #51 merged, N20 ruled). Branch fast-forwarded to `main` (`2b70508`). `provider = "github"` registered: `squadra.github_board.GhApiGitHub` over `gh api` (N22), `[board.github]` (`GitHubBoardConfig`, required only for github), the native-state model per Rich's N20 ruling (ADR-0006, N23), reads, `validate_config`, the adapter's writes (Status, close with reason, labels, Markdown comments; `render_github_markdown` moved into `squadra.board`). `board` contract suite four-shaped over an in-memory GitHub; `tests/test_github_board.py` for N20's edges and the config. N21 verified (above). Real board: Rich named none this session; ran read-only against the only project on his account, `rinman24/squadra-sandbox` + user project #1 "squadra sandbox" (Todo/In Progress/Done), with the scaffold's default map: `validate_config` passed, all four buckets empty, `item_links(1)` empty, `item_state(1)` raised "not on the project" as designed. Cut: the tick's per-item report of a refused requeue to SQ5b. Scaffold default map and comment, README rows, glossary note under Withdrawn. ruff, pyright, tests green | `handoffs/SQ5b-github-writes.md` |
| SQ5b | 2026-10-27 | SQ5b | PR #53. Gate checked (PR #52 merged). Branch fast-forwarded to `main` (`9a324ed`). GitHub's `create_increment` (k = 5 + n ordered `gh` writes, idempotent under `partial_item`, commit marker last, Status read back) and `items_with_origin` (every Origin-bearing issue of the repository by GraphQL listing, not search); write endpoints verified by introspection (N24). `increment` suite four-shaped, crash-safe suite on `file` + `gh` with a fault after each j < k, Juval's interloper and Eric's cleared-Status tests, `\r\n` bodies (N23). README provider row. Cut: the tick's refused-requeue report and the live sandbox run to SQ5c, with an open question on the tick case (N24). ruff, pyright, 827 tests green | `handoffs/SQ5c-boards-scope.md` |
| SQ5c | 2026-10-27 | SQ5c | PR #54. Gate checked (PR #53 merged). Branch fast-forwarded to `main` (`34a2234`). In-tick refused state write reported per item and the tick goes on (`StateWriteRefusedError`, N25), contract-tested for every close reason. N24's between-ticks case put to Juval: option A (release), awaiting Rich's Choice. Live sandbox run (N26): every write, N24's three facts verified. Cut: the release rule, `[[boards]]`, `in_claim_scope`, the rename and N10 to SQ5d. ruff, pyright, tests green | `handoffs/SQ5d-release-and-boards.md` (gate: SQ5c merged + Rich's N25 choice) |
| SQ5d | 2026-10-27 | SQ5d | PR #55. Gate checked (PR #54 merged; Rich's N25 Choice filled in). Branch fast-forwarded to `main` (`5fbba34`). Eric named the rule (relinquish / `withdrawn-in-flight`, N27). Built: engine step 0 + hand-DONE sandbox stop, the claimed-WITHDRAWN gather, `_relinquish`, the `Relinquished` comment on both renderers, the `withdrawn` park (manifest vocabulary split from status), the GitHub listing memo; ADR-0004, GLOSSARY, README, N3, N10 (closed). Contract tests on `gh` + ADO-shaped fake, completed and N10 variants. Cut: `[[boards]]`, `in_claim_scope`, the rename to SQ5f. Rich's mid-session add-on (DB-D12's `squadra board scope` verb) recorded as SQ5e, not built (session budget). ruff, pyright, tests green | `handoffs/SQ5e-board-scope-verb.md`, then `handoffs/SQ5f-boards-scope.md` |
| S7 | 2026-10-27 | SQ6 (done), SQ7 (todo); claude-skills DB7 | PR #56. Gate checked (SQ5d merged, PR #55, `e4083e6`). Branch fast-forwarded to `main`. Recorded DB5's live facts against N23, N24 and N26 (N28): none of N24's facts is still open. Reproduced DB7's findings in a temp `FLEET_HOME` (never writing the sandbox); Rich asked `/ask-juval` before ruling, then ruled as Juval said: (i) fixed (SQ6), (ii) dropped, (iii) row SQ7. Juval's probe was run alone on Rich's Mac: SSH, passes, so SQ7 is latent there (N29). DB-D12's verb is not built; it stays SQ5e. ruff, pyright, 862 tests green | `handoffs/SQ5e-board-scope-verb.md` (unchanged) |
| SQ5e | 2026-10-27 | SQ5e | PR #57. Gate checked (SQ5d merged, PR #55; S7 merged, PR #56). Branch fast-forwarded to `main` (`500d42a`). Juval's Blocking question 1 confirmed: one predicate already. Built `IncrementBoard.parent_in_claim_scope` (was `_in_scope`) and `squadra board scope --parent ID` → `{"parent": N, "in_claim_scope": bool}`, exit 0 either way, `validate_config()` first, no write. Agreement test (2 × 2, byte-identical board), a four-shape contract test, exit 2/1 tests. `verb-contract.md` and README rows. N30. ruff, pyright, 887 tests green | `handoffs/SQ5f-boards-scope.md` (unchanged) |
| S6b | 2026-10-27 | — (claude-skills relay) | A claude-skills design-to-board session, at Rich's request. Branch fast-forwarded to `main` (`8ceb957`, PR #57). Added SQ8, the partial-items-as-data request from claude-skills DB-D13 (Rich's DB11 ruling, Juval's way). No code | — |
| Handoffs (SQ5f, SQ7) | 2026-10-27 | — | At Rich's request, after SQ5e merged (PR #57). Branch fast-forwarded to `main` (`0a83e8a`, PR #58). Wrote `handoffs/SQ7-host-git-credentials.md` from the SQ7 row, N29 and Juval's session (on board-knowledge's unmerged branch `docs/juval-squadra-init-preflight`). Refreshed `handoffs/SQ5f-boards-scope.md`: gate met, `_in_scope` → `parent_in_claim_scope`, N30 and SQ5e's two guard tests named, `[[boards]]` shape to settle first (how the `board` verbs pick a board is a verb-contract question for Rich), SQ7 and SQ8 out of scope. Order: SQ5f, then SQ7 (row's dependency set to SQ5f, for order only). SQ8 still has no handoff. No code | `handoffs/SQ5f-boards-scope.md`, then `handoffs/SQ7-host-git-credentials.md` |
| Handoff (SQ8) | 2026-10-27 | — | At Rich's request. Wrote `handoffs/SQ8-partial-items.md` from the SQ8 row, claude-skills DB11 and DB-D13 (read-only, `feat/design-to-board`) and Juval's session. The shape is left to the session (`/ask-juval`, Rich rules), with a design point for Juval: design-to-board checks before any write, when a row's predecessors may have no item ids yet, so a question verb over `queue`'s full arguments can't always be asked. claude-skills S8 (DB10) is done (PR #21), so SQ8 is the only squadra item design-to-board waits on (S9, DB11). No code | `handoffs/SQ8-partial-items.md` |
| SQ8 | 2026-10-27 | SQ8 | Gate checked (no other unit in flight; SQ5f and SQ7 todo, no open PR). Branch already at `main` (`14b9258`, PR #60). Juval consulted blind on the shape (batched `partial-items` question, predecessors by Origin), Eric on the names; N31. His blocking question answered from DB-D4/DB-D7. Cut line taken before a ruling: proposal and Rich's four choices recorded, build written as a fresh handoff. No code | `handoffs/SQ8b-build-partial-items.md` (gate: Rich's N31 ruling in both session files' Choice) |
| SQ8 (ruling) | 2026-10-27 | SQ8 | Rich ruled N31: Juval's shape, exit 3 on a board-level duplicate, all of Eric's names, partial item into `GLOSSARY.md` and `GLOSSARY-SETTLED.md` (added). Choices recorded in both session files. `handoffs/SQ8b-build-partial-items.md` rewritten with the merged build spec. No code | `handoffs/SQ8b-build-partial-items.md` (gate: this PR merged) |
| SQ8b | 2026-10-27 | SQ8 | PR #62. Gate checked (PR #61 merged; no other board-writes PR open). Branch fast-forwarded to `main` (`42778e8`). Built the ruled spec: `RequestField`, `ProposedRequest`, `PartialItemReport` (domain); `partial_item_disagreements`, `refusal_to_finish`, `item_ids_carrying`, `check_queue_finishes` as their wrapper (engines); `IncrementBoard.partial_items`; `squadra board partial-items --requests-file PATH\|-` (exit 0 for any verdicts, 2 usage/config, 3 only on a board-level duplicate, 1 provider). Agreement test on the fake file through the CLI (7 plans × j < 5) and on four shapes in the contract suite, fence test, exit tests, engine unit tests; checked by mutation. `verb-contract.md`, README rows, ADR-0005 note. N32. ruff, pyright, 1063 tests green | — (claude-skills S9's gate is this merge) |
| SQ9 + handoff (SQ5f) | 2026-10-27 | SQ9 | PR #63. At Rich's request after PR #62 merged. Branch fast-forwarded to `main` (`1ec3918`). SQ9: `--body-file` read as bytes, so CRLF bodies pass exactly; non-UTF-8 body file exit 2 (N33). Refreshed `handoffs/SQ5f-boards-scope.md`: gate is this PR, five `board` verbs, `partial-items` per board (N32's assumption), SQ8b's agreement tests as guards, SQ8's later step out of scope. claude-skills S9 (DB11) handoff written in claude-skills, not here. ruff, pyright, tests green | `handoffs/SQ5f-boards-scope.md` (gate: this PR merged) |
| SQ5f | 2026-10-27 | SQ5f | PR #64. Gate checked (SQ9 merged, PR #63; no board-writes PR open). Branch fast-forwarded to `main` (`e89d938`). Built `BoardAccess.in_claim_scope` on the three adapters, scoped at construction from `[board]` with no default; the tick asks the adapter, not the parent link; `parent_in_claim_scope` moved to `config` and re-exported (closed layering); `seams.ado` renamed `seams.board`. Agreement contract test on four shapes, mutation-checked; SQ5e and SQ8b guard tests unchanged and green. README, ADR-0005. Cut: `[[boards]]` to SQ5g, shape put to Rich with (A) one instance per board recommended (N34). ruff, pyright, tests green | `handoffs/SQ5g-boards.md` (gate: SQ5f merged + Rich's N34 ruling) |
| Handoff (SQ5f2) | 2026-10-28 | — | At Rich's request before he rules N34. Wrote `handoffs/SQ5f2-consult-boards.md`: `/ask-juval` blind on the `[[boards]]` shape, then `/ask-eric` on Increment identity, Origin uniqueness across boards and "Fleet". SQ5g now depends on SQ5f2. No code | `handoffs/SQ5f2-consult-boards.md` (gate: PR #64 merged) |
| SQ5f2 | 2026-10-28 | SQ5f2 | PR #65. Gate checked (SQ5f merged, PR #64; no other board-writes PR open). Branch fast-forwarded to `main` (`b09414d`). `/ask-juval` blind on N34: (A′), one fleet per repository with a required name and every host-global name derived from it, built now; he disagrees with N34's ledger-only (A) (units, compose `down -v` and `tag_prefix` collide on one host; board repository vs `origin` unchecked). `/ask-eric`: Fleet, `[fleet] name`, plus two additions (unstamped `fleet_root`, `fleetctl.sh` tmux names). His code claims checked. Both session files in board-knowledge, Choice blank. N34 amended with five questions for Rich in order; SQ5g row and handoff updated for (A′). No code | `handoffs/SQ5g-boards.md` (gate: this PR merged + Rich's N34 ruling) |
| N34 ruling | 2026-10-28 | SQ5f2 | PR #66. At Rich's request after PR #65 merged. Branch fast-forwarded to `main` (`70d9908`). Rich ruled (A′), Eric's names and both additions, SQ5g then SQ5g2. Juval's blocking question 2 checked against GitHub's documentation by two subagents: numbers per repository (one-number-one-issue inferred, reuse undocumented), an issue on several Projects (the adapter already reads only its own project's item). Choice filled in both session files. N34, SQ5g row, new SQ5g2 row, SQ5g handoff narrowed to (A′). No code | `handoffs/SQ5g-boards.md` (gate: this PR merged) |
| SQ5g | 2026-10-28 | SQ5g | PR #67. Gate checked (PR #66 merged; only dependabot PRs open). Branch fast-forwarded to `main` (`6c6d67c`). Built (A′) as ruled: required `[fleet] name`; units, compose project, default `tag_prefix` and tmux ticker derived from it; `install-units --fleet-name` refusing another fleet's unit; `fleet_root` stamp with the unstamped refusal; GitHub `validate_config()` checks `origin`. README Scoping, Eric's Fleet glossary entry, header and settled row. Juval's acceptance test, mutation-checked. N35. No cut. ruff, pyright, 1131 tests green | `handoffs/SQ5g2-one-fleet-per-repository.md` (gate: this PR merged) |
| SQ5g2 | 2026-10-28 | SQ5g2 | PR #68. Gate checked (PR #67 merged). Branch fast-forwarded to `main` (`ce35dcd`). `install-units` refuses a fleet whose repository another fleet's service on the host serves, the unnamed pre-SQ5g unit included, failing closed when either repository is unresolvable; repositories compared by `repo.repository_identity` (ADO `org/project/repo`, GitHub `owner/name`). N35's residue closed: the service carries `FLEET_INSTALLED_NAME` and `fleet-tick` refuses a differing `[fleet] name`. goss / SMOKE templated on the name, with the upgrade steps. N36. No cut. ruff, pyright, tests green | `handoffs/SQ7-host-git-credentials.md` (existing; gate widened to SQ5g2) |
| SQ7 | 2026-10-28 | SQ7 | PR #69. Gate checked (SQ5f PR #64, SQ5g PR #67, SQ5g2 PR #68 merged). Branch fast-forwarded to `main` (`6eb201f`). Built Juval's option D: `remote_auth.credential_for` keyed on the remote's host and transport, `repo.TargetRemote` behind both the probe and the claim's worktree fetch, fail-closed on any other remote, rejection lines per credential, the `_ado_pat_*` / `pat_ok` renames and the ADO-assumption sweep. GitHub HTTPS uses `gh auth git-credential` (no new secret or env name; for Rich to confirm). N37. No cut. ruff, pyright, 1199 tests green | `handoffs/SQ7b-consult-credentials.md` (added after the PR opened; gate: PR #69 merged) |
| Handoff (SQ7b) | 2026-10-28 | — | At Rich's request, on PR #69's branch. Wrote `handoffs/SQ7b-consult-credentials.md`: `/ask-juval` on N37's three open points, given facts and options without SQ7's reasoning, priced per option; Choice left blank for Rich. Row SQ7b added. Merging #69 doesn't wait on the ruling: every N37 point is either fail-closed, unbuilt, or a one-constant swap. No code | `handoffs/SQ7b-consult-credentials.md` (gate: PR #69 merged) |
| SQ7b | 2026-10-28 | SQ7b | PR #70. Gate checked (PR #69 merged, `4a80ed5`; no other board-writes PR open). Branch fast-forwarded to `main`. `/ask-juval` on N37's three points, given the facts and options without SQ7's reasoning; he read the code himself. Keep gh; (b2), a secret set derived per fleet, for the fleet-host GitHub token; keep both narrowings but rule them, and split the SSH host gate out of `credential_for` after an origin-writability test. Two facts surfaced and checked: `fleet-tick` always fetches the ADO PAT; `agent_environ` has no production caller. Rows SQ7c, SQ7d added (Juval's "SQ8" renamed). Session file Choice blank. No code | none until Rich rules N37's four questions (session file's Choice) |
| SQ7b (ruling) | 2026-10-28 | SQ7b | Rich ruled N37's four points one at a time, recorded in the session file's Choice: keep gh; (b2), secret name left for `/ask-eric`; both narrowings kept with a README line, SQ7d before the push; the `agent_environ` gap as a note (N38). Timing of SQ7c put back to Juval (`sessions/2026-10-28-juval-when-to-build-sq7c.md`): todo on the trigger, not after SQ7d; Rich confirmed no one else can move app-backend to GitHub. Juval's gh `erase` check and a fleet-host precondition line moved into a new row, SQ7e. No code | none written. Next: SQ7e (small, unblocked); SQ7d before the push; SQ7c on the trigger |
| Handoff (SQ7e) | 2026-10-28 | — | At Rich's request, after PR #70 merged (`3a91218`). Wrote `handoffs/SQ7e-narrowings-docs-and-gh-erase.md`: the README upgrade line, the fleet-host precondition line in SMOKE.md, the gh `erase` check (source first at the installed gh tag, then one junk-`GH_TOKEN` probe only if `erase` is a no-op, so Rich's gh login is never at risk). Found while writing it: README's hardening section still names the pre-SQ7 push contract; `git_host.py` is current. Added to SQ7e. No code | `handoffs/SQ7e-narrowings-docs-and-gh-erase.md` (gate: this PR merged) |
| Note (N39) | 2026-10-28 | — | Recorded from a claude-skills session at Rich's request: claude-skills DB-D18–DB-D21 (Löwy's decomposition enforced upstream; Engine→ResourceAccess; build by layers with pulse milestones) and what they mean for squadra. No code, no row | none |
| SQ7e | 2026-10-28 | SQ7e | PR #72. Gate checked (PR #71 merged, `bddeab8`; no other board-writes PR open). Branch fast-forwarded to `main`. Found N39 uncommitted in the worktree (from the claude-skills session); committed it on its own, so this unit's note is N40. Juval's two session files weren't in board-knowledge's working tree; read from its branch `docs/sq7-credential-sessions` (`026dafd`), not written. README upgrade line, SMOKE.md precondition line, README push contract. gh `erase` a no-op in v2.101.0's source; one junk-`GH_TOKEN` probe confirmed it (`erase` ran; login kept). No `src/` change. ruff, pyright, 1199 tests green | none written. Once SQ7e merges, Rich asks for SQ7d's handoff (nothing tracks the deferred push, so SQ7e's merge is SQ7d's trigger). SQ7c on its trigger |
| Handoff (SQ7d) | 2026-10-28 | — | At Rich's request, after PR #72 merged (`f90407d`). Wrote `handoffs/SQ7d-remote-support-check.md`: the origin-writability test first, then S3 scoped by it. Found while writing it, for SQ7d to verify: app-backend's compose mounts only the worktree at `/work` (`FLEET_HOME/.git` unreachable); the linked worktree's `.git` points at a host path not in the container, so how in-container git works in `/work` is unrecorded; the worktree's `.git` is agent-writable, so a push built with `work_dir=<worktree>` and remote name `origin` would read the agent's config (test (b); if it holds, stop and consult Juval, since it changes the push contract). No Docker on Rich's Mac, so a contained run is fleet-host only. No code | `handoffs/SQ7d-remote-support-check.md` (gate: this PR merged) |
| SQ7d | 2026-10-28 | SQ7d | PR #74. Gate checked (PR #73 merged, `1008988`; no other board-writes PR open). Branch fast-forwarded to `main`. The test, hermetic (`tests/test_worktree_git_dir.py`, 11 tests): (a) `FLEET_HOME`'s origin is not agent-writable under app-backend's mount, because git in `/work` can't find its git dir at all, so the agent can't commit either (fact 2, a defect for Rich); (b) the push as specified reads the worktree's git dir, so the agent picks its destination, runs `core.sshCommand`/`receivepack` on the host, and gets the ADO PAT sent to its host. Stop branch: S3 not built. `/ask-juval` with facts and options: options 3 + 2 (standalone repo, quarantine import, push from `FLEET_HOME` via one `resolve()`), S3 shrunk with float, declared-remote check dropped, a compose-boundary row. Session file in board-knowledge worktree `.claude/worktrees/sq7d-session` (branch `docs/sq7d-push-contract-session`, uncommitted), Choice blank. N41; row SQ7f added. ruff, pyright, tests green | none written. Rich rules N41 (Juval's session Choice and blocking question: the fleet-host `User=` uid); then the workspace row's handoff |
| SQ7d (ruling) | 2026-10-28 | SQ7d | Rich ruled N41 after PR #74 merged (`c66262d`): Juval's proposal, S3 shrunk, the declared-remote check dropped, no preference on order. Recorded in Juval's session Choice (board-knowledge worktree `.claude/worktrees/sq7d-session`, uncommitted) and N41. Rows SQ7g (workspace) and SQ7h (compose boundary) added, SQ7f rescoped. The uid question: unit user `azureuser`, uid unrecorded; the fleet-host deallocated and not started. No code | none written. Next: SQ7g's handoff when Rich asks |
| Handoff (SQ7g) | 2026-10-28 | — | At Rich's request, after PR #75 merged (`52a89fc`; no other board-writes PR open). Branch fast-forwarded to `main`. Read Juval's session (Choice filled in; board-knowledge worktree `sq7d-session`, uncommitted, not touched). `/ask-eric` by hand on the four new terms: Workspace (glossary), the quarantine ref keyed by Attempt, `WorkspaceAccess.import_commits` → `QuarantinedTip`, `ResolvedRemote`, plus `FleetHome`; session file `sessions/2026-10-28-eric-sq7g-workspace-names.md` in board-knowledge, uncommitted, Choice blank. Split SQ7g into SQ7g1–SQ7g3 (~1.25, ~1.25, ~0.75 d) and SQ7g4 (floated: the ADO host binding, dry-run polish). Wrote `handoffs/SQ7g-workspace-import.md`: Rich's fleet-host step with exact commands for the uid question and the cross-user check; `gswa-fleet-host` not started. Found: local clone hardlinks objects (`--no-hardlinks`), finalize would stall on `branch -D`, a failed fetch leaves a stale ref, the import is a write in the gather, `credential()` has two callers. N42. No code | `handoffs/SQ7g-workspace-import.md` (gate: this PR merged). Rich: Eric's archive-or-remove question and the workspace location (N42) before SQ7g2 |
| Handoff (SQ7g0) | 2026-10-29 | — | At Rich's request, PR #76 still open, so on the same branch. Wrote `handoffs/SQ7g0-rule-n42.md`: N42's two questions plus Eric's names, asked one at a time, Juval offered first on the location, Choice filled in every advisor session answered. Facts checked: retry and relinquish both archive and nothing deletes archives; the manifest lives in the workspace; sync runs no `git clean`; app-backend ignores `.claude/worktrees/` but not `.claude/fleet/` (`fleet_root`'s fleet-host default); pack ~2 MiB. Row SQ7g0 added; SQ7g2 now depends on it instead of the default. No code | `handoffs/SQ7g0-rule-n42.md` (gate: PR #76 merged) |
| SQ7g0 | 2026-10-29 | SQ7g0 | Gate checked (PR #76 merged, `db13846`; no board-writes PR open); branch fast-forwarded. Facts verified; fact 3 by marker, fact 5 corrected; three exits archive (plus egress-escalate, which leaves the workspace). Q1: Juval consulted at Rich's request, option C adopted. Eric consulted on the Quarantine ref entries. Q2: Juval consulted, Rich ruled D (fleet-host only); Eric named `.workspaces` and `status.json`'s `workspace`. Q3: Eric's names confirmed. Five session files in board-knowledge `sessions/` (uncommitted), Choice filled; Juval's push-contract session untouched. Ledger (N42 rulings, rows SQ7g0–SQ7g2) and the SQ7g handoff updated. No code | `handoffs/SQ7g-workspace-import.md` (SQ7g1 next; gate: this PR merged) |
| Row (SQ7i) | 2026-10-29 | — | At Rich's request after PR #77 merged (`b702e4a`; no board-writes PR open): row SQ7i, where `fleet_root` lives, from Juval's and Eric's SQ7g0 Q2 notes. Checked: `fleet_root`'s default derived in five places. No code | none. SQ7g1 next (`handoffs/SQ7g-workspace-import.md`; gate: this PR merged) |
| 2b ruling (docs) | 2026-12-04 | — | At Rich's request after board-knowledge PR #7 merged (`6e43a91`), with squadra `main` at PR #78 (`73f88fd`); `feat/board-writes` recreated from `main` (its remote was deleted on merge). Rich ruled N41's uid question on 2026-12-03: 2b now (N43). Found: the bundle's writer is squadra's runner-skill template and app-backend's copy, not claude-skills; `increment.json` carries no base; under 2b an exit with no bundle loses its commits (question for Rich, N43). Rows SQ7g, SQ7g1, SQ7g2 updated, SQ7g5 added, N43, SQ7g handoff updated. No code | `handoffs/SQ7g-workspace-import.md` (SQ7g1 next; gate: this PR merged; SQ7g2 also waits on N43's question) |
| N43 ruling | 2026-12-04 | — | At Rich's request, PR #79 still open, so on the same branch. `/ask-juval` (subagent, by the skill's steps) on what happens to commits when an exit leaves no bundle, given N43's options without the recommendation; session `2026-12-04-juval-no-bundle-exit-commits.md` in board-knowledge. Rich answered Juval's blocking question (no: squadra not yet used) and adopted his decision as written: (a) in SQ7g2 with his two tests, the template writes the bundle on every runner-chosen exit (SQ7g5), (b) and (c) not built, (d) on its trigger at the in-container wiring, Q1 re-ruled. N42, N43, rows SQ7g2 and SQ7g5 and the SQ7g handoff updated; SQ7g2's gate on the question removed. No code | `handoffs/SQ7g-workspace-import.md` (SQ7g1 next; gate: this PR merged) |
| SQ7g1 | 2026-12-04 | SQ7g1 | Gate checked (PR #79 merged, `396d2ef`; no board-writes PR open); `feat/board-writes` recreated from `main`. Fact 7 confirmed first. Eric named the base record (`base-commit`, `BaseCommit`, `write_base_commit`, and `increment.json`'s `base_commit`). Built: standalone `--no-hardlinks` workspace at the recorded base commit in `<FLEET_HOME>.workspaces`, `workspace_dir` with its refusals, the claimed-outside-`workspace_dir` tick refusal, `remove_workspace` and `delete_quarantine` (archive and prune retired), `status.json` `workspace`, `--workspace`, `FLEET_WORKSPACE`, Eric's renames, glossary Workspace and Attempt, ADR-0002 addendum §2; N41's (a) tests inverted, Juval's test 4 with a control, the listing test. Nothing cut. N44 | none. SQ7g2 next (`handoffs/SQ7g-workspace-import.md`; gate: this PR merged) |
| PR #80 review fixes | 2026-12-05 | SQ7g1 | At Rich's request, PR #80 still open, so on the same branch. `/code-review` (9 findings), then three `/ask-juval` sessions; Rich adopted Juval's approach. Built: per-item refusals (old status, misplaced workspace, a branch escaping `workspace_dir`), the shared `teardown(project)` verb with no `-f` after launch, `create` failing closed on `OSError`, the claim undone on a failed create, refused claim or failed launch, logged teardown and removal failures; README note, `runner-wrap.sh` message. Rows SQ7g1, SQ7g2, SQ7h updated, SQ10 added. N45 | none. SQ7g2 next (`handoffs/SQ7g-workspace-import.md`; gate: PR #80 merged) |
| Handoff (PR #80 re-review) | 2026-12-05 | — | At Rich's request, PR #80 open at `6847cc3` (`CLEAN`, CI green; trailers rewritten out and force-pushed). Wrote `handoffs/SQ7g1-pre-merge-review.md`: a second `/code-review 80` before merge, checked against N45, ruled decisions not re-raised, no fix or merge without Rich. No code | `handoffs/SQ7g1-pre-merge-review.md` (gate: PR #80 open and `CLEAN`) |
| PR #80 re-review | 2026-12-06 | SQ7g1 | Gate checked (#80 at `0c19232`, `CLEAN`, CI green). `/code-review 80` at the default level: N45's fixes hold, no new important defect; two gaps already ruled to SQ10 and SQ7g5, four nits. Validation green. Juval on nits 1, 2, 4 and Eric on nit 3 (subagents, by the skills' steps); Eric's final vocabulary pass skipped at Rich's request. #80 merged (`45d5e7a`) before the fixes, so they're built in a follow-up PR from `main`: A1, A4 (finding 7 reopened), B (workspace by init plus a one-commit fetch), C and nit-3 wording; rows SQ7i and SQ10 lines. N45 | none. SQ7g2 next (`handoffs/SQ7g-workspace-import.md`; gate: PR #80 merged, and this follow-up merged) |
| Row and handoff (SQ11) | 2026-12-06 | — | At Rich's request, PR #82 still open, so on the same branch. Row SQ11 and `handoffs/SQ11-fleet-host-layout.md`: `/ask-juval` then `/ask-eric` on the fleet-host's layout for many fleets, from N45's answer on where workspaces land and Rich's note that the host was provisioned for one application before squadra. Facts from the provisioning files, not the VM (deallocated). No code | `handoffs/SQ11-fleet-host-layout.md` (gate: PR #82 merged). SQ7g2 also next; one at a time |
| N46 (docs) | 2026-12-06 | — | At Rich's request, from claude-skills T2-prep (Part B), after PR #82 merged (`1974f9d`). Added Eric's Vertical note to GLOSSARY.md and N46. No code. Merged as PR #81 (`c9e9e29`) | none |
| N47 (docs) | 2026-12-07 | — | From claude-skills T2-auth-record. Recorded the parallel-hosts ruling (i′), the claim contract, the attempt-budget charge rule and the agent PR author as N47, with rows SQ12–SQ15. No code. Merged as PR #84 (`92d51c3`) | none |
| Handoff (ledger sync) | 2026-12-10 | — | At Rich's request, after PR #85 merged (`44d4be1`). Wrote `handoffs/SQ11-pre-ledger-sync.md`: a session before SQ11 that audits squadra's ledger, `verb-contract.md` and glossary against claude-skills' design-to-board, t2-decomposition and wayfinder-port ledgers, its glossary map and its `squadra` call sites (cross-references, statuses and gates, rulings on both sides, contract against code, vocabulary, numbering, open asks), reports to Rich and fixes only what he approves. SQ11's gate and note number now follow it. No code | `handoffs/SQ11-pre-ledger-sync.md` (gate: this PR merged), then `handoffs/SQ11-fleet-host-layout.md` |
| Ledger sync (claude-skills) | 2026-12-11 | — | Gate checked (PR #86 merged, `a2a9591`; only dependabot PRs open; claude-skills `main` fast-forwarded to `4c72f3b`, then `97ce568` (#57, no squadra content)). Audited this ledger, `verb-contract.md` and the glossary against claude-skills' design-to-board, t2-decomposition and wayfinder-port ledgers (handoff-skill's has no squadra reference), `GLOSSARY-MAP.md`, both `GLOSSARY-SETTLED.md` and `plugins/` (five read-only subagents, each finding re-checked). Contract: no break; design-to-board's 235 tests pass against `main`. Took **N48**: T2-D13 (1)'s two-trust-domain refusal joins SQ13 as (e); `/ask-juval` on SQ13's gate (board-knowledge `sessions/2026-12-11-juval-sq13-credential-gate-scope.md`, uncommitted there), adopted as written, row SQ13 rewritten; the sandbox CODEOWNERS paths join claude-skills T2-r5; no "through merges" row. Fixed here: `verb-contract.md` (DB-D10, `origins`' null `parent`, the stale "only place" line), `docs/design/board-provider-seam.md`'s `[board]` example (`claim_scope` required), N39's pointer to DB-D21 and DB-D23, PRs #81 and #84 named in the N46 and N47 rows, SQ15 gains `cli.py:200`'s help, new row SQ16 (`init` ignores `FLEET_HOME`), SQ11's row and handoff take N49. Left as found: the "slice" wording in GLOSSARY-SETTLED's Increment row (claude-skills rejects "slice" for Subsystem too; no conflict on Increment); SQ12 already carries the Attempt and Relinquish glossary fixes. claude-skills side: PR #58 (`docs/squadra-ledger-sync`: runbook's SQ8 minimum and stale `init --check` lines, design-to-board's `e89d938` label and dated pointers, t2's T2-r5 dependencies and stale lines, wayfinder-port's adapter box and SQ1 label) | none: SQ11's handoff stands, now pointing at N49 |
| SQ11 | 2026-12-11 | SQ11 | PR #88. Gate checked (PR #87 merged, `d57b3cd`; only dependabot PRs open; `main` and this worktree at `origin/main`; `worktree-pr80-fixes` has nothing beyond `main`). Facts 1–12 verified, corrections in N49. `/ask-juval` blind on the layout, then three follow-ups (ADO support and the board seam, Eric's two routed points, items A and B at Rich's request); `/ask-eric` on the names. Rich ruled one question at a time: data disk at SQ10's VM start, GitHub-only, Eric's names, the layout and provisioning as written, C3 as changed, C2, SQ7h as an allowlist before the first live run, CODEOWNERS on gswa-backend. Took **N49**; rows SQ7c, SQ7h, SQ7i, SQ10–SQ14 updated, SQ17–SQ19 added. Session files in board-knowledge `sessions/` (uncommitted). No code, no VM start | none |
| Handoff (SQ7g2 refresh) | 2026-12-11 | — | At Rich's request, after PR #88 merged (`65a73dd`). SQ7g2 is next (SQ7g1's row), but its section of `handoffs/SQ7g-workspace-import.md` was last edited at N45 (`6847cc3`). Wrote `handoffs/SQ7g2-pre-refresh.md`: eleven drift items to verify (the clone wording, the reading list, glossary wording against N47 and SQ12, the exit triggers against N47's endings, Attempt numbering in the tests, the review-response path N47 leaves to SQ7g2, fleet root under N49, ADO frozen, the release gate, the unpriced resumable exit, Eric's owed names), `/ask-juval` then `/ask-eric`, Rich rules, recorded as N50. Row SQ7g2 gated on it. No code | `handoffs/SQ7g2-pre-refresh.md` (gate: this PR merged); then SQ7g2 from the refreshed `handoffs/SQ7g-workspace-import.md` |
| SQ7g2 refresh | 2026-12-14 | SQ7g2 | Gate checked (PR #89 merged, `2dba8a9`; only dependabot PRs open); this worktree and `main` fast-forwarded to `origin/main`; `feat/board-writes` recreated on push. Drift verified (N50: item 11 half-stale, facts 1, 2, 5, 8 history, timeout routing, contained flow always Attempt 1). `/ask-juval` blind on the refresh, then Rich ruled SQ12's order; `/ask-eric` on the names and texts; Rich ruled four more points one at a time. Two session files in board-knowledge `sessions/` (uncommitted, Choice filled). SQ7g handoff's SQ7g2 section rewritten as SQ7g2a and SQ7g2b, Context, reading list, Names, facts status, SQ7g5 and Out of scope updated; rows SQ7g2, SQ7g2a, SQ7g2b, SQ7g3, SQ7g5, SQ10, SQ12, SQ14, SQ18 and SQ20; N50. No code | `handoffs/SQ7g-workspace-import.md` (SQ7g2a next; gate: this PR merged) |
| SQ7g2a | 2026-12-14 | SQ7g2a | Gate checked (PR #90 merged, `b61cd63`; only dependabot PRs open); `feat/board-writes` already at `origin/main`. Facts verified (N51). Built: `BundleWorkspaceAccess.import_commits` (root refused, ref deleted first, no-follow copy to `fleet_root/<item>/commits.bundle`, only the branch fetched from its absolute path), `CommitsKept`/`QuarantinedTip`/`NoCommitsKept`/`NoCommitsCause`, `BUNDLE_FILENAME`/`bundle_path`, `verify_quarantined_tip`, `commits_present` counted in `FLEET_HOME`, the dry-run import and approximation, finalize deleting `refs/squadra/quarantine/<item>/*`, Quarantine ref glossary entry and settled row, ADR-0002 §3. Tests: N41's inverted, stale-ref, same-key through a real tick, root, the bundle tests with fleet root outside `FLEET_HOME`, the five markers, dry run writes no ref, finalize deletes only the Increment's refs. Nothing cut. ruff, pyright, 1284 tests green | `handoffs/SQ7g2a-pre-merge-review.md` (`/code-review high` of PR #91 first); then SQ12 (N50), which has no handoff yet. SQ7g3 and SQ7g5 may run from `handoffs/SQ7g-workspace-import.md` |
| SQ7g2a review | 2026-12-14 | SQ7g2a | `/code-review high` of PR #91 (seven findings); Juval on items 1, 3 and the three nits, all accepted by Rich (N52). Built on `feat/board-writes`: the claim deletes the Attempt's quarantine ref (`CleanupAccess.delete_quarantine_ref`, Eric's name) and the import only adds, through a scratch ref (items 1, 3); the import logs what it kept (nit 6); the copy writes through short writes (nit 5); nit 7 to SQ7g3. ADR-0002 §3 restated. Eric's Quarantine ref wording and settled row, ruled by Rich 2026-12-15. ruff, pyright, 1301 tests green | none; SQ12 next (N50) |
| SQ7g2a residuals | 2026-12-15 | SQ7g2a | Gate checked (PRs #91 and #92 merged, `9547f64`; only dependabot PRs open); this worktree fast-forwarded to `origin/main`. `/ask-juval` blind on where review items 2 and 4 belong; `/ask-eric` on the new cause's name and "intake"; Rich: "Accept all" (N53). Row SQ21 and its handoff written; SQ7g2b, SQ10 and the release gate updated. Session files in board-knowledge `sessions/` (uncommitted). No code | SQ12 next (no handoff yet), then `handoffs/SQ21-agent-file-intake.md`; SQ21 may run first |
| SQ21 | 2026-12-16 | SQ21 | Gate checked (PR #93 merged, `3fc71a0`; only dependabot PRs open); `feat/board-writes` already at `origin/main`, recreated on push. Test 3 run first, on git 2.45.0, 2.46.0 and 2.56.0: the flag acts on a bundle from 2.46 (N54). Built: the bundle's size cap and `BUNDLE_TOO_LARGE`, `fetch.fsckObjects` on `_fetch` only, `read_manifest` bounded, no-follow and never raising, over one shared `open_squadra_file`; ADR-0002 §3. `/ask-eric` not run (only Rich can invoke it). ruff, pyright, 1325 tests green. After the PR opened, Rich placed the names and the partial pack in SQ22 | `handoffs/SQ22-names-and-partial-pack.md` |
| SQ22 | 2026-12-16 | SQ22 | Gate checked (PR #94 merged, `da218a3`; only dependabot PRs open); `feat/board-writes` fast-forwarded to `origin/main`. `/ask-eric` on SQ21's names and the scratch repository's, accepted in full by Rich with the new `BUNDLE_REFUSED` phrase, applied in its own commit. Built: the import through a scratch repository, with `index-pack --fsck-objects` first; the new tests failed on the old code. Checked on git 2.34.1, 2.45.0 and 2.56.0: the 2.46 floor is gone (N55). ADR-0002 §3. After the PR opened, `/code-review high` found one issue; Juval's answer accepted in full and built on the same branch (`git_dir=`, the host-policy tests). ruff, pyright, 1342 tests green | — (SQ12 is next, no handoff yet) |
| Handoff (SQ12) | 2026-12-16 | — | At Rich's request, after PR #95 merged (`8653e9c`). Read N47, N49, N50 and the advisor sessions SQ12 draws on. Wrote `handoffs/SQ12-glossary-and-adr-0007.md`. Found: a rehost revokes a credential N49 made per host; "every tick" against N47's must-not list; a PR-stage Attempt with no host against the Holder and Relinquish texts; four wording points. Nothing ruled | `handoffs/SQ12-glossary-and-adr-0007.md` |
| SQ12 | 2026-12-17 | SQ12 | PR #97. Gate checked (PR #96 merged, `e9d8c1b`; only dependabot PRs open); `feat/board-writes` already at `origin/main`, recreated on push. Rich sent the three conflicts to Juval; three consults of Juval and three of Eric, all adopted (N56). Glossary, settled rows, ADR-0007, ADR-0004's amendment. No code. ruff, pyright, 1342 tests green | `handoffs/SQ7g-workspace-import.md` ("SQ7g2b"; check it for drift since SQ21 and SQ22 first) |
| SQ7g2b | 2026-12-18 | SQ7g2b | PR #98. Gate checked (SQ7g2a, SQ21, SQ22, SQ12 merged; `8d5b075`, PR #97; only dependabot PRs open); `feat/board-writes` at `origin/main`, recreated on push. `/ask-juval` on the exit record, adopted by Rich; `/ask-eric` twice on its names and five more, confirmed by Rich (N57). Built: the resumable exit, the pending exit and its fact, the exit record, N47's ending records and Eric's texts in both dialects, the declined claim. New `tests/test_exit.py` (Juval's exit test over five triggers, one-tick and interrupted; the no-bundle exit; the planted record; the record surviving the next claim; refused and unwritable pending exits; dry run) and `tests/test_ending_texts.py`. ruff, pyright, 1412 tests green | `handoffs/SQ7g-workspace-import.md` ("SQ7g3") |
| SQ7g2b review | 2026-12-19 | SQ7g2b | PR #98. `/code-review high` (Rich): three findings, all real; `/ask-juval` on all three, adopted by Rich (N57, review fixes). Built in #98: the model-gated requeue (`requeue_refusal`), one predicate for the workspace guard and one for the runner cap, and the NUL refusal found while testing. New `tests/contract/test_resumed_exit_contract.py` and `tests/test_exit_guards.py`, the `requeue_refusal` table; each checked against a mutation of its fix. Handoff, ADR-0004 decision 1 amended. ruff, pyright, 1485 tests green | `handoffs/SQ7g-workspace-import.md` ("SQ7g3") |
| SQ7g2b review 2 | 2026-12-19 | SQ7g2b | PR #98. A second `/code-review high` (Rich): two findings, both real; `/ask-juval` on both, `/ask-eric` on the new field, both adopted by Rich (N57, round two). Built in #98: the gather's kept tip carried into the pending exit (`gather_import`), the stricter parser, `claimed` kept on a hand-delivered Reaped item, the view-read audit; the GitHub memo found and fixed in the contract test. ruff, pyright, 1503 tests green | `handoffs/SQ7g-workspace-import.md` ("SQ7g3") |
| SQ7g2b review 3 | 2026-12-21 | SQ7g2b | PR #98. A third `/code-review high` (Rich): eight findings; `/ask-juval` on all, adopted by Rich, with an admission rule and a stopping rule (N57, round three). Built in #98: the requeue written first (a board refusal writes nothing and keeps the pending exit), orphaned pending exits counted and logged, two narrowings, the between-ticks test with SQ10's strict xfail. New row SQ23; SQ10 and SQ14 rows extended. ruff, pyright, 1511 tests green, 1 xfailed | `handoffs/SQ7g-workspace-import.md` ("SQ7g3") |
| SQ7g2b review 4 | 2026-12-21 | SQ7g2b | PR #98. A fourth `/code-review high` (Rich), scoped by the stopping rule: one finding (a non-ASCII digit directory name in `fleet_root` crashes the orphan scan). It fails the admission rule's reachability test (a hand edit of `fleet_root`); Rich: ledger line on SQ23, no code change. #98 ready to merge | `handoffs/SQ7g-workspace-import.md` ("SQ7g3") |
| Handoff (SQ13) | 2026-12-28 | — | At Rich's request, after PR #99 merged (`5901024`). Read N37, N38, N40, N47 to N49 and Juval's 12-11 and 12-06 sessions. Wrote `handoffs/SQ13-credential-gate.md`. Rich: split SQ13 into SQ13a, SQ13b and SQ13c; SQ19 now waits for SQ13a. Found: read literally, the docker allowlist drops the agent's `ANTHROPIC_API_KEY`; an SSH remote to github.com uses the host's own key; an empty `gh` config directory doesn't hide a keychain login (gh 2.101.0 source, not run); nothing in `src/` pushes or opens a PR, and no row covers wiring it. Four decisions left for Rich, in the handoff. No code | `handoffs/SQ13-credential-gate.md` (SQ13a) |
| SQ13a | 2026-12-28 | SQ13a | Gate checked (PR #100 merged; only dependabot #13, #14 open). Decision 1 put to Juval (`sessions/2026-12-28-juval-sq13a-docker-api-key.md`); Rich ruled option B. Built: docker's environment as an allowlist with the full environment built above `DockerRun`; the agent's key on `up` only, injected from `agent_environ` (fleet-tick) or `agent_environ_from_host` (tick); (e) as `same_trust_domain`. ADR-0002 §11 updated, N38 closed (N58). Found: gswa-backend's compose mounts `FLEET_WORKTREE` and names no API key. ruff, pyright, 1530 tests green | `handoffs/SQ13-credential-gate.md` (SQ13b) |
| SQ13a (claim check) | 2026-12-29 | SQ13a | Juval consulted twice on the deviation (`sessions/2026-12-29-juval-sq13a-secrets-shape.md`, `-agent-key-claim-check.md`): kept, plus a required claim check; his blocking question is unanswerable from the code and withdrawn. Rich: build the check. Built: `agent_credential_present`, `TickSeams.agent_credential` (fail-closed), checked first in the claim guard; dry run assumes and says so; README's preflight list. The single `AgentSecrets` projection is left for a later row (N58). ruff, pyright, 1546 tests green | `handoffs/SQ13-credential-gate.md` (SQ13b) |
| SQ13a (review 2) | 2026-12-30 | SQ13a | PR #101. `/code-review high` (Rich): six findings. Three fixed (`89d2cd4`: the passthrough can't restore a proxy credential, `strip_userinfo` past a `/` in the password, more credential names). Two to Juval (`sessions/2026-12-30-juval-agent-credential-compose-interpolation.md`), adopted by Rich: API-key-only as the agent's credential, documented; the compose interpolation check goes in SQ7h1, a README migration line meanwhile (N58). Finding 4 to Juval twice, adopted: a bad passthrough list refuses claims only, with no passthrough, and the tick exits 0. Then the dry run's exit, to Juval (option C), adopted: a dry run exits 3 when a pure claim precondition fails, whatever the board holds. Then the every-tick log and the remote, to Juval twice, adopted: the sync's fetch certifies the remote, an unset URL refuses, an unavailable remote refuses claims only, a 120s fetch timeout, `install-units` adopts the origin. ruff, pyright, 1646 tests green | `handoffs/SQ13-credential-gate.md` (SQ13b) |
