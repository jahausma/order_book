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
    # Cancelled orders stay in their deque with qty 0 until a matching order
    # reaches them (lazy deletion). These helpers show the *live* book, i.e.
    # what a trader would see, so they skip qty-0 entries.

    def level(self, side, price):
        """Live orders resting at a price level as a list of (id, qty) tuples."""
        dq = self.ob.book[side]["deques"].get(price, ())
        return [(o.order_id, o.qty) for o in dq if o.qty > 0]

    def prices(self, side):
        """Prices that have at least one live order."""
        return {p for p in self.ob.book[side]["deques"] if self.level(side, p)}

    def best_bid(self):
        live = self.prices("BUY")
        return max(live) if live else None

    def best_ask(self):
        live = self.prices("SELL")
        return min(live) if live else None

    def lookup(self):
        """The lookup as plain data: order id -> [side, price]."""
        return {oid: [o.side, o.price] for oid, o in self.ob.book["LOOKUP"].items()}

    def assertUnprocessable(self, *orders):
        """Each order is reported as unprocessable and changes nothing."""
        before = (self.prices("BUY"), self.prices("SELL"), self.lookup())
        start = len(self.out)
        self.run_orders(*orders)
        new_out = self.out[start:]
        self.assertEqual(new_out.count("Unable to process order"), len(orders), new_out)
        self.assertNotIn("ORDER ", new_out)
        self.assertNotIn("TRADE ", new_out)
        self.assertEqual((self.prices("BUY"), self.prices("SELL"), self.lookup()), before)

    def trade_lines(self):
        """Lines of the form "TRADE resting_id incoming_id price qty"."""
        return [l for l in self.out.splitlines() if l.startswith("TRADE ")]

    def printed_book(self):
        """The lines of the last PRINT, from "ASKS" to the end of the output."""
        lines = self.out.splitlines()
        start = len(lines) - 1 - lines[::-1].index("ASKS")
        return lines[start:]

    def trades(self):
        """Every trade as (resting_id, incoming_id, price, qty)."""
        out = []
        for l in self.trade_lines():
            _, resting, incoming, price, qty = l.split()
            out.append((resting, incoming, int(price), int(qty)))
        return out

    def trade_prices(self):
        return [l.split()[3] for l in self.trade_lines()]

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
                for o in dq:
                    self.assertEqual((o.side, o.price), (side, price),
                                     f"order {o.order_id} is in the wrong level")
                    self.assertGreaterEqual(o.qty, 0)  # 0 = cancelled, awaiting cleanup
                    if o.qty > 0:
                        self.assertIs(self.ob.book["LOOKUP"].get(o.order_id), o,
                                      f"live order {o.order_id} missing from lookup")
        # every lookup entry must be the same object that sits in the book, still live
        for oid, o in self.ob.book["LOOKUP"].items():
            self.assertEqual(o.order_id, oid)
            self.assertGreater(o.qty, 0, f"lookup entry {oid} has qty 0")
            dq = self.ob.book[o.side]["deques"].get(o.price, ())
            self.assertTrue(any(x is o for x in dq),
                            f"lookup entry {oid} points at {o.side} {o.price}, but it isn't there")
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
        self.run_orders("BUY GFD b1 100 5")
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])
        self.assertEqual(self.best_bid(), 100)

    def test_single_sell_rests(self):
        self.run_orders("SELL GFD s1 100 5")
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])
        self.assertEqual(self.best_ask(), 100)

    def test_best_bid_is_highest_price(self):
        self.run_orders("BUY GFD b1 99 1", "BUY GFD b2 101 1", "BUY GFD b3 100 1")
        self.assertEqual(self.best_bid(), 101)

    def test_best_ask_is_lowest_price(self):
        self.run_orders("SELL GFD s1 101 1", "SELL GFD s2 99 1", "SELL GFD s3 100 1")
        self.assertEqual(self.best_ask(), 99)

    def test_same_price_keeps_arrival_order(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b2 100 3", "BUY GFD b3 100 7")
        self.assertEqual(self.level("BUY", 100), [("b1", 5), ("b2", 3), ("b3", 7)])
        self.assertEqual(len(self.ob.book["BUY"]["heap"]), 1)  # one heap entry per price

    def test_non_crossing_orders_both_rest(self):
        self.run_orders("BUY GFD b1 99 5", "SELL GFD s1 101 5")
        self.assertEqual(self.best_bid(), 99)
        self.assertEqual(self.best_ask(), 101)
        self.assertEqual(self.trade_lines(), [])

    def test_multiple_calls_accumulate(self):
        self.run_orders("BUY GFD b1 100 5")
        self.run_orders("BUY GFD b2 100 3")
        self.assertEqual(self.level("BUY", 100), [("b1", 5), ("b2", 3)])


class TestIncomingBuyMatches(OrderBookTestCase):

    def test_exact_fill_clears_both(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 5")
        self.assertEqual(self.prices("SELL"), set())
        self.assertEqual(self.prices("BUY"), set())

    def test_buy_smaller_than_resting_sell(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 2")
        self.assertEqual(self.level("SELL", 100), [("s1", 3)])
        self.assertEqual(self.prices("BUY"), set())  # fully filled, nothing rests

    def test_buy_larger_than_resting_sell_rests_remainder(self):
        self.run_orders("SELL GFD s1 100 2", "BUY GFD b1 100 5")
        self.assertEqual(self.prices("SELL"), set())
        self.assertEqual(self.level("BUY", 100), [("b1", 3)])

    def test_trades_at_resting_price(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 105 5")
        [line] = self.trade_lines()
        self.assertEqual(line.split()[3], "100")

    def test_fifo_within_price_level(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 100 3", "BUY GFD b1 100 3")
        self.assertEqual(self.level("SELL", 100), [("s2", 2)])

    def test_sweeps_multiple_levels(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 101 3", "SELL GFD s3 102 5",
                        "BUY GFD b1 103 6")
        self.assertEqual(self.prices("SELL"), {102})
        self.assertEqual(self.level("SELL", 102), [("s3", 4)])
        self.assertEqual(self.prices("BUY"), set())
        self.assertEqual(self.trade_prices(), ["100", "101", "102"])

    def test_stops_at_limit_price(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 105 5", "BUY GFD b1 102 10")
        self.assertEqual(self.level("SELL", 105), [("s2", 5)])
        self.assertEqual(self.level("BUY", 102), [("b1", 8)])

    def test_buy_below_ask_does_not_match(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 99 5")
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])
        self.assertEqual(self.level("BUY", 99), [("b1", 5)])


class TestIncomingSellMatches(OrderBookTestCase):

    def test_exact_fill_clears_both(self):
        self.run_orders("BUY GFD b1 100 5", "SELL GFD s1 100 5")
        self.assertEqual(self.prices("BUY"), set())
        self.assertEqual(self.prices("SELL"), set())

    def test_sell_smaller_than_resting_buy(self):
        self.run_orders("BUY GFD b1 100 5", "SELL GFD s1 100 2")
        self.assertEqual(self.level("BUY", 100), [("b1", 3)])
        self.assertEqual(self.prices("SELL"), set())

    def test_sell_larger_than_resting_buy_rests_remainder(self):
        self.run_orders("BUY GFD b1 100 2", "SELL GFD s1 100 5")
        self.assertEqual(self.prices("BUY"), set())
        self.assertEqual(self.level("SELL", 100), [("s1", 3)])

    def test_trades_at_resting_price(self):
        self.run_orders("BUY GFD b1 105 5", "SELL GFD s1 100 5")
        [line] = self.trade_lines()
        self.assertEqual(line.split()[3], "105")

    def test_fifo_within_price_level(self):
        self.run_orders("BUY GFD b1 100 2", "BUY GFD b2 100 3", "SELL GFD s1 100 3")
        self.assertEqual(self.level("BUY", 100), [("b2", 2)])

    def test_sweeps_multiple_levels_highest_first(self):
        self.run_orders("BUY GFD b1 102 2", "BUY GFD b2 101 3", "BUY GFD b3 100 5",
                        "SELL GFD s1 99 6")
        self.assertEqual(self.prices("BUY"), {100})
        self.assertEqual(self.level("BUY", 100), [("b3", 4)])
        self.assertEqual(self.trade_prices(), ["102", "101", "100"])

    def test_stops_at_limit_price(self):
        self.run_orders("BUY GFD b1 105 2", "BUY GFD b2 100 5", "SELL GFD s1 103 10")
        self.assertEqual(self.level("BUY", 100), [("b2", 5)])
        self.assertEqual(self.level("SELL", 103), [("s1", 8)])

    def test_sell_above_bid_does_not_match(self):
        self.run_orders("BUY GFD b1 100 5", "SELL GFD s1 101 5")
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])
        self.assertEqual(self.level("SELL", 101), [("s1", 5)])


class TestOtherCommands(OrderBookTestCase):

    def test_print_empty_book(self):
        self.run_orders("PRINT")
        self.assertEqual(self.out.splitlines(), ["ASKS", "BIDS"])

    def test_print_ladder_high_to_low_with_level_totals(self):
        self.run_orders("SELL GFD s1 101 5", "SELL GFD s2 103 2", "SELL GFD s3 101 1",
                        "BUY GFD b1 99 4", "BUY GFD b2 100 3", "BUY GFD b3 99 6", "PRINT")
        self.assertEqual(self.printed_book(), [
            "ASKS",
            "  103 x 2",
            "  101 x 6",
            "BIDS",
            "  100 x 3",
            "  99 x 10",
        ])

    def test_print_hides_cancelled_orders(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b2 100 3", "BUY GFD b3 99 2",
                        "CANCEL b1", "CANCEL b3", "PRINT")
        self.assertEqual(self.printed_book(), ["ASKS", "BIDS", "  100 x 3"])

    def test_unknown_command_reports_and_changes_nothing(self):
        self.run_orders("HOLD x1 100 5")
        self.assertIn("does not match anything", self.out)
        self.assertEqual(self.prices("BUY"), set())

    def test_commands_are_case_sensitive(self):
        self.run_orders("buy b1 100 5")
        self.assertIn("does not match anything", self.out)

    def test_malformed_orders_are_unprocessable(self):
        self.assertUnprocessable("BUY GFD b1 100",      # missing qty
                                 "BUY GFD b1 abc 5")    # non-numeric price


class TestCancel(OrderBookTestCase):

    # ---- removing orders from the live book ----------------------------------
    def test_cancel_only_buy(self):
        self.run_orders("BUY GFD b1 100 5", "CANCEL b1")
        self.assertEqual(self.level("BUY", 100), [])
        self.assertIsNone(self.best_bid())

    def test_cancel_only_sell(self):
        self.run_orders("SELL GFD s1 100 5", "CANCEL s1")
        self.assertEqual(self.level("SELL", 100), [])
        self.assertIsNone(self.best_ask())

    def test_cancel_front_of_queue_keeps_rest_in_order(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b2 100 3", "BUY GFD b3 100 7", "CANCEL b1")
        self.assertEqual(self.level("BUY", 100), [("b2", 3), ("b3", 7)])

    def test_cancel_middle_of_queue(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b2 100 3", "BUY GFD b3 100 7", "CANCEL b2")
        self.assertEqual(self.level("BUY", 100), [("b1", 5), ("b3", 7)])

    def test_cancel_back_of_queue(self):
        self.run_orders("SELL GFD s1 100 5", "SELL GFD s2 100 3", "CANCEL s2")
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])

    def test_cancel_best_level_exposes_next_level(self):
        self.run_orders("BUY GFD b1 101 5", "BUY GFD b2 100 5", "CANCEL b1")
        self.assertEqual(self.best_bid(), 100)

    def test_cancel_leaves_other_levels_and_side_alone(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b2 99 5", "SELL GFD s1 105 5", "CANCEL b1")
        self.assertEqual(self.level("BUY", 99), [("b2", 5)])
        self.assertEqual(self.level("SELL", 105), [("s1", 5)])

    def test_cancel_all_orders(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b2 99 5", "SELL GFD s1 105 5",
                        "CANCEL b1", "CANCEL b2", "CANCEL s1")
        self.assertIsNone(self.best_bid())
        self.assertIsNone(self.best_ask())

    # ---- cancelled orders must never trade -----------------------------------
    def test_cancelled_sell_is_not_matched(self):
        self.run_orders("SELL GFD s1 100 5", "CANCEL s1", "BUY GFD b1 100 5")
        self.assertEqual(self.trade_lines(), [])
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])  # buy rests instead
        self.assertEqual(self.prices("SELL"), set())

    def test_cancelled_buy_is_not_matched(self):
        self.run_orders("BUY GFD b1 100 5", "CANCEL b1", "SELL GFD s1 100 5")
        self.assertEqual(self.trade_lines(), [])
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])
        self.assertEqual(self.prices("BUY"), set())

    def test_matching_skips_cancelled_and_fills_next_in_queue(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 100 3", "CANCEL s1", "BUY GFD b1 100 3")
        [line] = self.trade_lines()
        self.assertIn("s2", line)
        self.assertNotIn("s1", line)
        self.assertEqual(self.prices("SELL"), set())
        self.assertEqual(self.prices("BUY"), set())

    def test_matching_skips_fully_cancelled_level(self):
        self.run_orders("SELL GFD s1 100 5", "SELL GFD s2 101 5", "CANCEL s1", "BUY GFD b1 101 3")
        [line] = self.trade_lines()
        self.assertEqual(line.split()[3], "101")
        self.assertEqual(self.level("SELL", 101), [("s2", 2)])

    def test_sell_sweep_skips_cancelled_buys(self):
        self.run_orders("BUY GFD b1 102 2", "BUY GFD b2 101 3", "BUY GFD b3 100 5",
                        "CANCEL b2", "SELL GFD s1 100 4")
        self.assertEqual(self.trade_prices(), ["102", "100"])
        self.assertEqual(self.level("BUY", 100), [("b3", 3)])

    def test_cancelled_order_cleaned_up_once_reached(self):
        self.run_orders("SELL GFD s1 100 5", "CANCEL s1", "BUY GFD b1 100 1")
        self.assertNotIn(100, self.ob.book["SELL"]["deques"])  # tombstone removed
        self.assertEqual(self.ob.book["SELL"]["heap"], [])
        self.assertNotIn("s1", self.lookup())

    # ---- partial fills ------------------------------------------------------------
    def test_cancel_partially_filled_resting_order(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 2", "CANCEL s1", "BUY GFD b2 100 1")
        self.assertEqual(self.prices("SELL"), set())
        self.assertEqual(self.level("BUY", 100), [("b2", 1)])

    def test_cancel_remainder_of_incoming_order(self):
        self.run_orders("SELL GFD s1 100 2", "BUY GFD b1 100 5")  # b1 rests with 3
        self.run_orders("CANCEL b1")
        self.assertIsNone(self.best_bid())

    # ---- cancels that should do nothing --------------------------------------
    def test_cancel_unknown_id_is_noop(self):
        self.run_orders("BUY GFD b1 100 5", "CANCEL zzz")
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])

    def test_cancel_on_empty_book_is_noop(self):
        self.run_orders("CANCEL b1")
        self.assertIsNone(self.best_bid())

    def test_cancel_fully_filled_order_is_noop(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 5", "CANCEL s1", "CANCEL b1")
        self.assertNotIn("s1", self.lookup())
        self.assertIsNone(self.best_bid())
        self.assertIsNone(self.best_ask())

    def test_cancel_twice(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b2 100 3", "CANCEL b1", "CANCEL b1")
        self.assertEqual(self.level("BUY", 100), [("b2", 3)])

    def test_cancel_without_id_is_unprocessable(self):
        self.run_orders("BUY GFD b1 100 5", "CANCEL")
        self.assertIn("Unable to process order: ['CANCEL']", self.out)
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])

    def test_cancel_with_extra_fields_is_unprocessable(self):
        # must not cancel b1 just because the first id matches
        self.run_orders("BUY GFD b1 100 5", "CANCEL b1 b2")
        self.assertIn("Unable to process order: ['CANCEL', 'b1', 'b2']", self.out)
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])

    def test_batch_continues_after_bad_cancel(self):
        self.run_orders("BUY GFD b1 100 5", "CANCEL", "CANCEL b1")
        self.assertIsNone(self.best_bid())

    # ---- the lookup table ----------------------------------------------------
    def test_lookup_records_resting_orders(self):
        self.run_orders("BUY GFD b1 100 5", "SELL GFD s1 105 2")
        self.assertEqual(self.lookup(), {"b1": ["BUY", 100], "s1": ["SELL", 105]})

    def test_fully_filled_incoming_order_never_enters_lookup(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 2")
        self.assertNotIn("b1", self.lookup())

    def test_filled_resting_order_leaves_lookup(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 5")
        self.assertEqual(self.lookup(), {})

    # ---- id reuse ------------------------------------------------------------
    def test_reused_id_after_cancel_can_be_cancelled(self):
        # CANCEL must drop the id from the lookup immediately; otherwise a new
        # order reusing the id would point at the old cancelled one.
        self.run_orders("BUY GFD b1 100 5", "CANCEL b1", "BUY GFD b1 101 5", "CANCEL b1")
        self.assertIsNone(self.best_bid())


class TestDuplicateOrders(OrderBookTestCase):
    """An order is rejected if its id belongs to an order still resting in the
    book. Once that order is filled or cancelled, the id may be used again."""

    def assertRejected(self, ord_id):
        self.assertIn(f"REJECT {ord_id} duplicate order id", self.out)

    def assertNotRejected(self):
        self.assertNotIn("REJECT", self.out)

    # ---- rejected ------------------------------------------------------------
    def test_duplicate_buy_rejected(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b1 101 3")
        self.assertRejected("b1")
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])
        self.assertEqual(self.prices("BUY"), {100})  # nothing added at 101

    def test_duplicate_sell_rejected(self):
        self.run_orders("SELL GFD s1 100 5", "SELL GFD s1 100 3")
        self.assertRejected("s1")
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])

    def test_duplicate_on_opposite_side_rejected(self):
        self.run_orders("BUY GFD x1 100 5", "SELL GFD x1 105 2")
        self.assertRejected("x1")
        self.assertIsNone(self.best_ask())

    def test_rejected_duplicate_does_not_trade(self):
        # SELL b1 would cross the resting BUY b1, but it must be rejected first
        self.run_orders("BUY GFD b1 100 5", "SELL GFD b1 100 5")
        self.assertRejected("b1")
        self.assertEqual(self.trade_lines(), [])
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])

    def test_partially_filled_resting_order_still_blocks_id(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 2", "SELL GFD s1 101 3")
        self.assertRejected("s1")
        self.assertEqual(self.level("SELL", 100), [("s1", 3)])
        self.assertEqual(self.prices("SELL"), {100})

    def test_remainder_of_incoming_order_blocks_id(self):
        self.run_orders("SELL GFD s1 100 2", "BUY GFD b1 100 5", "BUY GFD b1 99 1")  # b1 rests with 3
        self.assertRejected("b1")
        self.assertEqual(self.prices("BUY"), {100})

    def test_batch_continues_after_rejection(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b1 100 5", "BUY GFD b2 100 1")
        self.assertRejected("b1")
        self.assertEqual(self.level("BUY", 100), [("b1", 5), ("b2", 1)])

    def test_duplicate_across_calls_rejected(self):
        self.run_orders("BUY GFD b1 100 5")
        self.run_orders("BUY GFD b1 100 5")
        self.assertRejected("b1")
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])

    def test_rejected_order_does_not_change_lookup(self):
        self.run_orders("BUY GFD b1 100 5", "SELL GFD b1 200 1")
        self.assertEqual(self.lookup()["b1"], ["BUY", 100])

    # ---- allowed: the id is no longer resting --------------------------------
    def test_distinct_ids_not_rejected(self):
        self.run_orders("BUY GFD b1 100 5", "BUY GFD b2 100 5", "SELL GFD s1 105 5")
        self.assertNotRejected()

    def test_id_reusable_after_resting_order_filled(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 5", "SELL GFD s1 101 2")
        self.assertNotRejected()
        self.assertEqual(self.level("SELL", 101), [("s1", 2)])

    def test_id_reusable_after_incoming_order_fully_filled(self):
        # b1 traded immediately and never rested, so its id was never blocked
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 2", "BUY GFD b1 99 1")
        self.assertNotRejected()
        self.assertEqual(self.level("BUY", 99), [("b1", 1)])

    def test_id_reusable_after_cancel(self):
        self.run_orders("BUY GFD b1 100 5", "CANCEL b1", "BUY GFD b1 101 3")
        self.assertNotRejected()
        self.assertEqual(self.level("BUY", 101), [("b1", 3)])

    def test_reuse_at_same_price_as_cancelled_order(self):
        # The cancelled b1 (qty 0) and the new b1 share one queue
        self.run_orders("BUY GFD b1 100 5", "CANCEL b1", "BUY GFD b1 100 3")
        self.assertNotRejected()
        self.assertEqual(self.level("BUY", 100), [("b1", 3)])

    def test_cancel_reused_id_cancels_new_order(self):
        self.run_orders("BUY GFD b1 100 5", "CANCEL b1", "BUY GFD b1 100 3", "CANCEL b1")
        self.assertIsNone(self.best_bid())
        self.assertNotIn("b1", self.lookup())

    def test_reused_id_matches_with_new_quantity(self):
        self.run_orders("BUY GFD b1 100 5", "CANCEL b1", "BUY GFD b1 100 3", "SELL GFD s1 100 3")
        [line] = self.trade_lines()
        self.assertIn("b1", line)
        self.assertEqual(self.trades(), [("b1", "s1", 100, 3)])
        self.assertIsNone(self.best_bid())
        self.assertIsNone(self.best_ask())


class TestMarketOrders(OrderBookTestCase):
    """Market orders ("BUY MKT id qty" / "SELL MKT id qty") trade at any price
    against the opposite side. Whatever can't be filled is cancelled with a
    message: a market order never rests in the book."""

    def assertNoInfinity(self):
        for side in ("BUY", "SELL"):
            for p in self.ob.book[side]["heap"]:
                self.assertNotEqual(abs(p), float("inf"), f"infinite price in {side} heap")
        self.assertNotIn("inf", self.out)

    def assertUnfilled(self, ord_id, qty):
        self.assertIn(f"  {ord_id} unfilled {qty} cancelled (market order)", self.out)

    def assertNoUnfilledMessage(self):
        self.assertNotIn("cancelled (market order)", self.out)

    # ---- market buy ----------------------------------------------------------
    def test_market_buy_exact_fill(self):
        self.run_orders("SELL GFD s1 100 5", "BUY MKT m1 5")
        self.assertEqual(self.trade_prices(), ["100"])
        self.assertNoUnfilledMessage()
        self.assertIsNone(self.best_ask())
        self.assertIsNone(self.best_bid())

    def test_market_buy_smaller_than_best_ask(self):
        self.run_orders("SELL GFD s1 100 5", "BUY MKT m1 2")
        self.assertNoUnfilledMessage()
        self.assertEqual(self.level("SELL", 100), [("s1", 3)])
        self.assertIsNone(self.best_bid())

    def test_market_buy_sweeps_any_price(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 150 3", "SELL GFD s3 1000 5",
                        "BUY MKT m1 6")
        self.assertNoUnfilledMessage()
        self.assertEqual(self.trade_prices(), ["100", "150", "1000"])
        self.assertEqual(self.level("SELL", 1000), [("s3", 4)])
        self.assertEqual(self.prices("SELL"), {1000})

    def test_market_buy_fifo_within_level(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 100 3", "BUY MKT m1 3")
        self.assertEqual(self.level("SELL", 100), [("s2", 2)])

    def test_market_buy_remainder_is_dropped(self):
        self.run_orders("SELL GFD s1 100 2", "BUY MKT m1 5")
        self.assertEqual(self.trade_prices(), ["100"])
        self.assertUnfilled("m1", 3)
        self.assertIsNone(self.best_ask())
        self.assertIsNone(self.best_bid())       # the unfilled 3 does not rest
        self.assertNotIn("m1", self.lookup())
        self.assertNoInfinity()

    def test_market_buy_into_empty_book(self):
        self.run_orders("BUY MKT m1 5")
        self.assertEqual(self.trade_lines(), [])
        self.assertUnfilled("m1", 5)
        self.assertIsNone(self.best_bid())
        self.assertNoInfinity()

    def test_market_buy_with_only_bids_in_book(self):
        self.run_orders("BUY GFD b1 99 5", "BUY MKT m1 3")
        self.assertEqual(self.trade_lines(), [])
        self.assertUnfilled("m1", 3)
        self.assertEqual(self.level("BUY", 99), [("b1", 5)])

    def test_market_buy_skips_cancelled_asks(self):
        self.run_orders("SELL GFD s1 100 5", "SELL GFD s2 101 5", "CANCEL s1", "BUY MKT m1 2")
        self.assertEqual(self.trade_prices(), ["101"])
        self.assertEqual(self.level("SELL", 101), [("s2", 3)])

    # ---- market sell ---------------------------------------------------------
    def test_market_sell_exact_fill(self):
        self.run_orders("BUY GFD b1 100 5", "SELL MKT m1 5")
        self.assertEqual(self.trade_prices(), ["100"])
        self.assertNoUnfilledMessage()
        self.assertIsNone(self.best_bid())
        self.assertIsNone(self.best_ask())

    def test_market_sell_smaller_than_best_bid(self):
        self.run_orders("BUY GFD b1 100 5", "SELL MKT m1 2")
        self.assertNoUnfilledMessage()
        self.assertEqual(self.level("BUY", 100), [("b1", 3)])
        self.assertIsNone(self.best_ask())

    def test_market_sell_sweeps_highest_first_at_any_price(self):
        self.run_orders("BUY GFD b1 100 2", "BUY GFD b2 50 3", "BUY GFD b3 1 5", "SELL MKT m1 6")
        self.assertNoUnfilledMessage()
        self.assertEqual(self.trade_prices(), ["100", "50", "1"])
        self.assertEqual(self.level("BUY", 1), [("b3", 4)])

    def test_market_sell_fifo_within_level(self):
        self.run_orders("BUY GFD b1 100 2", "BUY GFD b2 100 3", "SELL MKT m1 3")
        self.assertEqual(self.level("BUY", 100), [("b2", 2)])

    def test_market_sell_remainder_is_dropped(self):
        self.run_orders("BUY GFD b1 100 2", "SELL MKT m1 5")
        self.assertUnfilled("m1", 3)
        self.assertIsNone(self.best_bid())
        self.assertIsNone(self.best_ask())
        self.assertNotIn("m1", self.lookup())
        self.assertNoInfinity()

    def test_market_sell_into_empty_book(self):
        self.run_orders("SELL MKT m1 5")
        self.assertEqual(self.trade_lines(), [])
        self.assertUnfilled("m1", 5)
        self.assertIsNone(self.best_ask())
        self.assertNoInfinity()

    def test_market_sell_skips_cancelled_bids(self):
        self.run_orders("BUY GFD b1 101 5", "BUY GFD b2 100 5", "CANCEL b1", "SELL MKT m1 2")
        self.assertEqual(self.trade_prices(), ["100"])
        self.assertEqual(self.level("BUY", 100), [("b2", 3)])

    # ---- ids and interaction with limit orders -------------------------------
    def test_market_order_id_never_blocks_reuse(self):
        self.run_orders("SELL GFD s1 100 1", "BUY MKT m1 1", "BUY GFD m1 99 5")
        self.assertEqual(self.level("BUY", 99), [("m1", 5)])

    def test_market_order_with_resting_id_is_rejected(self):
        self.run_orders("BUY GFD b1 99 5", "SELL GFD s1 100 5", "BUY MKT b1 5")
        self.assertIn("REJECT b1 duplicate order id", self.out)
        self.assertEqual(self.trade_lines(), [])
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])

    def test_limit_order_after_market_order_in_same_batch(self):
        self.run_orders("SELL GFD s1 100 2", "BUY MKT m1 5", "SELL GFD s2 101 4", "BUY GFD b1 101 1")
        self.assertEqual(self.trade_prices(), ["100", "101"])
        self.assertEqual(self.level("SELL", 101), [("s2", 3)])

    def test_print_after_market_orders(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 101 3", "BUY MKT m1 4", "PRINT")
        self.assertEqual(self.out.splitlines()[-3:], ["ASKS", "  101 x 1", "BIDS"])

    def test_unfilled_message_after_sweeping_whole_book(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 101 3", "BUY MKT m1 10")
        self.assertEqual(self.trade_prices(), ["100", "101"])
        self.assertUnfilled("m1", 5)
        self.assertIsNone(self.best_ask())

    def test_rejected_duplicate_market_order_has_no_unfilled_message(self):
        self.run_orders("BUY GFD b1 99 5", "BUY MKT b1 5")
        self.assertNoUnfilledMessage()

    # ---- the order type is its own field, so "MKT" is a valid id --------------
    def test_mkt_as_id_is_a_limit_order(self):
        self.run_orders("BUY GFD MKT 100 5")
        self.assertEqual(self.level("BUY", 100), [("MKT", 5)])
        self.assertEqual(self.lookup(), {"MKT": ["BUY", 100]})

    def test_mkt_as_id_can_be_cancelled(self):
        self.run_orders("SELL GFD MKT 100 5", "CANCEL MKT")
        self.assertIsNone(self.best_ask())

    def test_mkt_as_id_in_market_order(self):
        self.run_orders("SELL GFD s1 100 5", "BUY MKT MKT 2")
        self.assertEqual(self.trade_prices(), ["100"])
        self.assertEqual(self.level("SELL", 100), [("s1", 3)])

    def test_mkt_keyword_is_case_sensitive(self):
        self.run_orders("SELL GFD s1 100 5", "BUY mkt m1 5")
        self.assertIn("Unable to process order", self.out)
        self.assertEqual(self.trade_lines(), [])

    # ---- malformed -----------------------------------------------------------
    def test_market_order_missing_qty_is_unprocessable(self):
        self.assertUnprocessable("BUY MKT m1")

    def test_market_order_non_numeric_qty_is_unprocessable(self):
        self.assertUnprocessable("SELL MKT m1 abc")


class TestIOCOrders(OrderBookTestCase):
    """IOC ("SIDE IOC id price qty") trades like a limit order, up to its price,
    and then cancels whatever is left instead of resting it."""

    def assertIOCCancelled(self, ord_id, qty):
        self.assertIn(f"  {ord_id} unfilled {qty} cancelled (IOC)", self.out)

    def assertNoIOCCancel(self):
        self.assertNotIn("cancelled (IOC)", self.out)

    def assertNothingRests(self, ord_id):
        self.assertNotIn(ord_id, self.lookup())
        for side in ("BUY", "SELL"):
            for dq in self.ob.book[side]["deques"].values():
                self.assertNotIn(ord_id, [o.order_id for o in dq])

    # ---- incoming IOC BUY ------------------------------------------------------
    def test_ioc_buy_full_fill(self):
        self.run_orders("SELL GFD s1 100 5", "BUY IOC i1 100 5")
        self.assertEqual(self.trades(), [("s1", "i1", 100, 5)])
        self.assertNoIOCCancel()
        self.assertNothingRests("i1")
        self.assertIsNone(self.best_ask())

    def test_ioc_buy_smaller_than_resting(self):
        self.run_orders("SELL GFD s1 100 5", "BUY IOC i1 100 2")
        self.assertEqual(self.level("SELL", 100), [("s1", 3)])
        self.assertNoIOCCancel()

    def test_ioc_buy_partial_fill_cancels_remainder(self):
        self.run_orders("SELL GFD s1 100 2", "BUY IOC i1 100 5")
        self.assertEqual(self.trades(), [("s1", "i1", 100, 2)])
        self.assertIOCCancelled("i1", 3)
        self.assertNothingRests("i1")
        self.assertIsNone(self.best_bid())

    def test_ioc_buy_below_ask_cancels_everything(self):
        self.run_orders("SELL GFD s1 100 5", "BUY IOC i1 99 5")
        self.assertEqual(self.trade_lines(), [])
        self.assertIOCCancelled("i1", 5)
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])
        self.assertIsNone(self.best_bid())

    def test_ioc_buy_into_empty_book(self):
        self.run_orders("BUY IOC i1 100 5")
        self.assertIOCCancelled("i1", 5)
        self.assertNothingRests("i1")

    def test_ioc_buy_stops_at_limit_price(self):
        # the key difference from MKT: 102 is above the IOC's limit
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 102 5", "BUY IOC i1 101 5")
        self.assertEqual(self.trades(), [("s1", "i1", 100, 2)])
        self.assertIOCCancelled("i1", 3)
        self.assertEqual(self.level("SELL", 102), [("s2", 5)])

    def test_ioc_buy_sweeps_levels_within_limit(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 101 3", "SELL GFD s3 103 5",
                        "BUY IOC i1 102 10")
        self.assertEqual(self.trade_prices(), ["100", "101"])
        self.assertIOCCancelled("i1", 5)
        self.assertEqual(self.prices("SELL"), {103})

    def test_ioc_buy_trades_at_resting_price(self):
        self.run_orders("SELL GFD s1 100 5", "BUY IOC i1 105 5")
        self.assertEqual(self.trades(), [("s1", "i1", 100, 5)])

    def test_ioc_buy_fifo_within_level(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 100 3", "BUY IOC i1 100 3")
        self.assertEqual(self.trades(), [("s1", "i1", 100, 2), ("s2", "i1", 100, 1)])
        self.assertEqual(self.level("SELL", 100), [("s2", 2)])

    def test_ioc_buy_skips_cancelled_orders(self):
        self.run_orders("SELL GFD s1 100 5", "SELL GFD s2 100 3", "CANCEL s1",
                        "BUY IOC i1 100 5")
        self.assertEqual(self.trades(), [("s2", "i1", 100, 3)])
        self.assertIOCCancelled("i1", 2)

    def test_ioc_buy_does_not_touch_resting_bids(self):
        self.run_orders("BUY GFD b1 99 5", "BUY IOC i1 100 3")
        self.assertEqual(self.level("BUY", 99), [("b1", 5)])
        self.assertEqual(self.level("BUY", 100), [])

    # ---- incoming IOC SELL -----------------------------------------------------
    def test_ioc_sell_full_fill(self):
        self.run_orders("BUY GFD b1 100 5", "SELL IOC i1 100 5")
        self.assertEqual(self.trades(), [("b1", "i1", 100, 5)])
        self.assertNoIOCCancel()
        self.assertIsNone(self.best_bid())

    def test_ioc_sell_partial_fill_cancels_remainder(self):
        self.run_orders("BUY GFD b1 100 2", "SELL IOC i1 100 5")
        self.assertIOCCancelled("i1", 3)
        self.assertNothingRests("i1")
        self.assertIsNone(self.best_ask())

    def test_ioc_sell_above_bid_cancels_everything(self):
        self.run_orders("BUY GFD b1 100 5", "SELL IOC i1 101 5")
        self.assertEqual(self.trade_lines(), [])
        self.assertIOCCancelled("i1", 5)
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])

    def test_ioc_sell_stops_at_limit_price(self):
        self.run_orders("BUY GFD b1 102 2", "BUY GFD b2 99 5", "SELL IOC i1 100 5")
        self.assertEqual(self.trades(), [("b1", "i1", 102, 2)])
        self.assertIOCCancelled("i1", 3)
        self.assertEqual(self.level("BUY", 99), [("b2", 5)])

    def test_ioc_sell_sweeps_highest_first(self):
        self.run_orders("BUY GFD b1 102 2", "BUY GFD b2 101 3", "SELL IOC i1 101 4")
        self.assertEqual(self.trade_prices(), ["102", "101"])
        self.assertEqual(self.level("BUY", 101), [("b2", 1)])
        self.assertNoIOCCancel()

    # ---- ids, cancel, interaction ----------------------------------------------
    def test_ioc_id_reusable_afterwards(self):
        self.run_orders("BUY IOC i1 100 5", "BUY GFD i1 99 5")
        self.assertEqual(self.level("BUY", 99), [("i1", 5)])

    def test_ioc_with_resting_id_is_rejected(self):
        self.run_orders("BUY GFD b1 99 5", "SELL GFD s1 100 5", "BUY IOC b1 100 5")
        self.assertIn("REJECT b1 duplicate order id", self.out)
        self.assertEqual(self.trade_lines(), [])
        self.assertNoIOCCancel()
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])

    def test_cancel_after_ioc_is_noop(self):
        self.run_orders("SELL GFD s1 100 2", "BUY IOC i1 100 5", "CANCEL i1")
        self.assertIsNone(self.best_bid())
        self.assertIsNone(self.best_ask())

    def test_ioc_never_shows_in_print(self):
        self.run_orders("BUY IOC i1 100 5", "SELL IOC i2 200 5", "PRINT")
        self.assertEqual(self.printed_book(), ["ASKS", "BIDS"])

    def test_ioc_vs_market_on_same_book(self):
        book = ("SELL GFD s1 100 2", "SELL GFD s2 105 5")
        self.run_orders(*book, "BUY IOC i1 101 4")
        self.assertEqual(self.trade_prices(), ["100"])          # IOC stops at 101
        self.setUp()
        self.run_orders(*book, "BUY MKT m1 4")
        self.assertEqual(self.trade_prices(), ["100", "105"])   # MKT takes any price

    def test_gfd_after_ioc_in_same_batch(self):
        self.run_orders("SELL GFD s1 100 2", "BUY IOC i1 100 5", "BUY GFD b1 100 5")
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])

    # ---- output ---------------------------------------------------------------------
    def test_ioc_output(self):
        self.run_orders("SELL GFD s1 100 2", "BUY IOC i1 101 5")
        self.assertEqual(self.out.splitlines(), [
            "ORDER s1 SELL LIMIT 100 x 2",
            "ORDER i1 BUY IOC 101 x 5",
            "TRADE s1 i1 100 2",
            "  s1 fully filled, removed from book",
            "  i1 has 3 remaining",
            "  i1 unfilled 3 cancelled (IOC)",
        ])

    def test_ioc_no_cross_output(self):
        self.run_orders("SELL IOC i1 100 4")
        self.assertEqual(self.out.splitlines(), [
            "ORDER i1 SELL IOC 100 x 4",
            "  i1 unfilled 4 cancelled (IOC)",
        ])

    # ---- malformed ------------------------------------------------------------------
    def test_ioc_missing_qty_is_unprocessable(self):
        self.assertUnprocessable("BUY IOC i1 100")

    def test_ioc_non_numeric_price_is_unprocessable(self):
        self.assertUnprocessable("SELL IOC i1 abc 5")


class TestOrderTypes(OrderBookTestCase):
    """Parsing of the order-type field: GFD, IOC, MKT."""

    def test_gfd_rests_and_is_labelled_limit(self):
        self.run_orders("BUY GFD b1 100 5")
        self.assertEqual(self.out.splitlines(), ["ORDER b1 BUY LIMIT 100 x 5"])
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])

    def test_order_type_stored_on_order(self):
        self.run_orders("BUY GFD b1 100 5")
        self.assertEqual(self.ob.book["LOOKUP"]["b1"].order_type, "GFD")

    def test_unknown_type_is_not_processed(self):
        self.run_orders("BUY LMT b1 100 5")
        self.assertEqual(self.out.splitlines(),
                         ["Unable to process order: ['BUY', 'LMT', 'b1', '100', '5']"])
        self.assertIsNone(self.best_bid())

    def test_old_format_without_type_is_not_processed(self):
        self.run_orders("BUY b1 100 5")
        self.assertIn("Unable to process order", self.out)
        self.assertIsNone(self.best_bid())

    def test_type_is_case_sensitive(self):
        self.run_orders("BUY gfd b1 100 5", "SELL ioc s1 100 5")
        self.assertEqual(self.out.count("Unable to process order"), 2)

    def test_no_header_for_unprocessable_order(self):
        self.run_orders("BUY XYZ b1 100 5")
        self.assertNotIn("ORDER ", self.out)

    def test_batch_continues_after_unprocessable_order(self):
        self.run_orders("BUY LMT b1 100 5", "BUY GFD b2 100 5")
        self.assertEqual(self.level("BUY", 100), [("b2", 5)])



class TestOrderValidation(OrderBookTestCase):
    """_parse_order rejects anything malformed; processOrders reports it and
    carries on with the rest of the batch."""

    # ---- field count ---------------------------------------------------------
    def test_too_few_fields(self):
        self.assertUnprocessable("BUY GFD b1 100", "SELL IOC i1 100", "BUY MKT m1",
                                 "BUY GFD b1", "SELL MKT")

    def test_too_many_fields(self):
        self.assertUnprocessable("BUY GFD b1 100 5 7", "SELL IOC i1 100 5 7",
                                 "BUY MKT m1 5 100")

    def test_market_order_in_limit_shape(self):
        # a price where MKT has none: 5 fields for a 4-field type
        self.assertUnprocessable("BUY MKT m1 100 5")

    def test_side_alone(self):
        self.assertUnprocessable("BUY", "SELL")

    # ---- numbers ---------------------------------------------------------------
    def test_non_numeric_qty(self):
        self.assertUnprocessable("BUY GFD b1 100 abc", "SELL IOC i1 100 x", "BUY MKT m1 five")

    def test_non_numeric_price(self):
        self.assertUnprocessable("BUY GFD b1 abc 5", "SELL IOC i1 1.5 5")

    def test_negative_quantity_rejected(self):
        self.assertUnprocessable("BUY GFD b1 100 -5", "SELL IOC i1 100 -1", "BUY MKT m1 -3")

    def test_zero_quantity_rejected(self):
        self.assertUnprocessable("BUY GFD b1 100 0", "SELL IOC i1 100 0", "SELL MKT m1 0")

    def test_zero_or_negative_price_rejected(self):
        self.assertUnprocessable("BUY GFD b1 0 5", "SELL GFD s1 -100 5", "BUY IOC i1 0 5")

    def test_smallest_valid_order_accepted(self):
        self.run_orders("BUY GFD b1 1 1", "SELL MKT m1 1")
        self.assertNotIn("Unable to process order", self.out)
        self.assertEqual(self.trades(), [("b1", "m1", 1, 1)])

    # ---- effect on the rest of the batch ----------------------------------------
    def test_rejected_order_does_not_trade_against_book(self):
        self.run_orders("SELL GFD s1 100 5")
        self.assertUnprocessable("BUY GFD b1 100 -5", "BUY MKT m1 5 1")
        self.assertEqual(self.level("SELL", 100), [("s1", 5)])

    def test_invalid_order_does_not_block_its_id(self):
        self.run_orders("BUY GFD b1 100 0", "BUY GFD b1 100 5")
        self.assertEqual(self.level("BUY", 100), [("b1", 5)])

    def test_batch_continues_after_invalid_orders(self):
        self.run_orders("BUY GFD b1 100", "BUY GFD b2 99 5", "SELL MKT m1 x", "SELL GFD s1 101 2")
        self.assertEqual(self.out.count("Unable to process order"), 2)
        self.assertEqual(self.level("BUY", 99), [("b2", 5)])
        self.assertEqual(self.level("SELL", 101), [("s1", 2)])

    # ---- blank lines -----------------------------------------------------------
    def test_empty_line_is_skipped_silently(self):
        self.run_orders("")
        self.assertEqual(self.out, "")

    def test_whitespace_only_lines_are_skipped(self):
        self.run_orders("   ", "\t", " \n ")
        self.assertEqual(self.out, "")

    def test_blank_lines_between_orders(self):
        self.run_orders("SELL GFD s1 100 5", "", "   ", "BUY GFD b1 100 2")
        self.assertEqual(self.trades(), [("s1", "b1", 100, 2)])
        self.assertNotIn("Unable to process order", self.out)
        self.assertNotIn("does not match anything", self.out)

    def test_message_shows_the_bad_order(self):
        self.run_orders("BUY GFD b1 100 -5")
        self.assertEqual(self.out.splitlines(),
                         ["Unable to process order: ['BUY', 'GFD', 'b1', '100', '-5']"])


class TestTradeOutput(OrderBookTestCase):
    """The exact lines printed for each trade:
        TRADE <resting id> <incoming id> <price> <qty>
          <resting id> fully filled, removed from book   (only if it is)
          <incoming id> fully filled | has <n> remaining
    """

    def lines(self):
        return self.out.splitlines()

    # ---- incoming BUY ----------------------------------------------------------
    def test_buy_exact_fill(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 5")
        self.assertEqual(self.lines(), [
            "ORDER s1 SELL LIMIT 100 x 5",
            "ORDER b1 BUY LIMIT 100 x 5",
            "TRADE s1 b1 100 5",
            "  s1 fully filled, removed from book",
            "  b1 fully filled",
        ])

    def test_buy_smaller_than_resting(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 100 2")
        self.assertEqual(self.lines(), [
            "ORDER s1 SELL LIMIT 100 x 5",
            "ORDER b1 BUY LIMIT 100 x 2",
            "TRADE s1 b1 100 2",
            "  b1 fully filled",
        ])

    def test_buy_larger_than_resting(self):
        self.run_orders("SELL GFD s1 100 2", "BUY GFD b1 100 5")
        self.assertEqual(self.lines(), [
            "ORDER s1 SELL LIMIT 100 x 2",
            "ORDER b1 BUY LIMIT 100 x 5",
            "TRADE s1 b1 100 2",
            "  s1 fully filled, removed from book",
            "  b1 has 3 remaining",
        ])

    def test_buy_sweep_prints_each_trade_in_order(self):
        self.run_orders("SELL GFD s1 100 2", "SELL GFD s2 101 3", "SELL GFD s3 102 5", "BUY GFD b1 103 6")
        self.assertEqual(self.lines(), [
            "ORDER s1 SELL LIMIT 100 x 2",
            "ORDER s2 SELL LIMIT 101 x 3",
            "ORDER s3 SELL LIMIT 102 x 5",
            "ORDER b1 BUY LIMIT 103 x 6",
            "TRADE s1 b1 100 2",
            "  s1 fully filled, removed from book",
            "  b1 has 4 remaining",
            "TRADE s2 b1 101 3",
            "  s2 fully filled, removed from book",
            "  b1 has 1 remaining",
            "TRADE s3 b1 102 1",
            "  b1 fully filled",
        ])

    def test_buy_trades_at_resting_price_not_limit(self):
        self.run_orders("SELL GFD s1 100 5", "BUY GFD b1 105 5")
        self.assertEqual(self.trades(), [("s1", "b1", 100, 5)])

    # ---- incoming SELL ---------------------------------------------------------
    def test_sell_exact_fill(self):
        self.run_orders("BUY GFD b1 100 5", "SELL GFD s1 100 5")
        self.assertEqual(self.lines(), [
            "ORDER b1 BUY LIMIT 100 x 5",
            "ORDER s1 SELL LIMIT 100 x 5",
            "TRADE b1 s1 100 5",
            "  b1 fully filled, removed from book",
            "  s1 fully filled",
        ])

    def test_sell_smaller_than_resting(self):
        self.run_orders("BUY GFD b1 100 5", "SELL GFD s1 100 2")
        self.assertEqual(self.lines(), [
            "ORDER b1 BUY LIMIT 100 x 5",
            "ORDER s1 SELL LIMIT 100 x 2",
            "TRADE b1 s1 100 2",
            "  s1 fully filled",
        ])

    def test_sell_larger_than_resting(self):
        self.run_orders("BUY GFD b1 100 2", "SELL GFD s1 100 5")
        self.assertEqual(self.lines(), [
            "ORDER b1 BUY LIMIT 100 x 2",
            "ORDER s1 SELL LIMIT 100 x 5",
            "TRADE b1 s1 100 2",
            "  b1 fully filled, removed from book",
            "  s1 has 3 remaining",
        ])

    def test_sell_sweep_prints_each_trade_in_order(self):
        self.run_orders("BUY GFD b1 102 2", "BUY GFD b2 101 3", "SELL GFD s1 100 4")
        self.assertEqual(self.trades(), [("b1", "s1", 102, 2), ("b2", "s1", 101, 2)])
        self.assertEqual(self.lines()[-1], "  s1 fully filled")

    def test_sell_trades_at_resting_price_not_limit(self):
        self.run_orders("BUY GFD b1 105 5", "SELL GFD s1 100 5")
        self.assertEqual(self.trades(), [("b1", "s1", 105, 5)])

    # ---- no trade, nothing printed ---------------------------------------------
    def test_resting_orders_print_only_headers(self):
        self.run_orders("BUY GFD b1 99 5", "SELL GFD s1 101 5")
        self.assertEqual(self.lines(), [
            "ORDER b1 BUY LIMIT 99 x 5",
            "ORDER s1 SELL LIMIT 101 x 5",
        ])

    def test_cancelled_order_prints_no_trade(self):
        self.run_orders("SELL GFD s1 100 5", "CANCEL s1", "SELL GFD s2 100 3", "BUY GFD b1 100 3")
        self.assertEqual(self.trades(), [("s2", "b1", 100, 3)])

    # ---- ORDER header ------------------------------------------------------------
    def test_header_printed_before_reject(self):
        self.run_orders("BUY GFD b1 99 5", "SELL GFD b1 98 1")
        self.assertEqual(self.lines(), [
            "ORDER b1 BUY LIMIT 99 x 5",
            "ORDER b1 SELL LIMIT 98 x 1",
            "REJECT b1 duplicate order id",
        ])

    def test_header_for_market_order_into_empty_book(self):
        self.run_orders("SELL MKT m1 4")
        self.assertEqual(self.lines(), [
            "ORDER m1 SELL MARKET x 4",
            "  m1 unfilled 4 cancelled (market order)",
        ])

    def test_no_header_for_cancel_print_or_unknown(self):
        self.run_orders("BUY GFD b1 99 5", "CANCEL b1", "PRINT", "HOLD x 1 1")
        self.assertEqual(sum(l.startswith("ORDER ") for l in self.lines()), 1)

    # ---- market orders ---------------------------------------------------------
    def test_market_order_output(self):
        self.run_orders("SELL GFD s1 100 2", "BUY MKT m1 5")
        self.assertEqual(self.lines(), [
            "ORDER s1 SELL LIMIT 100 x 2",
            "ORDER m1 BUY MARKET x 5",
            "TRADE s1 m1 100 2",
            "  s1 fully filled, removed from book",
            "  m1 has 3 remaining",
            "  m1 unfilled 3 cancelled (market order)",
        ])

    def test_market_order_full_fill_output(self):
        self.run_orders("BUY GFD b1 100 5", "SELL MKT m1 5")
        self.assertEqual(self.lines(), [
            "ORDER b1 BUY LIMIT 100 x 5",
            "ORDER m1 SELL MARKET x 5",
            "TRADE b1 m1 100 5",
            "  b1 fully filled, removed from book",
            "  m1 fully filled",
        ])


if __name__ == "__main__":
    unittest.main(verbosity=2)
