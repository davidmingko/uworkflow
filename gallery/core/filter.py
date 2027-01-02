from .node import Node

__all__ = ['Filter']


class Filter(Node):
    """Forward input messages accepted by a predicate."""

    def __init__(self, predicate, name=None):
        super().__init__(name=name, endpoints=['in', 'out'])
        self.predicate = predicate

    async def process(self):
        for message in self._take_messages('in'):
            if self.predicate(message):
                self.inject('out', message)
        await super().process()
