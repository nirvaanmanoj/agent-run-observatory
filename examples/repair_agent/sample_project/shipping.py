"""Shipping prices. One of these rules has a bug, which the tests reveal."""

FREE_SHIPPING_FROM = 50
HEAVY_KG = 10


def shipping_cost(total: float, weight_kg: float) -> int:
    """Orders of 50 or more ship free. Otherwise 5, plus 3 for parcels over 10 kg."""
    if total < 0:
        raise ValueError("total cannot be negative")
    if total > FREE_SHIPPING_FROM:
        return 0
    cost = 5
    if weight_kg > HEAVY_KG:
        cost = cost + 3
    return cost


def describe(total: float, weight_kg: float) -> str:
    cost = shipping_cost(total, weight_kg)
    return "Free shipping" if cost == 0 else f"Shipping: {cost}"
