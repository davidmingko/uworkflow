from .node import Node

class Image(Node):
    def __init__(self):
        super().__init__(endpoints=['in','out'])
