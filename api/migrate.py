import os
import sys

import psycopg
from sqlalchemy.exc import SQLAlchemyError

from api.db import migrate


def main() -> int:
    from dotenv import load_dotenv

    load_dotenv(override=False, interpolate=False)
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        print("Configure DATABASE_URL before running the migration.", file=sys.stderr)
        return 1
    try:
        migrate(database_url)
    except (SQLAlchemyError, psycopg.Error, ValueError) as error:
        print(f"Database migration failed ({type(error).__name__}). Check DATABASE_URL and permissions.", file=sys.stderr)
        return 1
    print("Atoms Lite database schema is ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
