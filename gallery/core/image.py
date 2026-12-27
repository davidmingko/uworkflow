from .node import Node

class Image(Node):
    def __init__(self, name=None):
        super().__init__(name=name, endpoints=['in','out'])
