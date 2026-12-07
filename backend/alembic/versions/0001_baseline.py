"""Baseline of the 22 legacy SQL migrations, in their original order."""
from pathlib import Path

from alembic import context, op
from sqlalchemy import DDL

revision = '0001_baseline'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    scripts = sorted(Path(__file__).with_name('baseline_sql').glob('*.sql'))
    if len(scripts) != 22:
        raise RuntimeError('Incomplete baseline SQL payload')
    for script in scripts:
        # DDL interpolation reserves %, which SQL bodies can also contain.
        sql = script.read_text(encoding='utf-8')
        if context.is_offline_mode():
            context.get_context().impl.static_output(sql)
        else:
            op.execute(DDL(sql.replace('%', '%%')))


def downgrade():
    raise NotImplementedError('The legacy baseline is irreversible')
