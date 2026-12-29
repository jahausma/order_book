

class OrderBook:

    def __init__(self):
        self.dictionary = {}


    def acceptOrder(self, order=tuple):
        """Takes in order of type tuple (bid/ask, price, id). Stores the order in """
        typ, price, id = order
        self.dictionary.get((type,price), []).append(id)

    def printBook(self):
        print(self.dictionary)
    