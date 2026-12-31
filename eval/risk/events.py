"""The one event format of the risk experiments. Every data set is a list of these, in admission order."""
from datetime import datetime
from typing import NamedTuple

FINAL = ("COMMITTED", "REJECTED", "CLOSED")
OPEN = ("VALIDATED", "QUARANTINED", "WAITING_DEPENDENCY", "ACCEPTED_PENDING_COMMIT")

class Event(NamedTuple):
    at: datetime                # when the server admitted it, never the device's own clock
    device: str
    action: str
    item: str
    subject: str | None         # the user name in the request, or None if it has none
    status: str                 # how it ended, or an open status if it never did
    is_attack: bool
    decided_at: datetime | None = None      # when it ended. None: at once

class Attack(NamedTuple):
    device: str
    habit: str
    at: datetime        # the theft. The owner's own requests end here

class DataSet(NamedTuple):
    start: datetime
    events: list[Event]
    devices: dict[str, str]                     # name -> role
    allowed: dict[str, list[str]]               # name -> the systems it may change
    systems: dict[str, tuple[int, frozenset]]   # name -> (limit, administrators) at the start
    attacks: list[Attack]

def check(events) -> None:
    """Raises ValueError for a list that would give wrong signals without any other sign."""
    before = None
    for i, e in enumerate(events):
        problem = ("not in admission order" if before and e.at < before else
                   f"unknown status {e.status!r}" if e.status not in FINAL + OPEN else
                   "decided before it was admitted" if e.decided_at and e.decided_at < e.at else
                   "is_attack must be True or False" if type(e.is_attack) is not bool else None)
        if problem:
            raise ValueError(f"event {i}: {problem}")
        before = e.at
