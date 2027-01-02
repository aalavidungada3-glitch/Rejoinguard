# Safe bypass: the claim and its proof

**Claim.** A request may pass held requests and be done early. In the end, the same requests have taken
effect, and the state is the same, as if everything had been handled in strict queue order.

## Words

- A queue Q = e1, ..., en holds the requests ahead of x that have no result yet. s is the current state.
- `after(s, e)` is the next state, or nothing if the application's rule refuses e in state s.
- Some requests in Q will be **stopped**: declined by a reviewer, closed by a time limit, or without their
  prerequisite. D is the set of stopped requests. RejoinGuard does not know D yet. It can be any subset of Q.
- `play(s, list, D)` handles the list in order: it leaves out D and refused requests, and returns the final
  state and the set of requests that took effect.

## Rules

- **PASS:** x is valid after `play(s, Q, D)` for every D. **FAIL:** for none. **UNKNOWN:** otherwise.
- **SAFE:** x may go first if `play(s, [Q, x], D) = play(s, [x, Q], D)` for every D.
- x commits early only if it is PASS and SAFE.

## Proof

Assume that all requests of an item change only that item, that `after` always gives the same answer for the
same input, that the decision to stop a request does not depend on whether x went first, and that no other
program changes the item. If one does, the version check stops the commit and everything is judged again.

1. **One step.** Let D be the set that is really stopped later. If x is SAFE, `play(s, [Q, x], D)` equals
   `play(s, [x, Q], D)`, because this holds for every D. So moving x to the front changes neither the final
   state nor which requests take effect. Requests behind x start from the same state in both cases, so
   nothing changes for them either.
2. **Early refusal.** If x is FAIL, it is refused after `play(s, Q, D)` for every D. Strict order refuses it
   too, so removing it now changes nothing.
3. **All steps.** RejoinGuard's order comes from strict order by a finite number of such steps. By induction,
   the end is the same. The application's rule also holds at every moment, because each commit checks it.

One detail for careful readers: the time limit of a held request runs only while something waits behind it. If x
goes first, the held request can get more time, so a different D may happen. The claim compares both orders for the
**same** D. It does not say that the time limit ends at the same moment.

Requests over the daily limit, and requests that the risk score marks, wait **before** the queue (`intake/placement.py`). The
score is computed once, when a request arrives, so it cannot depend on whether another one went first. These requests are not in Q and do not enter
the proof. When a reviewer allows one, it joins at the end like a new request. Two things follow:

- The guarantee is about queue order, the order in which requests get a place. It is not about the order in which
  they arrive.
- An honest request that is held can lose the last free place to a later one.

## How the policies decide it

- **Admin access** (`policies/access.py`): up to 8 requests ahead, every D is tried, so the rule above is
  tested literally. For longer queues, quick bounds are used. They say SAFE only if every request ahead would
  have a place even in the worst case. They can hold back a safe request, but never pass an unsafe one.
- **Stock** (`policies/counter.py`): a sale is SAFE if the stock is enough in the worst case.

## Evidence

`test_same_final_result_as_strict_order` compares 3,000 random queues of the admin rule with strict order, and
`test_same_final_result_as_strict_fifo` does this for stock. `test_same_result_as_strict_order_with_holds` does it with holds
before the queue, on PostgreSQL. These tests support the proof. They do not replace it.

## Compared with escrow (O'Neil, 1986)

Escrow also uses the worst case, so that part is **not new**. The difference is what happens to requests that
cannot be guaranteed. Escrow answers them at once with "no", and later requests may take what they needed. RejoinGuard
keeps their place in the queue. `eval/results.md` shows both sides: escrow decides more before the review, and
RejoinGuard always ends like strict order. Do not claim that RejoinGuard is faster than escrow.

A full search of the literature is still needed before you call any of this new in a paper.
