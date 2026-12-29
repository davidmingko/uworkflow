from .node import Node

class Input(Node):
    def __init__(self, name=None):
        super().__init__(name=name, endpoints=['out'])

class PromptInput(Input):
    async def process(self, content, output_ep='out'):
        self.inject(output_ep, content)
        await super().process()
