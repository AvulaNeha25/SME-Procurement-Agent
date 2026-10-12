import sys
from sqlalchemy import inspect
from app.core.database import engine
from app.core.config import settings
from app.models import Base

def init_database():
    print(f"Preparing non-destructive table initialization for database '{settings.DB_NAME}'...")
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names(schema="public"))
    planned_tables = set(Base.metadata.tables.keys())

    unexpected_tables = existing_tables - planned_tables
    if unexpected_tables:
        print(
            f"SAFETY HALT: Unexpected tables found in database: {sorted(unexpected_tables)}. "
            "Aborting initialization to protect existing objects.",
            file=sys.stderr
        )
        sys.exit(1)

    missing_tables = planned_tables - existing_tables
    if not missing_tables:
        print("All 12 planned tables already exist. No DDL actions needed.")
    else:
        print(f"Creating {len(missing_tables)} missing tables: {sorted(missing_tables)}")
        Base.metadata.create_all(bind=engine)
        print("Table creation complete.")

    # Verify post-creation state
    inspector_after = inspect(engine)
    final_tables = set(inspector_after.get_table_names(schema="public"))
    print(f"Verified tables now in public schema ({len(final_tables)}): {sorted(final_tables)}")

if __name__ == "__main__":
    init_database()
