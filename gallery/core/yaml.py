import yaml as yaml_lib

from .file import FileInput, cached_file
from .output import Output


class YamlFileInput(FileInput):
    def fetch(self):
        with cached_file(self.filename, 'r') as file:
            file.seek(0)
            self.inject('out', yaml_lib.safe_load(file.read()))


class YamlFileOutput(Output):
    def __init__(self, filename: str, yaml_obj, name=None):
        self.filename = filename
        self.yaml_obj = yaml_obj
        super().__init__(name=name)

    async def process(self):
        with cached_file(self.filename, 'w') as file:
            yaml_lib.safe_dump(self.yaml_obj, file)
