"""application checkpoint, final results and expiring logins"""
from pathlib import Path
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

def upgrade() -> None:
    sql = Path("rejoinguard/db/integrity.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)

def downgrade() -> None:
    raise NotImplementedError("reset the dev database instead")
