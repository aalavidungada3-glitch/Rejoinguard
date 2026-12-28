"""waiting operations and safe closing"""
from pathlib import Path
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

def upgrade() -> None:
    sql = Path("rejoinguard/db/days_6_to_10.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)

def downgrade() -> None:
    raise NotImplementedError("reset the dev database instead")
