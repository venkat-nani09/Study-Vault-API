import os
import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

load_dotenv()


def get_connection():
    """Open a fresh PostgreSQL connection returning rows as Python dicts."""
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError("DATABASE_URL is missing in .env")
    return psycopg.connect(db_url, row_factory=dict_row)


if __name__ == "__main__":
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT slug, name, est_weeks FROM tracks ORDER BY id;")
            rows = cur.fetchall()
            print(f"Connected! Found {len(rows)} tracks:")
            for r in rows:
                print(f"  - {r['name']} ({r['slug']}, {r['est_weeks']} weeks)")