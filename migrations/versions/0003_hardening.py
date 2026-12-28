"""limits and adapter certificates"""
from pathlib import Path
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

def upgrade() -> None:
    sql = Path("rejoinguard/db/hardening.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)

def downgrade() -> None:
    raise NotImplementedError("reset the dev database instead")
