from jinja2 import Template as JinjaTemplate
from .node import Node

class Template(Node):
    def __init__(self, name=None):
        super().__init__(name=name, endpoints=['template','vars','out'])

    async def process(self):
        variables = {}
        for entry in self._take_messages('vars'):
            if not isinstance(entry, dict):
                raise TypeError(f'Template variables must be dict objects, got {type(entry)}')
            variables.update(entry)

        for entry in self._take_messages('template'):
            if isinstance(entry, dict):
                entry = entry.get('content')
            if not isinstance(entry, str):
                raise TypeError(f'Template source must be a string, got {type(entry)}')
            self.inject('out', JinjaTemplate(entry).render(variables))
        await super().process()
