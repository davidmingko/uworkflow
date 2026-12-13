from .node import Node

class Function(Node):
    def __init__(self, fn):
        super().__init__(endpoints=['in','out'])
        self.fn = fn

    async def process(self):
        self.ep['out'] = self.fn(self.ep['in'])
        await super().process()
