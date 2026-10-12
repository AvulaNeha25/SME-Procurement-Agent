import os
import sys
from pathlib import Path
from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row

# Force load backend/.env if present
env_path = Path(__file__).resolve().parents[2] / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)

def inspect_database():
    db_user = os.getenv("DB_USER", "postgres")
    db_password = os.getenv("DB_PASSWORD", "")
    db_host = os.getenv("DB_HOST", "localhost")
    db_port = os.getenv("DB_PORT", "5432")
    db_name = os.getenv("DB_NAME", "sme_procurement")

    # Safety: Verify password is set in .env without printing it
    if not db_password:
        print("ERROR: 'DB_PASSWORD' is not set in backend/.env. Please configure DB_PASSWORD in backend/.env first.", file=sys.stderr)
        sys.exit(2)

    print(f"Connecting (read-only) to PostgreSQL '{db_name}' on {db_host}:{db_port} as user '{db_user}'...")
    try:
        conn = psycopg.connect(
            dbname=db_name,
            user=db_user,
            password=db_password,
            host=db_host,
            port=db_port,
            row_factory=dict_row
        )
    except psycopg.OperationalError as e:
        print(f"AUTHENTICATION_OR_CONNECTION_ERROR: Failed to connect to PostgreSQL. Verify credentials in backend/.env. (Details: {e.__class__.__name__})", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: Unexpected connection failure: {e.__class__.__name__}", file=sys.stderr)
        sys.exit(1)

    print("SUCCESS: Connected to database. Reading schema metadata...")

    with conn.cursor() as cur:
        # 1. Query tables in public schema
        cur.execute("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name;
        """)
        tables = [row["table_name"] for row in cur.fetchall()]

        print(f"\n========================================================")
        print(f"   READ-ONLY DATABASE INSPECTION REPORT: '{db_name}'")
        print(f"========================================================")
        print(f"Total existing base tables in 'public' schema: {len(tables)}")

        if not tables:
            print("Status: The 'sme_procurement' public schema is currently CLEAN and EMPTY (0 tables).")
            print("No existing tables or data will be overwritten or conflicted.")
            print("========================================================\n")
            conn.close()
            return

        print("\n--- EXISTING TABLES AND COLUMNS ---")
        for table in tables:
            cur.execute("""
                SELECT column_name, data_type, is_nullable, column_default
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = %s
                ORDER BY ordinal_position;
            """, (table,))
            columns = cur.fetchall()
            print(f"\nTable: '{table}' ({len(columns)} columns)")
            for col in columns:
                print(f"  - {col['column_name']} ({col['data_type']}, nullable={col['is_nullable']})")

        # 2. Query existing constraints
        cur.execute("""
            SELECT tc.table_name, tc.constraint_name, tc.constraint_type
            FROM information_schema.table_constraints tc
            WHERE tc.table_schema = 'public'
            ORDER BY tc.table_name, tc.constraint_name;
        """)
        constraints = cur.fetchall()
        print(f"\n--- EXISTING CONSTRAINTS ({len(constraints)}) ---")
        for c in constraints:
            print(f"  - [{c['table_name']}] {c['constraint_name']} ({c['constraint_type']})")

    conn.close()
    print("========================================================\n")

if __name__ == "__main__":
    inspect_database()
