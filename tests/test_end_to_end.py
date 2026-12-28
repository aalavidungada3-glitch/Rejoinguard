from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.engine.locks import lock_engine
from rejoinguard.intake.admission import submit
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import enroll_client
from rejoinguard.policies.counter import StockPolicy
from rejoinguard.worker import run_once
from sdk.python.offline_client import OfflineClient
from tests.conftest import URL

def test_offline_sale_commits_exactly_once(tmp_path, rg_db, textile_db):
    registry.register("textile-wms", StockPolicy(), TextileAdapter(textile_db))
    d = OfflineClient(tmp_path / "d.db", "t1", "textile-wms", "scanner-1")
    token = enroll_client(rg_db, "t1", "textile-wms", "scanner-1", d.public_key(),
                          [("sale", "sku_stock", "*", {})])
    me = find_principal(rg_db, token)
    assert find_principal(rg_db, "wrong token") is None

    d.record("sale", "sku_stock", "SKU-A", {"quantity": 40})
    d.record("sale", "sku_stock", "SKU-A", {"quantity": 10})

    def reply_lost(bodies):
        for b in bodies: submit(rg_db, me, b)
        raise ConnectionError()
    try: d.sync(reply_lost)
    except ConnectionError: pass
    assert len(d.unsent()) == 2                      # the device does not know, so it keeps both

    d.sync(lambda bodies: [submit(rg_db, me, b) for b in bodies])
    assert d.unsent() == []
    run_once(rg_db, lock_engine(URL))
    with textile_db.connect() as c:
        assert c.execute(text("SELECT quantity FROM stock WHERE sku = 'SKU-A'")).scalar_one() == 50
        assert c.execute(text("SELECT count(*) FROM applied_operations")).scalar_one() == 2
