"""Sales or expense, from the organization's own tax ID (FR-REPORT-026)."""

SALES, EXPENSE, UNKNOWN = "SALES", "EXPENSE", "UNKNOWN"
DIRECTIONS = (SALES, EXPENSE, UNKNOWN)


def resolve(own: str | None, seller: str | None, buyer: str | None) -> str:
    """All three are complete tax IDs or None."""
    if not own or (seller == own) == (buyer == own):
        return UNKNOWN
    return SALES if seller == own else EXPENSE
