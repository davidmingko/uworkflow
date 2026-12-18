from .node import Node

class Input(Node):
    def __init__(self):
        super().__init__(endpoints=['out'])

class PromptInput(Input):
    async def process(self, content):
        self.inject('out', content)
        await super().process()
