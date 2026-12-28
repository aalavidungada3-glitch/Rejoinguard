"""Six ways to replay the same queue. RejoinGuard uses the real policy code from the middleware."""
from dataclasses import dataclass
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.ports import Snapshot
from rejoinguard.policies.counter import StockPolicy

@dataclass(frozen=True)
class Op:
    change: int               # +50 is a receipt, -40 is a sale
    held: bool = False        # must wait for a reviewer
    confirmed: bool = True    # what the reviewer will say

@dataclass
class Result:
    stock: int
    committed: list[int]      # positions in the queue, in commit order
    early: int                # decided while a receipt was still waiting for review

def stop_at_first(stock, ops) -> Result:
    """A: apply in order and stop at the first problem."""
    done = []
    for i, op in enumerate(ops):
        if op.held or stock + op.change < 0: break
        stock += op.change; done.append(i)
    return Result(stock, done, len(done))

def blind(stock, ops) -> Result:
    """B: apply everything that is not held, without checking."""
    done = [i for i, op in enumerate(ops) if not op.held]
    return Result(stock + sum(ops[i].change for i in done), done, len(done))

def fifo(stock, ops) -> Result:
    """C: strict order with a check at commit. A held operation blocks everything behind it."""
    done, early, waiting = [], 0, False
    for i, op in enumerate(ops):
        waiting = waiting or op.held
        if not (op.held and not op.confirmed) and stock + op.change >= 0:
            stock += op.change; done.append(i)
        early += not waiting
    return Result(stock, done, early)

def skip_held(stock, ops) -> Result:
    """D: step over held operations and check stock at commit. If stock is short, try again later."""
    done, final, early = [], set(), 0
    for reviewed in (False, True):
        progress = True
        while progress:
            progress = False
            for i, op in enumerate(ops):
                if i in final or (op.held and not reviewed): continue
                if op.held and not op.confirmed: final.add(i); continue
                if stock + op.change >= 0:
                    stock += op.change; done.append(i); final.add(i); progress = True
        if not reviewed: early = len(final)
    return Result(stock, done, early)

def escrow(stock, ops) -> Result:
    """E: O'Neil's escrow method (1986). Every request gets its answer at once: yes only if the stock
    is enough in the worst case, otherwise no. A held receipt does not count until it is confirmed."""
    done, late = [], []
    for i, op in enumerate(ops):
        if op.held: late.append(i)
        elif stock + op.change >= 0: stock += op.change; done.append(i)
    for i in late:
        if ops[i].confirmed: stock += ops[i].change; done.append(i)
    return Result(stock, done, len(ops) - len(late))

POLICY = StockPolicy(review_above=0)

def envelope(i, op) -> Envelope:
    return Envelope(protocol_version="1", payload_schema_version=1, tenant_id="t", application_id="a",
        client_id="c", operation_id=str(i), epoch=1, sequence=i + 1, resource_type="s", resource_id="x",
        action="receipt" if op.change > 0 else "sale", payload={"quantity": abs(op.change)},
        previous_operation_hash="", key_id="k", signature="")

def rejoinguard(stock, ops) -> Result:
    """The same steps as engine/process.py, without the database."""
    envs = [envelope(i, op) for i, op in enumerate(ops)]
    waiting, done, early = list(range(len(ops))), [], 0
    for reviewed in (False, True):
        progress = True
        while progress:
            progress, ahead = False, []
            for i in list(waiting):
                op, snap = ops[i], Snapshot(version=0, state={"quantity": stock})
                evidence = [] if op.held and not reviewed else [
                    {"kind": "CONFIRMATION", "finding": "SATISFIED" if op.confirmed or not op.held else "NOT_SATISFIED"}]
                answer = POLICY.evaluate(envs[i], snap, ahead, [], evidence).outcome
                if answer == "FAIL":
                    waiting.remove(i); progress = True
                elif answer == "PASS" and (not ahead or POLICY.can_reorder(ahead, envs[i], snap) == "SAFE"):
                    stock += op.change; done.append(i); waiting.remove(i); progress = True
                    break
                else:
                    ahead.append(envs[i])
        if not reviewed: early = len(ops) - len(waiting)
    return Result(stock, done, early)

METHODS = {"A stop at first": stop_at_first, "B blind": blind, "C strict FIFO": fifo,
           "D skip held": skip_held, "E escrow": escrow, "RejoinGuard": rejoinguard}

def differs_from_strict_order(stock, ops, result) -> bool:
    return set(result.committed) != set(fifo(stock, ops).committed)

def priority_violations(stock, ops, result) -> int:
    """Failed operations that had enough stock if we count only the operations ahead of them.
    In other words, a later operation took what they needed."""
    done, count = set(result.committed), 0
    for i, op in enumerate(ops):
        if i in done or (op.held and not op.confirmed): continue
        ahead = sum(ops[j].change for j in done if j < i)
        count += stock + ahead + op.change >= 0
    return count
