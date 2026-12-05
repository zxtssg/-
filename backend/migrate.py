"""Idempotent additive schema initialization. Existing tables are never altered."""
from sqlalchemy import text
from main import Base, engine

def migrate():
    with engine.connect() as conn:
        locked=False
        try:
            if engine.dialect.name=='mysql':
                locked=conn.execute(text("SELECT GET_LOCK('other_clue_schema_v1', 60)")).scalar()==1
                if not locked: raise RuntimeError('Could not acquire schema migration lock')
            Base.metadata.create_all(conn,checkfirst=True)
            conn.execute(text('CREATE TABLE IF NOT EXISTS schema_versions (version INTEGER PRIMARY KEY, applied_at VARCHAR(40) NOT NULL)'))
            existing=conn.execute(text('SELECT version FROM schema_versions WHERE version=1')).first()
            if not existing:
                from main import now
                conn.execute(text('INSERT INTO schema_versions (version,applied_at) VALUES (1,:t)'),{'t':now()})
            conn.commit()
        finally:
            if locked: conn.execute(text("SELECT RELEASE_LOCK('other_clue_schema_v1')"))

if __name__=='__main__': migrate();print('Schema version 1 ready')
