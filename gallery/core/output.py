import json
from .node import Node

class Output(Node):
    def __init__(self, formatter=lambda x: x, accept_fn=lambda x: x):
        super().__init__(endpoints=['in'])
        self.formatter = formatter
        self.accept_fn = accept_fn

    def post(self, reset=True):
        pass
    
class ConsoleOutput(Output):
    def __init__(self, formatter=lambda x: x):
        accept_fn = lambda entry: entry.get('content') is not None
        super().__init__(formatter=formatter, accept_fn=accept_fn)

    async def process(self):
        entries = self.ep.pop('in', list())
        for entry in entries:
            if entry:
                if isinstance(entry, dict):
                    content = entry['content']
                elif isinstance(entry, str):
                    content = entry
                else:
                    raise TypeError('Output content is neither dict nor str:', entry)
                print(self.formatter(content))

class FileOutput(Output):
    def __init__(self, filename: str, formatter=lambda x: x, accept_fn=lambda x: x, truncation: str = 'none'):
        self.filename = filename
        self.truncation = truncation
        super().__init__(self, formatter=formatter, accept_fn=accept_fn)

    def truncate(self, mode: str):
        self.truncation = mode

    async def process(self):
        messages = self.filter(self.accept_fn)
        mode = 'w' if self.truncation != 'none' else 'a'
        self.truncation = False
        with open(self.filename, mode) as file:
            for msg in messages:
                file.write(self.formatter(msg))

class JsonFileOutput(Output):
    def __init__(self, filename: str, json_obj: dict):
        self.filename = filename
        self.json_obj = json_obj
        super().__init__(self)

    async def process(self):
        with open(self.filename, 'w') as file:
            json.dump(self.json_obj, file, indent=4)
