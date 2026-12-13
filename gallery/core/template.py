from jinja2 import Template
from .node import Node

class Template(Node):
    def __init__(self):
        super().__init__(endpoints=['template','vars','out'])

    async def process(self):
        vars = self.ep['vars'].get('content')
        assert vars is not None
        self.ep['out'].clear()
        for entry in self.ep['template']:
            template = Template(entry)
            self.ep['out'].append(template.render(vars))
        await self.post()
