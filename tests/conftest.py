import os
import pytest
from scripts import local
from sdk.python import offline_client

os.environ.setdefault("REJOINGUARD_KEY_PASSWORD", "only-for-tests")
offline_client.SCRYPT_COST = 2**10        # tests create many devices

URL = os.environ.get("TEST_DB") or local.local_url("postgres", "POSTGRES_PASSWORD", "postgres")

def fresh_schema(name, *sql_files): return local.fresh_schema(URL, name, *sql_files)

@pytest.fixture
def rg_db():
    return fresh_schema("test_rg", *local.RG_TABLES)

@pytest.fixture
def textile_db():
    return fresh_schema("test_textile", "apps/textile/schema.sql")

@pytest.fixture
def booking_db():
    return fresh_schema("test_booking", "apps/booking/schema.sql")

@pytest.fixture
def pharmacy_db():
    return fresh_schema("test_pharmacy", "apps/pharmacy/schema.sql")

@pytest.fixture
def access_db():
    return fresh_schema("test_access", "apps/access/schema.sql")

@pytest.fixture
def world(tmp_path, rg_db, textile_db):
    from tests.world import World
    return World(tmp_path, rg_db, textile_db)

@pytest.fixture
def site(tmp_path, rg_db, access_db):
    from tests.world import Site
    return Site(tmp_path, rg_db, access_db)
