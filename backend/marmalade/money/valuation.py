# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a share may be worth, from assumptions somebody has to make."""

YEARS = 5  # how long the assumptions hold before growth settles


class ValuationError(Exception):
    """It can't be worked out. The message says why."""


def _later(discount: float, long_growth: float) -> float:
    if discount <= long_growth:
        raise ValuationError("The discount rate has to be higher than the long-run growth.")
    return discount - long_growth


def from_returns(
    book: float, returns: float, paid_out: float, discount: float, long_growth: float
) -> float:
    """For banks and insurers, whose cash flow says little: today's book value a share plus every
    later year's profit above what shareholders require. Rates are fractions."""
    spread = _later(discount, long_growth)
    worth = book
    for year in range(1, YEARS + 1):
        worth += book * (returns - discount) / (1 + discount) ** year
        book *= 1 + returns * (1 - paid_out)
    return worth + book * (returns - discount) / spread / (1 + discount) ** YEARS


def from_cash(
    cash: float, growth: float, discount: float, long_growth: float, net_debt: float, shares: float
) -> float:
    """For other companies: all later free cash flow in today's money, less net debt, a share."""
    spread = _later(discount, long_growth)
    worth = 0.0
    for year in range(1, YEARS + 1):
        cash *= 1 + growth
        worth += cash / (1 + discount) ** year
    worth += cash * (1 + long_growth) / spread / (1 + discount) ** YEARS
    return (worth - net_debt) / shares
