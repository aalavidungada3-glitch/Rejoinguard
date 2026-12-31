"""Data set C: real logins of Los Alamos National Laboratory, in the event format. An external check only.

The files auth.txt.gz and redteam.txt.gz come from csr.lanl.gov/data/cyber1. Put them into eval/risk/data/, which Git
ignores. One line of each:
  auth      time,source user,destination user,source computer,destination computer,auth type,logon type,orientation,result
  redteam   time,user,source computer,destination computer
A user stands for a device, the destination computer for an item, the logon type for an action.

All attacked users are kept, and a random sample of the other people. Two limits to remember:
- share_today sees only the kept users, so it is too high here.
- Accounts of computers and of the system (not U and a number) are left out: no person stands behind them."""
import csv
import gzip
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from eval.risk.events import Event

START = datetime(2027, 1, 4, tzinfo=timezone.utc)      # the data has seconds since its start, not dates
PERSON = re.compile(r"U\d+@")

def lines(path):
    path = Path(path)
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt", encoding="utf-8", newline="") as f:
        yield from csv.reader(f)

def read(auth, redteam, share: float, seed=0) -> list[Event]:
    """share: how many of the users who were not attacked are kept, from 0 to 1."""
    stolen = {tuple(x) for x in lines(redteam)}
    attacked, events = {user for _, user, _, _ in stolen}, []
    kept = {}       # user -> bool. Asked by name, so the order of the file does not matter
    for time, user, _, source, target, _, kind, orientation, result in lines(auth):
        if orientation != "LogOn": continue
        if user not in kept:
            kept[user] = user in attacked or bool(PERSON.match(user) and random.Random(f"{seed}-{user}").random() < share)
        if kept[user]:
            events.append(Event(START + timedelta(seconds=int(time)), user, kind, target, None,
                                "COMMITTED" if result == "Success" else "REJECTED", (time, user, source, target) in stolen))
    return events
