"""Apply schema changes before the application opens its async pool."""
import logging
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

log = logging.getLogger(__name__)
BASELINE = '0001_baseline'


def sync_url():
    url = make_url(os.environ['DATABASE_URL'])
    if url.drivername in {'postgres', 'postgresql', 'postgresql+asyncpg'}:
        return url.set(drivername='postgresql+psycopg2')
    return url


def migrate():
    config = Config(str(Path(__file__).resolve().parents[2] / 'alembic.ini'))
    engine = create_engine(sync_url(), poolclass=NullPool)
    try:
        with engine.begin() as conn:
            conn.execute(text('SELECT pg_advisory_xact_lock(11530001)'))
            config.attributes['connection'] = conn
            tables = set(inspect(conn).get_table_names())
            if 'alembic_version' not in tables and {'meta', 'animals'} <= tables:
                command.stamp(config, BASELINE)
                action = 'stamp'
            else:
                command.upgrade(config, 'head')
                action = 'upgrade'
            revision = MigrationContext.configure(conn).get_current_revision()
            log.info('Database migration %s: revision=%s', action, revision)
    finally:
        engine.dispose()
