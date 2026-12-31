"""The one event format of the risk experiments. Every data set is a list of these, in admission order."""
import re
from datetime import datetime, timedelta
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

def check_set(data: DataSet, normal: DataSet) -> None:
    """The rules for a data set with thieves, and the same one without them. Raises ValueError."""
    check(data.events)
    check(normal.events)
    theft = {a.device: a.at for a in data.attacks}
    def need(ok, problem):
        if not ok: raise ValueError(problem)
    need(data.attacks and len(theft) == len(data.attacks), "each stolen device needs exactly one attack")
    need(all(data.start + timedelta(weeks=4) <= at < data.start + timedelta(weeks=8) for at in theft.values()), "thefts must be in weeks 5 to 8")
    need(theft.keys() == {e.device for e in data.events if e.is_attack}, "every thief, and nobody else, needs attack requests")
    need(not any(e.is_attack for e in normal.events), "the set without thieves has attack requests")
    need(data.systems == normal.systems and data.start == normal.start and data.devices == normal.devices, "both sets need the same start, systems and devices")
    need({e[:5] for e in data.events if not e.is_attack} <= {e[:5] for e in normal.events}, "the honest requests differ without thieves")
    for limit, admins in data.systems.values():
        need("root-admin" in admins and len(admins) <= limit, "each system needs root-admin, and no more administrators than its limit")
    for e in [*data.events, *normal.events]:
        need(e.at.tzinfo is not None, "times need a time zone")
        need(e.device in data.devices and e.item in data.systems, f"unknown device or system: {e.device}, {e.item}")
        need(e.action in ("grant_admin", "revoke_admin", "raise_limit"), f"unknown action {e.action}")
        need(e.subject is None if e.action == "raise_limit" else bool(re.fullmatch(r"field-[a-z0-9._-]{1,58}", e.subject or "")), f"unusable user name {e.subject!r} for {e.action}")
    need(all(e.is_attack == (e.device in theft and e.at >= theft[e.device]) for e in data.events), "from the theft on, all requests of a device are the thief's")
