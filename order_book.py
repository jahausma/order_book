from collections import deque
import heapq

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
        """Parse "SIDE id price qty". A price of MKT makes it a market order.
        Returns (ord_id, price, qty, is_market)."""
        side, ord_id, price_tok, qty = parts[0], parts[1], parts[2], int(parts[3])
        if price_tok == "MKT":
            price = float("inf") if side == "BUY" else float("-inf")
            return ord_id, price, qty, True
        return ord_id, int(price_tok), qty, False

    def _announce(self, side, ord_id, price, qty, mkt):
        """Print a header line saying what kind of order is being processed."""
        if mkt:
            print(f"ORDER {ord_id} {side} MARKET x {qty}")
        else:
            print(f"ORDER {ord_id} {side} LIMIT {price} x {qty}")

    def processOrders(self, orders:list[str]):
        # orders come in as list: ["BUY b1 100 5"] or ["BUY m1 MKT 5"]
        # first element: bid/ask, second: id, third: price (or MKT), fourth: volume
        for order in orders:
            parts = order.split()
            cmd = parts[0]


            if cmd == "BUY":
                ord_id, price, qty, mkt = self._parse_order(parts)
                self._announce(cmd, ord_id, price, qty, mkt)

                 # check if there is a duplicate order
                if ord_id in self.book['LOOKUP']:
                    print(f"REJECT {ord_id} duplicate order id")
                    continue

                # check matching on buy side 
                while qty > 0 and self.book['SELL']['heap'] and price >= self.book['SELL']['heap'][0]:
                    sell_p = self.book['SELL']['heap'][0]
                    sell_id, sell_qty = self.book['SELL']['deques'][sell_p][0] # grab the oldest order at that price

                    # check if the sell order was cancelled
                    if sell_qty == 0:

                        self.book['SELL']['deques'][sell_p].popleft()
                        
                        # check if the deque at that price is now empty
                        if not self.book['SELL']['deques'][sell_p]:
                            heapq.heappop(self.book['SELL']['heap']) # pop from the heap
                            del self.book['SELL']['deques'][sell_p]  # delete that price level in dictionary
                        
                        continue

                    # trade as much as both orders allow
                    traded = min(qty, sell_qty)
                    qty -= traded
                    sell_qty -= traded

                    print(f"TRADE {sell_id} {ord_id} {sell_p} {traded}")  # resting, incoming, price, qty
                    if sell_qty == 0:
                        print(f"  {sell_id} fully filled, removed from book")
                    if qty == 0:
                        print(f"  {ord_id} fully filled")
                    else:
                        print(f"  {ord_id} has {qty} remaining")

                    if sell_qty == 0:
                        self.book['SELL']['deques'][sell_p].popleft() # pop that sell order
                        # check if dictionary deque is empty at that price
                        if not self.book['SELL']['deques'][sell_p]:
                            heapq.heappop(self.book['SELL']['heap'])
                            del self.book['SELL']['deques'][sell_p]

                        # check if sell_id is in cancel lookup
                        if sell_id in self.book['LOOKUP']:
                            del self.book['LOOKUP'][sell_id]
                        
                    else: 
                        self.book['SELL']['deques'][sell_p][0][1] = sell_qty

                if qty > 0:
                    if mkt:
                        print(f"  {ord_id} unfilled {qty} cancelled (market order)")
                    else:
                        if price not in self.book[cmd]['deques']: # check to see if price is in heap using book O(1) look up
                            heapq.heappush(self.book[cmd]["heap"],-price) # push negative to get max_heap
                        self.book[cmd]['deques'].setdefault(price, deque()).append([ord_id, qty])
                        self.book['LOOKUP'][ord_id] = [cmd, price]

            elif cmd == "SELL":
                ord_id, price, qty, mkt = self._parse_order(parts)
                self._announce(cmd, ord_id, price, qty, mkt)

                # check if there is a duplicate order
                if ord_id in self.book['LOOKUP']:
                    print(f"REJECT {ord_id} duplicate order id")
                    continue

                while qty > 0 and self.book['BUY']['heap'] and price <= -self.book['BUY']['heap'][0]:
                    buy_p = -self.book['BUY']['heap'][0]
                    buy_id, buy_qty = self.book['BUY']['deques'][buy_p][0] # grab the oldest order at that price

                    # check if the buy order was cancelled
                    if buy_qty == 0:

                        self.book['BUY']['deques'][buy_p].popleft()

                        # check if the deque at that price is now empty
                        if not self.book['BUY']['deques'][buy_p]:
                            heapq.heappop(self.book['BUY']['heap']) # pop from the heap
                            del self.book['BUY']['deques'][buy_p]  # delete that price level in dictionary
                        
                        continue

                    # trade as much as both orders allow
                    traded = min(qty, buy_qty)
                    qty -= traded
                    buy_qty -= traded

                    print(f"TRADE {buy_id} {ord_id} {buy_p} {traded}")  # resting, incoming, price, qty
                    if buy_qty == 0:
                        print(f"  {buy_id} fully filled, removed from book")
                    if qty == 0:
                        print(f"  {ord_id} fully filled")
                    else:
                        print(f"  {ord_id} has {qty} remaining")

                    if buy_qty == 0:
                        self.book['BUY']['deques'][buy_p].popleft() # pop that buy order
                        # check if dictionary deque is empty at that price
                        if not self.book['BUY']['deques'][buy_p]:
                            heapq.heappop(self.book['BUY']['heap'])
                            del self.book['BUY']['deques'][buy_p]
                        
                        # check if order id is in cancel lookup
                        if buy_id in self.book['LOOKUP']:
                            del self.book['LOOKUP'][buy_id]

                    else: 
                        self.book['BUY']['deques'][buy_p][0][1] = buy_qty

                if qty > 0:
                    if mkt:
                        print(f"  {ord_id} unfilled {qty} cancelled (market order)")
                    else:
                        if price not in self.book[cmd]['deques']: # check to see if price is in heap using book O(1) look up
                            heapq.heappush(self.book[cmd]["heap"],price)
                        self.book[cmd]['deques'].setdefault(price, deque()).append([ord_id, qty])
                        self.book['LOOKUP'][ord_id] = [cmd, price]

            elif cmd == 'CANCEL':
                ord_id = parts[1]

                if ord_id in self.book['LOOKUP']:
                    side, price = self.book['LOOKUP'][ord_id]

                    for o in self.book[side]['deques'][price]:

                        if o[0] == ord_id and o[1] > 0:
                            o[1] = 0 # set qty = 0
                            break

                    self.book['LOOKUP'].pop(ord_id, None)

            elif cmd == "PRINT":
                # take the keys from the dictionary
                ask_prices = list(self.book['SELL']['deques'].keys())
                bid_prices = list(self.book['BUY']['deques'].keys())

                # sort the prices, high to low
                ask_prices.sort(reverse=True)
                bid_prices.sort(reverse=True)

                # print the ask prices
                print("ASKS")

                for price in ask_prices:
                    price_list = self.book['SELL']['deques'][price]
                    curr_sum = 0
                    for o in price_list:
                        curr_sum += o[1]

                    if curr_sum != 0:
                        print(f"  {price} x {curr_sum}")

                # print the bid prices
                print("BIDS")
                
                for price in bid_prices:
                    price_list = self.book['BUY']['deques'][price]
                    curr_sum = 0
                    for o in price_list:
                        curr_sum += o[1]
                    
                    if curr_sum != 0:
                        print(f"  {price} x {curr_sum}")

            else: 
                print("Specified order type does not match anything")