from collections import deque
import heapq
from dataclasses import dataclass

EXPECTED_PARTS = {"GFD": 5, "IOC": 5, "MKT": 4}

@dataclass
class Order:
    side: str
    order_id: str
    price: int | None   # None = market order
    qty: int
    order_type: str

class OrderBook:

    def __init__(self):
        self.book = {
            "BUY":{
                "heap": [],
                "deques":{}
            },

            "SELL":{
                "heap": [],
                "deques": {}
            },

            "LOOKUP":{}
        }

    def _parse_order(self, parts):
        """Parse an order string. Returns an Order, or None if it's malformed."""
        # 1. type must be known
        if len(parts) < 2 or parts[1] not in EXPECTED_PARTS:
            return None
        side, order_type = parts[0], parts[1]

        # 2. right number of fields for that type
        if len(parts) != EXPECTED_PARTS[order_type]:
            return None

        ord_id = parts[2]

        # 3. numbers must be numbers, and positive
        try:
            qty = int(parts[-1])                               # qty is always the last field
            price = None if order_type == "MKT" else int(parts[3])
        except ValueError:
            return None
        if qty <= 0 or (price is not None and price <= 0):
            return None

        # 4. build the order (one return covers all three types)
        return Order(side=side, order_id=ord_id, price=price, qty=qty, order_type=order_type)
    
    def _announce(self, order):
        """Print a header line saying what kind of order is being processed."""
        if order.order_type == 'MKT':
            print(f"ORDER {order.order_id} {order.side} MARKET x {order.qty}")
        elif order.order_type == 'IOC':
            print(f"ORDER {order.order_id} {order.side} IOC {order.price} x {order.qty}")
        elif order.order_type == 'GFD':
            print(f"ORDER {order.order_id} {order.side} LIMIT {order.price} x {order.qty}")

    def _best_price(self, side:str):

        heap = self.book[side]['heap']

        if not heap:
            return None
        
        return -heap[0] if side == 'BUY' else heap[0]

    def _crosses(self, order:Order, best:int):

        # check for market order
        if order.price is None:
            return True

        if order.side == 'BUY':
            if order.price >= best:
                return True
        else:
            if order.price <= best:
                return True

        return False

    def _remove_front(self, opp: str, best: int):

        self.book[opp]['deques'][best].popleft()
                        
        # check if the deque at that price is now empty
        if not self.book[opp]['deques'][best]:
            heapq.heappop(self.book[opp]['heap']) # pop from the heap
            del self.book[opp]['deques'][best]  # delete that price level in dictionary


    def _match(self, order):

        opp = 'SELL' if order.side == 'BUY' else 'BUY'

        while order.qty > 0: 
            best = self._best_price(opp)

            if best is None or not self._crosses(order, best):
                break

            resting = self.book[opp]['deques'][best][0]

            if resting.qty == 0:
                self._remove_front(opp, best)
                continue

            # trade as much as both orders allow
            traded = min(order.qty, resting.qty)
            order.qty -= traded
            resting.qty -= traded

            print(f"TRADE {resting.order_id} {order.order_id} {best} {traded}")  # resting, incoming, price, qty
            if resting.qty == 0:
                print(f"  {resting.order_id} fully filled, removed from book")
            if order.qty == 0:
                print(f"  {order.order_id} fully filled")
            else:
                print(f"  {order.order_id} has {order.qty} remaining")

            if resting.qty == 0:
                self._remove_front(opp, best)
                self.book['LOOKUP'].pop(resting.order_id, None)

    def _rest(self, order):

        if order.qty <= 0: return

        book = self.book[order.side]
        if order.price not in book['deques']: # check to see if price is in heap using book O(1) look up
            heapq.heappush(book['heap'], -order.price if order.side == 'BUY' else order.price)
        book['deques'].setdefault(order.price, deque()).append(order)
        self.book['LOOKUP'][order.order_id] = order


    def _add_order(self, order):

        # check if there is a duplicate order
        if order.order_id in self.book['LOOKUP']:
            print(f"REJECT {order.order_id} duplicate order id")
            return

        self._match(order)

        if order.order_type == 'GFD':
            self._rest(order)
        else:
            if order.qty > 0:
                if order.order_type == "MKT":
                    print(f"  {order.order_id} unfilled {order.qty} cancelled (market order)")
                elif order.order_type == 'IOC':
                    print(f"  {order.order_id} unfilled {order.qty} cancelled (IOC)")

    def _cancel(self, ord_id:str):

        order = self.book['LOOKUP'].pop(ord_id, None)
        if order is not None:
            order.qty = 0

    def _print_side(self, side):

        prices = list(self.book[side]['deques'].keys())
        prices.sort(reverse=True)

        print("ASKS" if side == "SELL" else "BIDS")

        for price in prices:
            price_list = self.book[side]['deques'][price]
            curr_sum = 0
            for o in price_list:
                curr_sum += o.qty

            if curr_sum != 0:
                print(f"  {price} x {curr_sum}")

    def _print_book(self):

        self._print_side("SELL")
        self._print_side("BUY")

    def processOrders(self, orders:list[str]):

        for order in orders:
            parts = order.split()
            if not parts:          # skip empty / whitespace-only lines
                continue
            cmd = parts[0]

            if cmd in ('BUY','SELL'):

                od = self._parse_order(parts)

                if not od:
                    print(f"Unable to process order: {parts}")
                    continue

                self._announce(od)
                self._add_order(od)

            elif cmd == 'CANCEL':

                if len(parts) != 2:    # CANCEL takes exactly one id
                    print(f"Unable to process order: {parts}")
                    continue

                ord_id = parts[1]
                self._cancel(ord_id)

            elif cmd == "PRINT":
                self._print_book()

            else: 
                print("Specified order type does not match anything")