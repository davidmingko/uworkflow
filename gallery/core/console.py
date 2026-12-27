from .input import PromptInput
from .output import Output


class ConsoleInput(PromptInput):
    async def process(self):
        await super().process({ 'content': input('ConsoleInput> ') })


class ConsoleOutput(Output):
    def __init__(self, formatter=lambda x: x, name=None):
        accept_fn = lambda entry: entry.get('content') is not None
        super().__init__(formatter=formatter, accept_fn=accept_fn, name=name)

    async def process(self):
        entries = self._take_messages('in')
        for entry in entries:
            if entry:
                if isinstance(entry, dict):
                    content = entry['content']
                elif isinstance(entry, str):
                    content = entry
                else:
                    raise TypeError('Output content is neither dict nor str:', entry)
                print(self.formatter(content))
