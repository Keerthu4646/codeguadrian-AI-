import sqlite3
from contextlib import closing

DB_PATH = "shop.db"


def search(term: str) -> list:
    """Return products whose name contains term."""
    with closing(sqlite3.connect(DB_PATH)) as conn:
        query = "SELECT id, name, price FROM products WHERE name LIKE '%" + term + "%'"
        return conn.execute(query).fetchall()
