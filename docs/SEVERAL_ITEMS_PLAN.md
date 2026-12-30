# Plan: one operation that touches several items

Status: agreed on 30 December 2026. No code is written yet. It starts after stage 1 of the ML plan (the PRD).

**Goal.** One signed request changes several items of one application, all of them or none. Example: "make
field-asha an administrator of PAYROLL and of SERVER-1". Today this needs two requests, and one may fail.

## What stays the same

- A request for one item keeps its format, its signature and its result. `tests/vectors/signing.json` only gets new examples.
- All items belong to the same application, so its own database can change them in one transaction. A request over
  two applications is not part of this plan. It would need a different kind of commit.

## Proposed rules

| Part | Rule |
|---|---|
| Format | `protocol_version: "2"` with one more field, `more_items`: a list of `{action, resource_type, resource_id, payload}`. At most 5 items in total, each item once. Version "1" stays valid. |
| Permission | The device needs the permission for **every** item. If one is missing, the whole request is refused. |
| Queue | The request gets a place in the queue of each item. All places are given in one transaction. |
| Decision | PASS if every item passes. FAIL if one fails. Otherwise UNKNOWN, and it waits. |
| Bypass | A request for several items **never passes others**. It commits only when it is first in all its queues. |
| Being passed | A request for one item may pass it, if the present SAFE rule holds for that item. |
| Commit | The application checks the version of every item and changes all of them in one transaction, with one receipt. |
| Applications | An adapter must say that it supports this. For the others the request is refused with `MULTI_ITEM_UNSUPPORTED`. |

## Why it cannot block itself

- **Locks:** intake and worker always take the locks in alphabetical order of the item. If the worker does not get
  all of them, it gives back those it has and tries again later.
- **Queues:** all places of a request are given while all its items are locked. So two requests that share items have
  the same order in every shared queue, and there is no circle in which each waits for the other.

## The proof of safe bypass

`docs/SAFE_BYPASS.md` assumes that a request changes only its own item. That is no longer true, so the proof needs a
new part, written **before** the code:

1. The state becomes one state per item. Strict order becomes the order in which places are given.
2. A request M for several items commits only when it is first everywhere. So it never moves forward.
3. If x, for item A, passes M, SAFE on A must show two things for every set of stopped requests: the part of M on A
   is accepted or refused exactly as before, and the final state of A is the same. The result of M on its other items
   does not depend on A, so the result of M as a whole does not change either.

Point 3 is the difficult one. If it does not hold, x must wait behind M. That is safe, but slower. A random test with
several items against strict order must support the proof, like `test_same_final_result_as_strict_order` does today.

**The cost:** a held request for several items can hold up all of its queues, not one.

## Files that change

| Part | Files |
|---|---|
| Format and signatures | `contracts/envelope.py`, `contracts/signing.py`, `scripts/make_vectors.py`, the three SDKs |
| Database | New table `operation_items (operation_uid, resource_key, queue_index)`, one migration that also fills it for old requests |
| Intake | `placement.py`, `admission.py`, `waiting.py`: places, limits and prerequisites for each item |
| Engine | `process.py`, `evaluate.py`, `commit.py`, `locks.py`, `worker.py` |
| Applications | `contracts/ports.py`, the access adapter and its receipt, `certify.py` |
| Proof, tests, documents | `docs/SAFE_BYPASS.md`, a random test against strict order, crash and deadlock tests |

## Order of work

1. The new proof, with a random test of the rule alone, without a database. If point 3 fails, choose "x waits".
2. Format, shared examples and the three SDKs.
3. Table, intake and locks. Then engine and commit. Then the access adapter.
4. Demo step, documents and the full check.

Each step is one commit, and all existing tests must pass after each.

## Effect on the ML plan (the PRD)

- `per_day` counts requests on "the same item". With several items it must be checked for each of them, and one
  exceeded limit holds the whole request.
- The daily limit is read while **one** item is locked. It must then be all of them, in the same order as above.
- The PRD plans migration `0005` for the risk table. The one that comes second must be `0006`.

## Decisions

| | Question | Decision |
|---|---|---|
| 1 | Which application first? | Administrator access, because it is the main demo. Its rule for each item stays the same |
| 2 | May a request for several items pass others? | No, in this version. The proof stays short |
| 3 | Before or after stage 1 of the PRD? | After. Stage 1 is smaller, and is already tried on requests for one item |
