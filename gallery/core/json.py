import json

from .file import FileInput, cached_file
from .output import Output


class JsonFileInput(FileInput):
    def fetch(self):
        with cached_file(self.filename, 'r') as file:
            file.seek(0)
            self.inject('out', json.load(file))


class JsonFileOutput(Output):
    def __init__(self, filename: str, json_obj: dict):
        self.filename = filename
        self.json_obj = json_obj
        super().__init__()

    async def process(self):
        with cached_file(self.filename, 'w') as file:
            json.dump(self.json_obj, file, indent=4)
