from .node import Node

class ep(Node):
    async def process(self):
        self.ep['out'] = self.ep['in']
        self.post(False)
