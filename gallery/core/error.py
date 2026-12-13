from .node import Node

class Error(Node):
    def __init__(self):
        super().__init__(endpoints=['in'])
