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
        }

    def processOrders(self, orders:list[str]):
        # orders come in as list: ["BUY b1 100 5"]
        # first element: bid/ask, second: id, third: price, fourth: volume
        for order in orders:
            parts = order.split()
            cmd = parts[0]

            
            if cmd == "BUY" or cmd == "SELL":
                ord_id, price, qty = parts[1], int(parts[2]), int(parts[3])

                if cmd == "BUY":
                    # first check matching on buy side 

                    while qty > 0 and self.book['SELL']['heap'] and price >= self.book['SELL']['heap'][0]:
                        sell_p = self.book['SELL']['heap'][0]
                        sell_id, sell_qty = self.book['SELL']['deques'][sell_p][0] # grab the oldest order at that price
                        if qty <= sell_qty:
                            print("---------------")
                            print("Buy Order ID: ", ord_id, " fulfilled with Sell Order ID: ", sell_id, "at price: ", sell_p)
                            print("Total Orders Transacted = ", qty)
                            sell_qty = sell_qty - qty
                            print("Remaining Sell Orders for ID", sell_id, " is: ", sell_qty)
                            qty = 0
                        else:
                            print("---------------")
                            qty = qty - sell_qty
                            print("Buy Order ID: ", ord_id, " partially filled with Sell Order ID: ", sell_id, "at price: ", sell_p)
                            print("Total Orders Transacted = ", sell_qty)
                            print("Remaining amount for Buy Order ID ", ord_id, " is: ", qty)
                            sell_qty = 0

                        if sell_qty == 0:
                            self.book['SELL']['deques'][sell_p].popleft() # pop that sell order
                            # check if dictionary deque is empty at that price
                            if not self.book['SELL']['deques'][sell_p]:
                                heapq.heappop(self.book['SELL']['heap'])
                                del self.book['SELL']['deques'][sell_p]
                        else: 
                            self.book['SELL']['deques'][sell_p][0][1] = sell_qty

                    if qty > 0: 
                        if price not in self.book[cmd]['deques']: # check to see if price is in heap using book O(1) look up
                            heapq.heappush(self.book[cmd]["heap"],-price) # push negative to get max_heap
                        self.book[cmd]['deques'].setdefault(price, deque()).append([ord_id, qty])

                elif cmd == "SELL":

                    while qty > 0 and self.book['BUY']['heap'] and price <= -self.book['BUY']['heap'][0]:
                        buy_p = -self.book['BUY']['heap'][0]
                        buy_id, buy_qty = self.book['BUY']['deques'][buy_p][0] # grab the oldest order at that price
                        if qty <= buy_qty:
                            print("---------------")
                            print("Sell Order ID: ", ord_id, " fulfilled with Buy Order ID: ", buy_id, " at price: ", buy_p)
                            print("Total Orders Transacted = ", qty)
                            buy_qty = buy_qty - qty
                            print("Remaining Buy Orders for ID", buy_id, " is: ", buy_qty)
                            qty = 0
                        else:
                            print("---------------")
                            qty = qty - buy_qty
                            print("Sell Order ID: ", ord_id, " partially filled with Buy Order ID: ", buy_id, " at price: ", buy_p)
                            print("Total Orders Transacted = ", buy_qty)
                            print("Remaining amount for Sell Order ID ", ord_id, " is: ", qty)
                            buy_qty = 0

                        if buy_qty == 0:
                            self.book['BUY']['deques'][buy_p].popleft() # pop that sell order
                            # check if dictionary deque is empty at that price
                            if not self.book['BUY']['deques'][buy_p]:
                                heapq.heappop(self.book['BUY']['heap'])
                                del self.book['BUY']['deques'][buy_p]
                        else: 
                            self.book['BUY']['deques'][buy_p][0][1] = buy_qty
                    if qty > 0:
                        if price not in self.book[cmd]['deques']: # check to see if price is in heap using book O(1) look up
                            heapq.heappush(self.book[cmd]["heap"],price)
                        self.book[cmd]['deques'].setdefault(price, deque()).append([ord_id, qty])
                
            elif cmd == "CANCEL":
                ord_id = parts[1]

            elif cmd == "PRINT":
                self.printBook()

            else: 
                print("Specified order type does not match anything")

    def printBook(self):
        print(self.book)
    