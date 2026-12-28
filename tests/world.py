"""A small complete system for tests: devices, server, worker and textile application."""
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.adapters.access import AccessAdapter
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.engine.locks import lock_engine
from rejoinguard.intake.admission import submit
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import add_staff, enroll_client
from rejoinguard.policies.access import AccessPolicy
from rejoinguard.policies.counter import StockPolicy
from rejoinguard.worker import run_once
from sdk.python.offline_client import OfflineClient
from tests.conftest import URL

GRANTS = [("sale", "sku_stock", "*", {}), ("receipt", "sku_stock", "*", {"max_receipt": 1000})]

class Device:
    app, grants = "textile-wms", GRANTS

    def __init__(self, world, name):
        self.world, self.name = world, name
        self.offline = OfflineClient(world.folder / f"{name}.db", "t1", self.app, name)
        self.token = enroll_client(world.rg, "t1", self.app, name, self.offline.public_key(), self.grants)
        self.user = find_principal(world.rg, self.token)

    def sale(self, q, after=(), sku="SKU-A", **k): return self._do("sale", q, after, sku, k)
    def receipt(self, q, after=(), sku="SKU-A", **k): return self._do("receipt", q, after, sku, k)

    def _do(self, action, q, after, sku, extra):
        """after: earlier operations that must commit first. Returns (device name, operation ID)."""
        op = self.offline.record(action, "sku_stock", sku, {"quantity": q}, after, **extra)
        return self.name, op.operation_id

    def send(self, bodies): return [submit(self.world.rg, self.user, b) for b in bodies]
    def sync(self): return self.offline.sync(self.send)

class World:
    def __init__(self, folder, rg, app):
        self.folder, self.rg, self.app = folder, rg, app
        self.connect_app()
        self.reviewer = find_principal(rg, add_staff(rg, "t1", "REVIEWER"))

    def connect_app(self): registry.register("textile-wms", StockPolicy(), TextileAdapter(self.app))
    def device(self, name): return Device(self, name)
    def work(self): return run_once(self.rg, lock_engine(URL))

    def look(self, op):
        """Returns (status, reason) of an operation."""
        r = self.row(op)
        return r["status"], r["reason_code"]

    def row(self, op):
        with self.rg.connect() as c:
            return c.execute(text("SELECT * FROM operations WHERE client_id = :c AND operation_id = :o"),
                             {"c": op[0], "o": op[1]}).mappings().one()

    def uid(self, op): return str(self.row(op)["operation_uid"])

    def stock(self, sku="SKU-A"):
        with self.app.connect() as c:
            return c.execute(text("SELECT quantity FROM stock WHERE sku = :s"), {"s": sku}).scalar_one()

    def sql(self, statement, db=None):
        with (db or self.rg).begin() as c:
            c.execute(text(statement))

class Laptop(Device):
    """An administrator's laptop. Its permissions cover field-* users only."""
    app = "access"
    grants = [("grant_admin", "admin_access", "*", {"users": "field-*"}), ("revoke_admin", "admin_access", "*", {"users": "field-*"}),
              ("raise_limit", "admin_access", "*", {"max_raise": 10}), ("redeem", "access_code", "CODE-*", {})]

    def do(self, action, value, system="PAYROLL"):
        payload = {"by": value} if action == "raise_limit" else {"user": value}
        return self.name, self.offline.record(action, "admin_access", system, payload).operation_id

    def redeem(self, code, user):
        return self.name, self.offline.record("redeem", "access_code", code, {"user": user}).operation_id

class Site(World):
    """The same small system, protecting the privileged-access application."""
    def connect_app(self): registry.register("access", AccessPolicy(), AccessAdapter(self.app))
    def laptop(self, name): return Laptop(self, name)
    def system(self, name="PAYROLL"):
        state = AccessAdapter(self.app).read_snapshot("admin_access", name).state
        return state["limit"], state["admins"]
