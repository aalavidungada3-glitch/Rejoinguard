"""The database driver reads a percent sign as the start of a parameter, even when there are none.
One of them in these files makes the installation fail, so they must not contain any."""
from pathlib import Path
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

FILES = [*Path("rejoinguard/db").glob("*.sql"), *Path("apps").glob("*/schema.sql")]

@pytest.mark.parametrize("file", FILES, ids=str)
def test_no_percent_signs(file):
    assert "%" not in file.read_text(encoding="utf-8")

def test_messages_are_still_clear(world):
    a = world.device("a"); a.sale(10); a.sync(); world.work()
    with pytest.raises(DBAPIError, match="operation is already COMMITTED"): world.sql("UPDATE operations SET status = 'REJECTED'")
    with pytest.raises(DBAPIError, match="audit_logs can only be added to"): world.sql("DELETE FROM audit_logs")

def test_access_messages(access_db):
    with pytest.raises(DBAPIError, match="PAYROLL would have 5 administrators"):
        with access_db.begin() as c:
            for name in "abc": c.execute(text("INSERT INTO system_admins VALUES ('PAYROLL', :n, 'x')"), {"n": name})
