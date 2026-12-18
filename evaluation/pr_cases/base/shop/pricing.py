"""Price calculations."""
GST_RATE = 0.18


def with_tax(amount: float) -> float:
    return round(amount * (1 + GST_RATE), 2)
