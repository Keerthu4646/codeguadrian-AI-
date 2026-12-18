"""Short display codes for the UI (not used for security)."""
import random


def display_code() -> int:
    return random.randint(1000, 9999)
