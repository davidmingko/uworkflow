import json
import yaml
from .node import Node

class Input(Node):
    def __init__(self):
        super().__init__(endpoints=['out'])

class PromptInput(Input):
    async def process(self, content):
        self.inject('out', content)
        await super().process()

class ConsoleInput(PromptInput):
    async def process(self):
        await super().process({ 'content': input(f'ConsoleInput> ') })

class FileInput(Input):
    def __init__(self, filename: str, constant=True):
        super().__init__()
        self.filename = filename
        if constant:
            self.properties['constant'] = constant
            self.fetch()    # once

    def fetch(self):
        with open(self.filename, 'r') as file:
            self.inject('out', { 'content': file.read() })

    async def process(self):
        if not self.properties.get('constant'):
            self.fetch()    # each time
        await super().process()

class JsonFileInput(FileInput):
    def fetch(self):
        with open(self.filename, 'r') as file:
            self.inject('out', json.load(file))

class YamlFileInput(FileInput):
    def fetch(self):
        with open(self.filename, 'r') as file:
            self.inject('out', yaml.safe_load(file.read()))
