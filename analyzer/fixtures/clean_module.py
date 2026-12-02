from dataclasses import dataclass


@dataclass(frozen=True)
class LineItem:
    sku: str
    unit_price: float
    quantity: int


def line_subtotal(item: LineItem) -> float:
    if item.quantity <= 0 or item.unit_price <= 0:
        return 0.0
    return round(item.unit_price * item.quantity, 2)


def calculate_order_total(items: list[LineItem], discount_rate: float = 0.0) -> float:
    if not items:
        return 0.0
    subtotal = sum(line_subtotal(item) for item in items)
    clamped_discount = min(max(discount_rate, 0.0), 0.5)
    return round(subtotal * (1.0 - clamped_discount), 2)
