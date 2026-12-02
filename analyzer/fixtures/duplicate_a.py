def process_order(order):
    if order is None:
        raise ValueError('order required')
    total = sum(item.price for item in order.items)
    tax = total * 0.08
    return total + tax

def unique_a():
    return 'a'
