from .node import Node


class Concat(Node):
    """Concatenate plaintext and UTF-8 files from input messages in order."""

    def __init__(self, name=None):
        super().__init__(name=name, endpoints=['in', 'out'])

    async def process(self):
        messages = self._take_messages('in')
        if not messages:
            return
        parts = []
        for message in messages:
            if not isinstance(message, dict):
                raise TypeError('Concat input must be a dict')
            has_content = 'content' in message
            has_files = 'files' in message
            if has_content == has_files:
                raise ValueError('Concat input must contain either content or files')
            if has_content:
                content = message['content']
                if not isinstance(content, str):
                    raise TypeError('Concat content must be a string')
                parts.append(content)
            else:
                filenames = message['files']
                if not isinstance(filenames, list):
                    raise TypeError('Concat files must be a list of filenames')
                for filename in filenames:
                    if not isinstance(filename, str):
                        raise TypeError('Concat filenames must be strings')
                    if not filename:
                        raise ValueError('Concat filenames must not be empty')
                    with open(filename, encoding='utf-8', newline='') as file:
                        parts.append(file.read())
        self.inject('out', '\n'.join(parts))
        await super().process()


__all__ = ['Concat']
