"""Settings come from the environment, never from source code."""
import os

DB_PATH = os.environ.get("DB_PATH", "app.db")
API_KEY = os.environ.get("PAYMENT_API_KEY")
