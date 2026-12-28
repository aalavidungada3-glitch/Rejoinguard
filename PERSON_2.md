# Person 2: decision and commit

Your part decides what happens to each operation, and makes sure it is applied at most once.

| File | What it does |
|---|---|
| `worker.py` | Every second: release waiting work, lock an item, process it |
| `engine/locks.py` | Lets only one worker handle an item at a time |
| `engine/process.py` | **Rewritten.** The order of steps, safe bypass and hold limits |
| `engine/evaluate.py` | Gets fresh state and evidence, runs all checks, saves the decision |
| `engine/dependencies.py` | **New.** A prerequisite counts only once it is COMMITTED |
| `policies/access.py` | **New.** The rule for administrators, and when a request may go first |
| `engine/precondition.py` | "Apply only if the item is still at version N" |
| `engine/decision.py` | FAIL rejects, UNKNOWN quarantines, all PASS accepts |
| `engine/commit.py` | Commits or cancels, with the intent saved first |
| `engine/settled.py` | **New.** Moves the application-commit checkpoint |
| `engine/review.py` | Reviewer evidence and requests to close |

## The order in `step`

1. If a call has no answer yet, ask again before judging anything.
2. Close what a reviewer asked to close.
3. Judge in queue order. The first may commit. A later one may commit only if `safe_to_pass`
   agrees for every operation still ahead of it.

## Safe bypass: your main research claim

`docs/SAFE_BYPASS.md` has the exact claim and the proof. Be able to explain it without notes.

For administrators, `can_reorder` tries every way in which the requests ahead can end. The request may go first
only if nothing changes in any of them. For stock, a shorter rule is enough:

A sale of q may pass if stock is enough in **every** possible outcome of the operations ahead.
Stock then stays at zero or above in each of those outcomes after the sale too. So no earlier
operation can lose the stock it needed.

`test_same_final_result_as_strict_fifo` checks the result: the same operations commit as with strict
order, but they are decided at least as early.

## Be ready to answer

- **Is this not just escrow?** The worst-case check is. The difference is that requests that must wait keep
  their place. See the last part of `docs/SAFE_BYPASS.md`.
- **Why not try every future for long queues too?** 8 requests have 256 futures, 20 have a million. Longer
  queues use quick bounds that may wait too often but are never wrong.

- **How is bypass different from skipping?** Skipping looks only at today's stock. See
  `test_a_sale_never_takes_stock_an_earlier_one_needs`.
- **Why can the core refuse when the policy says SAFE?** A bypass changes the version, which would
  break an earlier operation that asked for an exact version.
- **How do you close an operation whose commit has no answer?** `cancel` writes a CANCELLED receipt.
  If the commit already happened, the operation stays COMMITTED. If it arrives later, it is refused.
- **What are the two checkpoints?** One says what was received, the other what is finished. See
  `docs/ARCHITECTURE.md`.
- **When does the hold clock run?** Only while the first operation is stuck with others behind it.

Your tests: `test_access.py`, `test_p2_*.py`, `test_random_faults.py`
