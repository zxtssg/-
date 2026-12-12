"""Idempotent additive schema initialization. Existing tables are never altered."""
from sqlalchemy import inspect, text
from main import Base, engine

def migrate():
    with engine.connect() as conn:
        locked=False
        try:
            if engine.dialect.name=='mysql':
                locked=conn.execute(text("SELECT GET_LOCK('other_clue_schema_v1', 60)")).scalar()==1
                if not locked: raise RuntimeError('Could not acquire schema migration lock')
            if inspect(conn).has_table('analysis_tasks'):
                columns={c['name'] for c in inspect(conn).get_columns('analysis_tasks')}
                if 'task_type' not in columns:
                    conn.execute(text("ALTER TABLE analysis_tasks ADD COLUMN task_type VARCHAR(20) NOT NULL DEFAULT 'stft'"))
                indexes={i['name'] for i in inspect(conn).get_indexes('analysis_tasks')}
                if 'ix_analysis_tasks_task_type' not in indexes and engine.dialect.name=='sqlite':
                    conn.execute(text('CREATE INDEX ix_analysis_tasks_task_type ON analysis_tasks (task_type)'))
                elif 'ix_analysis_tasks_task_type' not in indexes:
                    conn.execute(text('CREATE INDEX ix_analysis_tasks_task_type ON analysis_tasks (task_type)'))
            if inspect(conn).has_table('members'):
                member_columns={c['name'] for c in inspect(conn).get_columns('members')}
                if 'last_active_at' not in member_columns:
                    conn.execute(text('ALTER TABLE members ADD COLUMN last_active_at VARCHAR(40) NULL'))
            Base.metadata.create_all(conn,checkfirst=True)
            conn.execute(text('CREATE TABLE IF NOT EXISTS schema_versions (version INTEGER PRIMARY KEY, applied_at VARCHAR(40) NOT NULL)'))
            existing=conn.execute(text('SELECT version FROM schema_versions WHERE version=1')).first()
            if not existing:
                from main import now
                conn.execute(text('INSERT INTO schema_versions (version,applied_at) VALUES (1,:t)'),{'t':now()})
            if not conn.execute(text('SELECT version FROM schema_versions WHERE version=2')).first():
                from main import now
                conn.execute(text('INSERT INTO schema_versions (version,applied_at) VALUES (2,:t)'),{'t':now()})
            if not conn.execute(text('SELECT version FROM schema_versions WHERE version=3')).first():
                from main import now
                conn.execute(text('INSERT INTO schema_versions (version,applied_at) VALUES (3,:t)'),{'t':now()})
            conn.commit()
        finally:
            if locked: conn.execute(text("SELECT RELEASE_LOCK('other_clue_schema_v1')"))

if __name__=='__main__': migrate();print('Schema version 3 ready')
