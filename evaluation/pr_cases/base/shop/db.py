"""Database access with parameterised queries."""
import sqlite3
from contextlib import closing

DB_PATH = "shop.db"


def find_product(name: str) -> list:
    with closing(sqlite3.connect(DB_PATH)) as conn:
        return conn.execute("SELECT id, name, price FROM products WHERE name = ?", (name,)).fetchall()
