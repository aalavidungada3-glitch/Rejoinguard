"""Run while Docker is up:  python -m scripts.demo
Adds its own systems, codes and items, so it can be run again and again."""
import json
import os
import secrets
import sys
import tempfile
import time
import uuid
import httpx
from sqlalchemy import create_engine, text
from rejoinguard.intake.enroll import add_staff, enroll_client
from scripts.local import local_url, rejoinguard_url
from sdk.python.offline_client import OfflineClient

API = os.environ.get("API", "http://127.0.0.1:8000/api/v1")
FINAL = ("COMMITTED", "REJECTED", "CLOSED")
db, run, SEEN = create_engine(rejoinguard_url()), uuid.uuid4().hex[:6].upper(), []

def wait_for_server():
    """Right after `docker compose up`, the server needs a few seconds."""
    for _ in range(60):
        try:
            if httpx.get(f"{API}/ready", timeout=3).status_code == 200: return
        except httpx.HTTPError: pass
        time.sleep(1)
    sys.exit(f"RejoinGuard does not answer at {API}. Is Docker running? Try: docker compose ps")

wait_for_server()
staff = {role: httpx.Client(headers={"Authorization": f"Bearer {add_staff(db, 't1', role, hours=1)}"}, timeout=30)
         for role in ("ADMIN", "REVIEWER")}

def prepare(database, *statements):
    """What the owner of the application does by hand: adds a system, a code or an item."""
    with create_engine(local_url("postgres", "POSTGRES_PASSWORD", database)).begin() as c:
        for s in statements: c.execute(text(s), {"n": run})

def note(answer):
    SEEN.append(answer.split(" ")[0])
    return answer

class Device:
    def __init__(self, app, grants):
        self.name = f"device-{uuid.uuid4().hex[:6]}"
        path = os.path.join(tempfile.mkdtemp(), "device.db")
        self.offline = OfflineClient(path, "t1", app, self.name, password=secrets.token_hex(16))
        token = enroll_client(db, "t1", app, self.name, self.offline.public_key(), grants)
        self.http = httpx.Client(headers={"Authorization": f"Bearer {token}"}, timeout=30)

    def send(self, bodies):
        r = self.http.post(f"{API}/operations/sync", json={"operations": bodies})
        r.raise_for_status()
        return r.json()["results"]

    def ask(self, action, kind, item, payload):
        self.offline.record(action, kind, item, payload)
        return self.offline.sync(self.send)[0]["operation_uid"]

class Laptop(Device):
    def __init__(self, **limit):
        super().__init__("access", [
            ("grant_admin", "admin_access", "SERVER-*", {"users": "field-*"} | limit), ("revoke_admin", "admin_access", system, {"users": "field-*"}),
            ("raise_limit", "admin_access", system, {"max_raise": 5}), ("redeem", "access_code", "CODE-*", {})])

    def admin(self, action, value, where=None):
        return self.ask(action, "admin_access", where or system, {"by": value} if action == "raise_limit" else {"user": value})

def wait(uid, until=FINAL):
    for _ in range(60):
        now = staff["REVIEWER"].get(f"{API}/operations/{uid}").json()
        if now["status"] in until: break
        time.sleep(0.5)
    return note(f"{now['status']} ({now['reason']})")

def review(uid, allow, why):
    staff["REVIEWER"].post(f"{API}/review/{uid}", json={"kind": "CONFIRMATION", "satisfied": allow, "justification": why}).raise_for_status()

STOP = ("QUARANTINED",) + FINAL
system = f"SERVER-{run}"
prepare("access", "INSERT INTO systems (system_id, admin_limit) VALUES ('SERVER-' || :n, 3)",
        "INSERT INTO system_admins (system_id, username, granted_by) VALUES ('SERVER-' || :n, 'root-admin', 'setup')",
        "INSERT INTO access_codes (code_id) VALUES ('CODE-' || :n)")
prepare("textile", "INSERT INTO stock (sku, quantity) VALUES ('SKU-' || :n, 100)")
prepare("pharmacy", "INSERT INTO medicines (code, name, units) VALUES ('MED-' || :n, 'Demo', 10)")

print(f"1. {system} may have 3 administrators and has 1. Two requests made offline arrive in the wrong order")
a, b = Laptop(), Laptop()
a.offline.record("grant_admin", "admin_access", system, {"user": "field-asha"})
a.offline.record("revoke_admin", "admin_access", system, {"user": "field-asha"})
first, second = a.offline.unsent()
early = a.send([second])[0]
print("   'remove asha' arrives first :", note(early["status"]))
given = a.offline.sync(a.send)[0]["operation_uid"]
print("   'add asha' arrives          :", wait(given))
print("   'remove asha' now           :", wait(early["operation_uid"]))

print("2. A held request does not block the valid work of others")
raise_ = a.admin("raise_limit", 5)
print("   laptop a asks for 5 places  :", wait(raise_, STOP))
print("   laptop b adds ravi          :", wait(b.admin("grant_admin", "field-ravi")))

print("3. A one-time code is used on two offline laptops")
for d in (a, b):
    print(f"   {d.name}               :", wait(d.ask("redeem", "access_code", f"CODE-{run}", {"user": "field-ravi"})))

print("4. Attacks")
fake = json.loads(first) | {"operation_id": str(uuid.uuid4()), "sequence": 9, "payload": {"user": "field-evil"}}
print("   forged request              :", note(a.send([json.dumps(fake)])[0]["reason"]))
print("   changed request             :", note(a.send([first.replace("field-asha", "field-evil")])[0]["reason"]))
print("   old request sent again      :", note(a.send([first])[0]["status"]), "is only the old answer, nothing happens twice")
print("   removes the main admin      :", wait(a.admin("revoke_admin", "root-admin")))

print("5. Laptop a is reported stolen while its request still waits")
r = staff["ADMIN"].post(f"{API}/admin/clients/{a.name}/contain", json={})
r.raise_for_status()
print("   its login now               :", note(str(a.http.get(f"{API}/checkpoints/current").status_code)))
for _ in range(60):
    if staff["REVIEWER"].get(f"{API}/operations/{raise_}").json()["reason"] == "KEY_REVOKED_REVIEW": break
    time.sleep(0.5)
print("   its waiting request         :", wait(raise_, STOP))
review(raise_, False, "sent by the thief")
print("   after the reviewer's answer :", wait(raise_))

print("6. The same middleware protects other applications")
shop = Device("textile-wms", [("sale", "sku_stock", "*", {}), ("receipt", "sku_stock", "*", {"max_receipt": 1000})])
held = shop.ask("receipt", "sku_stock", f"SKU-{run}", {"quantity": 500})
print("   warehouse: receipt of 500   :", wait(held, STOP))
print("   warehouse: sale of 5        :", wait(shop.ask("sale", "sku_stock", f"SKU-{run}", {"quantity": 5})))
review(held, True, "counted by hand")
print("   warehouse: after the review :", wait(held))
for _ in range(2):
    desk = Device("booking", [("register", "booking", "*", {})])
    print("   booking: the same room      :", wait(desk.ask("register", "booking", f"ROOM-{run}", {"holder": desk.name})))
tablet = Device("pharmacy", [("dispense", "medicine_stock", "*", {})])
print("   pharmacy, YAML file only    :", wait(tablet.ask("dispense", "medicine_stock", f"MED-{run}", {"quantity": 1})))

print("7. A laptop may add 3 administrators a day without a reviewer")
big = f"SERVER-BIG-{run}"
prepare("access", "INSERT INTO systems (system_id, admin_limit) VALUES ('SERVER-BIG-' || :n, 9)",
        "INSERT INTO system_admins (system_id, username, granted_by) VALUES ('SERVER-BIG-' || :n, 'root-admin', 'setup')")
fast, calm = Laptop(per_day=3), Laptop(per_day=3)
for n in range(3): print(f"   request {n + 1}                   :", wait(fast.admin("grant_admin", f"field-{n}", big)))
fourth = fast.admin("grant_admin", "field-3", big)
print("   request 4                   :", wait(fourth, STOP + ("WAITING_DEPENDENCY",)))
print("   another laptop              :", wait(calm.admin("grant_admin", "field-calm", big)))
review(fourth, True, "a new team starts today")
print("   request 4 after the review  :", wait(fourth))

EXPECTED = ("BUFFERED_GAP COMMITTED COMMITTED QUARANTINED COMMITTED COMMITTED REJECTED SIG_INVALID IDEMPOTENCY_CONFLICT "
            "COMMITTED REJECTED 401 QUARANTINED REJECTED QUARANTINED COMMITTED COMMITTED COMMITTED REJECTED COMMITTED "
            "COMMITTED COMMITTED COMMITTED WAITING_DEPENDENCY COMMITTED COMMITTED").split()
print("Everything happened as expected." if SEEN == EXPECTED else f"UNEXPECTED: {SEEN}")
if "--check" in sys.argv and SEEN != EXPECTED:
    sys.exit(1)
