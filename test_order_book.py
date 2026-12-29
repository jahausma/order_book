import io
import unittest
from contextlib import redirect_stdout

from order_book import OrderBook


class OrderBookTestCase(unittest.TestCase):
    """Shared helpers. Trade messages are printed by processOrders, so they are
    captured into self.out instead of cluttering the test output."""

    def setUp(self):
        self.ob = OrderBook()
        self.out = ""

    def run_orders(self, *orders):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.ob.processOrders(list(orders))
        self.out += buf.getvalue()
        self.check_invariants()

    # ---- views into the book -------------------------------------------------
    def level(self, side, price):
        """Orders resting at a price level as a list of (id, qty) tuples."""
        dq = self.ob.book[side]["deques"].get(price)
        return [tuple(o) for o in dq] if dq is not None else []

    def best_bid(self):
        heap = self.ob.book["BUY"]["heap"]
        return -heap[0] if heap else None

    def best_ask(self):
        heap = self.ob.book["SELL"]["heap"]
        return heap[0] if heap else None

    def prices(self, side):
        return set(self.ob.book[side]["deques"])

    def trade_lines(self):
        return [l for l in self.out.splitlines() if "at price" in l]

    # ---- structural invariants, checked after every call -----------------
    def check_invariants(self):
        for side, sign in (("BUY", -1), ("SELL", 1)):
            heap_prices = [sign * p for p in self.ob.book[side]["heap"]]
            deques = self.ob.book[side]["deques"]
            self.assertEqual(len(heap_prices), len(set(heap_prices)),
                             f"{side} heap has duplicate prices")
            self.assertEqual(set(heap_prices), set(deques),
                             f"{side} heap and deques are out of sync")
            for price, dq in deques.items():
                self.assertTrue(dq, f"{side} level {price} is empty but not removed")
                for _oid, qty in dq:
                    self.assertGreater(qty, 0)
        bid, ask = self.best_bid(), self.best_ask()
        if bid is not None and ask is not None:
            self.assertLess(bid, ask, "book is crossed")


class TestRestingOrders(OrderBookTestCase):

    def test_new_book_is_empty(self):
        self.assertIsNone(self.best_bid())
        self.assertIsNone(self.best_ask())
        self.assertEqual(self.prices("BUY"), set())
        self.assertEqual(self.prices("SELL"), set())

    def test_empty_order_list(self):
        self.run_orders()
        self.assertIsNone(self.best_bid())

    def test_single_buy_rests(self):
        self.run_orders("BUY b1 100 5")
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])
        self.assertEqual(self.best_bid(), 100)

    def test_single_sell_rests(self):
        self.run_orders("SELL s1 100 5")
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])
        self.assertEqual(self.best_ask(), 100)

    def test_best_bid_is_highest_price(self):
        self.run_orders("BUY b1 99 1", "BUY b2 101 1", "BUY b3 100 1")
        self.assertEqual(self.best_bid(), 101)

    def test_best_ask_is_lowest_price(self):
        self.run_orders("SELL s1 101 1", "SELL s2 99 1", "SELL s3 100 1")
        self.assertEqual(self.best_ask(), 99)

    def test_same_price_keeps_arrival_order(self):
        self.run_orders("BUY b1 100 5", "BUY b2 100 3", "BUY b3 100 7")
        self.assertEqual(self.level("BUY", 100), [("b1", 5), ("b2", 3), ("b3", 7)])
        self.assertEqual(len(self.ob.book["BUY"]["heap"]), 1)  # one heap entry per price

    def test_non_crossing_orders_both_rest(self):
        self.run_orders("BUY b1 99 5", "SELL s1 101 5")
        self.assertEqual(self.best_bid(), 99)
        self.assertEqual(self.best_ask(), 101)
        self.assertEqual(self.trade_lines(), [])

    def test_multiple_calls_accumulate(self):
        self.run_orders("BUY b1 100 5")
        self.run_orders("BUY b2 100 3")
        self.assertEqual(self.level("BUY", 100), [("b1", 5), ("b2", 3)])


class TestIncomingBuyMatches(OrderBookTestCase):

    def test_exact_fill_clears_both(self):
        self.run_orders("SELL s1 100 5", "BUY b1 100 5")
        self.assertEqual(self.prices("SELL"), set())
        self.assertEqual(self.prices("BUY"), set())

    def test_buy_smaller_than_resting_sell(self):
        self.run_orders("SELL s1 100 5", "BUY b1 100 2")
        self.assertEqual(self.level("SELL", 100), [("s1", 3)])
        self.assertEqual(self.prices("BUY"), set())  # fully filled, nothing rests

    def test_buy_larger_than_resting_sell_rests_remainder(self):
        self.run_orders("SELL s1 100 2", "BUY b1 100 5")
        self.assertEqual(self.prices("SELL"), set())
        self.assertEqual(self.level("BUY", 100), [("b1", 3)])

    def test_trades_at_resting_price(self):
        self.run_orders("SELL s1 100 5", "BUY b1 105 5")
        [line] = self.trade_lines()
        self.assertEqual(line.split()[-1], "100")

    def test_fifo_within_price_level(self):
        self.run_orders("SELL s1 100 2", "SELL s2 100 3", "BUY b1 100 3")
        self.assertEqual(self.level("SELL", 100), [("s2", 2)])

    def test_sweeps_multiple_levels(self):
        self.run_orders("SELL s1 100 2", "SELL s2 101 3", "SELL s3 102 5",
                        "BUY b1 103 6")
        self.assertEqual(self.prices("SELL"), {102})
        self.assertEqual(self.level("SELL", 102), [("s3", 4)])
        self.assertEqual(self.prices("BUY"), set())
        self.assertEqual([l.split()[-1] for l in self.trade_lines()], ["100", "101", "102"])

    def test_stops_at_limit_price(self):
        self.run_orders("SELL s1 100 2", "SELL s2 105 5", "BUY b1 102 10")
        self.assertEqual(self.level("SELL", 105), [("s2", 5)])
        self.assertEqual(self.level("BUY", 102), [("b1", 8)])

    def test_buy_below_ask_does_not_match(self):
        self.run_orders("SELL s1 100 5", "BUY b1 99 5")
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])
        self.assertEqual(self.level("BUY", 99), [("b1", 5)])


class TestIncomingSellMatches(OrderBookTestCase):

    def test_exact_fill_clears_both(self):
        self.run_orders("BUY b1 100 5", "SELL s1 100 5")
        self.assertEqual(self.prices("BUY"), set())
        self.assertEqual(self.prices("SELL"), set())

    def test_sell_smaller_than_resting_buy(self):
        self.run_orders("BUY b1 100 5", "SELL s1 100 2")
        self.assertEqual(self.level("BUY", 100), [("b1", 3)])
        self.assertEqual(self.prices("SELL"), set())

    def test_sell_larger_than_resting_buy_rests_remainder(self):
        self.run_orders("BUY b1 100 2", "SELL s1 100 5")
        self.assertEqual(self.prices("BUY"), set())
        self.assertEqual(self.level("SELL", 100), [("s1", 3)])

    def test_trades_at_resting_price(self):
        self.run_orders("BUY b1 105 5", "SELL s1 100 5")
        [line] = self.trade_lines()
        self.assertEqual(line.split()[-1], "105")

    def test_fifo_within_price_level(self):
        self.run_orders("BUY b1 100 2", "BUY b2 100 3", "SELL s1 100 3")
        self.assertEqual(self.level("BUY", 100), [("b2", 2)])

    def test_sweeps_multiple_levels_highest_first(self):
        self.run_orders("BUY b1 102 2", "BUY b2 101 3", "BUY b3 100 5",
                        "SELL s1 99 6")
        self.assertEqual(self.prices("BUY"), {100})
        self.assertEqual(self.level("BUY", 100), [("b3", 4)])
        self.assertEqual([l.split()[-1] for l in self.trade_lines()], ["102", "101", "100"])

    def test_stops_at_limit_price(self):
        self.run_orders("BUY b1 105 2", "BUY b2 100 5", "SELL s1 103 10")
        self.assertEqual(self.level("BUY", 100), [("b2", 5)])
        self.assertEqual(self.level("SELL", 103), [("s1", 8)])

    def test_sell_above_bid_does_not_match(self):
        self.run_orders("BUY b1 100 5", "SELL s1 101 5")
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])
        self.assertEqual(self.level("SELL", 101), [("s1", 5)])


class TestOtherCommands(OrderBookTestCase):

    def test_print_command_prints_book(self):
        self.run_orders("BUY b1 100 5", "PRINT")
        self.assertIn("'b1'", self.out)

    def test_print_book_directly(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.ob.printBook()
        self.assertIn("BUY", buf.getvalue())
        self.assertIn("SELL", buf.getvalue())

    def test_unknown_command_reports_and_changes_nothing(self):
        self.run_orders("HOLD x1 100 5")
        self.assertIn("does not match anything", self.out)
        self.assertEqual(self.prices("BUY"), set())

    def test_commands_are_case_sensitive(self):
        self.run_orders("buy b1 100 5")
        self.assertIn("does not match anything", self.out)

    def test_cancel_does_not_crash(self):
        self.run_orders("BUY b1 100 5", "CANCEL b1")

    @unittest.skip("CANCEL is not implemented yet: remove this line once it is")
    def test_cancel_removes_order(self):
        self.run_orders("BUY b1 100 5", "BUY b2 100 3", "CANCEL b1")
        self.assertEqual(self.level("BUY", 100), [("b2", 3)])
        self.run_orders("CANCEL b2")
        self.assertIsNone(self.best_bid())

    def test_malformed_orders_raise(self):
        with self.assertRaises(IndexError):
            self.run_orders("BUY b1 100")       # missing qty
        with self.assertRaises(ValueError):
            self.run_orders("BUY b1 abc 5")     # non-numeric price


if __name__ == "__main__":
    unittest.main(verbosity=2)
