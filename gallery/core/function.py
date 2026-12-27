from .node import Node

class Function(Node):
    def __init__(self, fn, name=None):
        super().__init__(name=name, endpoints=['in','out'])
        self.fn = fn

    async def process(self):
        for message in self._take_messages('in'):
            self.ep['out'].append(self.fn(message))
        await super().process()
