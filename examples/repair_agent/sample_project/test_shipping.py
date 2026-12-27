import unittest

from shipping import describe, shipping_cost


class ShippingTest(unittest.TestCase):
    def test_small_order(self) -> None:
        self.assertEqual(shipping_cost(20, 1), 5)

    def test_order_worth_nothing(self) -> None:
        self.assertEqual(shipping_cost(0, 1), 5)

    def test_heavy_order(self) -> None:
        self.assertEqual(shipping_cost(20, 11), 8)

    def test_exactly_10_kg_is_not_heavy(self) -> None:
        self.assertEqual(shipping_cost(20, 10), 5)

    def test_free_from_50(self) -> None:
        self.assertEqual(shipping_cost(50, 1), 0)

    def test_description(self) -> None:
        self.assertEqual(describe(80, 1), "Free shipping")


if __name__ == "__main__":
    unittest.main()
