from .node import Node

class Select(Node):
    def __init__(self, select_fn):
        super().__init__(endpoints=['in','out'])
        self.select_fn = select_fn

    async def process(self):
        output_nodes = self.select_fn(self.ep, self.conn)
        self.post(output_nodes)
        await super().process()
