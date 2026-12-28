"""Measures speed on this computer:  python -m eval.speed 1000
Report the computer together with the numbers. There is no network in this test, and one worker."""
import os
import platform
import statistics
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from eval.attacks import Laptop, Middleware
from rejoinguard.policies.access import AccessPolicy
from sdk.python import offline_client

SYSTEMS = 25

def main(count=1000):
    offline_client.SCRYPT_COST = 2**10
    Middleware.start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        labs, work = [], []
        for i in range(SYSTEMS):
            lab = Middleware(Path(folder), f"P{i}", 10_000, ["root-admin"], AccessPolicy())
            laptop = Laptop(lab, "a")
            labs.append(lab)
            for n in range(count // SYSTEMS):
                laptop.offline.record("grant_admin", "admin_access", lab.system, {"user": f"field-{n}"})
            work += [(lab, laptop, body) for body in laptop.offline.unsent()]
        times, start = [], time.perf_counter()
        for lab, laptop, body in work:
            t = time.perf_counter(); lab.send(laptop, body); times.append(1000 * (time.perf_counter() - t))
        received, start = time.perf_counter() - start, time.perf_counter()
        labs[0].work()
        decided = time.perf_counter() - start
        finished = sum(len(lab.look()[1]) - 1 for lab in labs)
    cuts = statistics.quantiles(times, n=100)
    lines = ["# Speed", "", f"- {date.today()}, {platform.platform()}, {os.cpu_count()} processors, Python {platform.python_version()}",
             f"- {len(work)} signed requests, {SYSTEMS} systems, one process, no network. All {finished} were committed.", "",
             "| Step | Result |", "|---|---|",
             f"| Check and save one request, median | {cuts[49]:.1f} ms |", f"| 95 of 100 are faster than | {cuts[94]:.1f} ms |",
             f"| 99 of 100 are faster than | {cuts[98]:.1f} ms |", f"| Requests received per second | {len(work) / received:.0f} |",
             f"| Requests decided and committed per second | {len(work) / decided:.0f} |"]
    (Path(__file__).parent / "speed.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if finished == len(work) else 1

if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 1000))
