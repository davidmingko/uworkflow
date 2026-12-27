from .node import Node

class Output(Node):
    def __init__(self, formatter=lambda x: x, accept_fn=lambda x: x, name=None):
        super().__init__(name=name, endpoints=['in'])
        self.formatter = formatter
        self.accept_fn = accept_fn

    def post(self, reset=True):
        pass
