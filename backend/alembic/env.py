from alembic import context
from sqlalchemy import create_engine, pool

from app.infra.migrate import sync_url


def run(connection):
    context.configure(connection=connection, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(url=sync_url(), target_metadata=None, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    supplied = context.config.attributes.get('connection')
    if supplied is not None:
        run(supplied)
    else:
        engine = create_engine(sync_url(), poolclass=pool.NullPool)
        with engine.connect() as connection:
            run(connection)
