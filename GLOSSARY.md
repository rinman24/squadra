# squadra fleet

squadra drives unattended Claude implementation fleets, each against one target
repository and one board; the board is the source of truth. At the board adapter, an Increment is represented by
one Issue (ADO: work item); its Tasks are the Issue's child items.

## Language

**Fleet**:
The named claimant that takes Increments from one board and delivers them into one repository. Its identity is its name (`[fleet] name`): the name marks its claims on the board, through the tag prefix derived from it, and its resources on the host (units, sandbox projects, fleet root). A fleet with a different name is a different fleet, so the name never changes while any of its Increments is in flight. One `squadra.toml` configures one fleet; a second board is a second fleet.
_Avoid_: Instance, squadra instance (a deployment word), deployment, board (the board is what a fleet claims from, never the fleet)

**Host**:
A place fleets run: each fleet's fleet home, fleet root and units, their sandboxes, and one trust domain's credential. Its identity is its host id, configured once per host and never in a repository; the machine, VM or berth under it does not make it the same host. Host ids are not built yet: see ADR-0007.
_Avoid_: Node, machine, server, fleet host. A fleet-host (the VM squadra's `docs/fleet-host/` provisions) carries one host; billet's berth may be one.

**Fleet home**:
A fleet's clone of its repository on one host, named by `FLEET_HOME`: where its `squadra.toml` is read and its Attempts' commits are imported, verified and pushed. Each fleet has its own on each host; a rehost makes a fresh one on the new host.
_Avoid_: Target repo (the repository is the remote one the fleet delivers into)

**Fleet root**:
Where a fleet records, on one host, what it is doing there: each Increment's status, when it was claimed and from which base commit, its pending exits and the exit record each finished exit leaves, the supervisor log, and the stamps of the fleet's name and the host id. Each fleet has its own on each host, never shared and never copied by a rehost. It belongs outside the fleet home and the workspace directory; until board-writes SQ7i moves it, the default is still inside the fleet home.
_Avoid_: Cache (the base commits it records exist nowhere else on the host's side while their Attempts run), state directory (state is the board's word)

**Increment**:
One board item taken through the fleet as a single unit of delivery. Its identity is the board item: every claim and Attempt of it, and every branch and PR an Attempt makes, belongs to the same Increment. It is delivered when one of its PRs merges.
- _Vertical_: delivers a behaviour observable end to end.
  An increment need not change a service to be vertical. The increment whose delivery first makes the behaviour observable end to end is vertical, even when earlier increments built every service it uses.
- _Foundation_: delivers no behaviour of its own; exists so that the later increments it names can. Not vertical, by definition.

An increment with neither attribute is still an increment; the kind of change it makes is carried by its commit type, not by a name.
_Avoid_: Slice, vertical slice, infrastructure increment

**Claim**:
The board record that the fleet holds an Increment: its holder and its attempt number. A claim starts one Attempt and ends with it, unless it is rolled back before its sandbox has launched: then it is undone, no Attempt starts, and its number can be claimed again. When the attempt budget is exhausted the fleet declines to claim, so there is no claim and no Attempt. Today's claims record neither the holder nor the number as a field of its own: see ADR-0007.
_Avoid_: Lock, lease (only a fleet has a lease)

**Attempt**:
One claim of an Increment and all the work done under it: its workspace, sandbox and quarantine ref and, once pushed, its branch and PR. Its identity is the Increment plus its attempt number, counted from 1. Once the board records that its PR has opened, it is a PR-stage Attempt until it ends, even if the PR is closed first. An Attempt ends in exactly one of five ways: Finalized (its PR merged), Reaped (it failed, and the Increment is requeued), Escalated (it failed, and the Increment is left to a human), Relinquished (the Increment was withdrawn) or Rehosted (the fleet changed host, and the Increment is requeued). After a requeue, the next claim starts the next Attempt from a fresh workspace. When an Attempt ends short of delivery, its workspace is removed, and any commits it handed over that the fleet could import are kept in its quarantine ref; a forced rehost does neither. The attempt budget bounds how many of an Increment's Attempts may fail: only Reaped and Escalated are charged to it. Until ADR-0007 is built, the budget is still compared with the attempt number.
_Avoid_: Run (a run is the Runner's session), retry as a noun (Retry stays a verb, as in RetryIncrement), budget on its own (say attempt budget; the claim budget is a different count)

**Workspace**:
The git repository an Attempt's agent works in, mounted in its sandbox as `/work`. It lives outside `FLEET_HOME`, never inside it. The fleet makes it at the claim from `FLEET_HOME` at the base commit, with no remotes and no ref but the Attempt's branch, and records that base on the host. From then on it belongs to the agent: the host runs no git in it. Its commits reach the fleet only by import into `FLEET_HOME`, where they are verified and pushed. Each Attempt has its own workspace, and the next Attempt starts from a fresh one.
_Avoid_: Worktree (a linked worktree shares the fleet home's refs and config, which is exactly what a workspace must not do), clone and checkout (both mean the fleet home's own copy, in `repo.py`), increment workspace (a workspace belongs to one Attempt). Not billet's Workspace: fleet docs call that a berth.

**Quarantine ref**:
The ref in `FLEET_HOME`, `refs/squadra/quarantine/<item>/<attempt>`, that holds one Attempt's commits once the fleet has imported them from the bundle its agent handed over. `<item>` is the Increment's board item. The fleet verifies the commits and pushes them from here. When an Attempt ends short of delivery, its workspace is removed and its quarantine ref is kept, so this is where a human finds that Attempt's work; an Attempt that handed over no bundle has no quarantine ref, and its board comment says no commits were kept. The fleet deletes quarantine refs at two moments only, and only in its fleet home on the host it runs on at the time. When the Increment's PR merges, it deletes all of the Increment's quarantine refs there. And because an attempt number can be claimed more than once for one Increment, the claim deletes the ref under the number it takes, so a ref left there by an earlier Attempt is never read as the new Attempt's. Otherwise they stay until a human deletes them, and a rehost leaves the old host's where they are.
_Avoid_: Quarantine branch (it lives outside `refs/heads/` and is never a branch), quarantine on its own (an Increment held back is parked), release or promote (commits are pushed from the quarantine ref), archive (retired; nothing of the workspace is kept)

**Holder**:
Who holds a claim or a fleet lease: a fleet on a host, written (fleet name, host id). A PR-stage Attempt's claim is held by the fleet with no host, written (fleet name, no host), and the fleet acts on it from the host its fleet lease names. A fleet lease's holder always names a host. The claimant is always the Fleet; the holder adds where it holds. See ADR-0007.
_Avoid_: Owner (repositories and boards have owners), host on its own (a fleet holds, on a host)

**Fleet lease**:
The board record saying which host may run a fleet. Its holder renews it as it ticks and surrenders it at a rehost. A lease left unrenewed too long has expired: its host is taken to be asleep or gone, and a person may force a rehost. Expiry alone gives the fleet to no one: until a rehost, the lease still names the same holder. See ADR-0007.
_Avoid_: Host lock (the host is not locked: it can run other fleets), lock

**Rehost**:
Changing which host a fleet runs on. Every Attempt still held on the old host ends as Rehosted and its Increment is requeued. The old host then surrenders the fleet lease, and the new host takes it and claims afresh. In a forced rehost the old host is asleep or gone: once its lease has expired, a person runs the rehost on the new host, which ends those Attempts in its place. A PR-stage Attempt does not end: its claim names no host and stands as it is. A Rehosted Attempt advances the attempt number but is not charged to the attempt budget. Both hosts keep their host ids and credentials. See ADR-0007.
_Avoid_: Move (squadra moves items between states), migrate, handover

**Withdrawn**:
The terminal state of an Increment that will never be delivered: not claimable, not counted as done, reachable only before delivery. See ADR-0004.
_Avoid_: Cancelled, dropped, closed (a provider's word: on GitHub a closed issue can be done or withdrawn)

**Relinquish**:
What the fleet does when an Increment it holds in flight (one that carries the fleet's claim) is withdrawn by someone else. It acts from the host the claim names or, for a PR-stage Attempt, from the host its fleet lease names. It tears the sandbox down, imports any commits the agent handed over into the Attempt's quarantine ref, removes the workspace, parks `status.json` as `withdrawn`, removes the fleet's other tags and ends the claim last (`end_claim`, Relinquished). After a rehost, nothing of a PR-stage Attempt is on the new host, so the fleet only removes its tags and ends the claim. It writes no lifecycle state. It leaves any quarantine ref, pushed branch and PR for a human. The Increment stays Withdrawn and is not requeued. The Attempt's number is kept. See ADR-0004, and ADR-0007 for what is not built yet.
_Avoid_: Release (squadra and its target repos release software), roll back and reap (both requeue), abandon, drop

**Origin**:
The opaque reference an outside caller attaches when it queues an Increment. It is unique on the board, never reused, and never parsed by squadra. It is not the Increment's identity.
_Avoid_: Key, external ID

**Partial item**:
A board item a crash left mid-create: it carries its Origin but is in no Lifecycle bucket, so it is not an Increment and the tick never sees it. Queuing its Origin again finishes it when the request agrees with what is on the item, and is refused otherwise. See ADR-0005.
_Avoid_: Incomplete item (complete means delivered here), partial increment (partial qualifies item, never Increment)
