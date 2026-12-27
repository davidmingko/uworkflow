import json

from .file import FileInput, FileOutput, cached_file


class JsonFileInput(FileInput):
    def _read_entries(self):
        with cached_file(self.filename, 'r') as file:
            file.seek(0)
            content = file.read()
            if not content.strip():
                return []
            try:
                return [
                    json.loads(line) for line in content.splitlines() if line.strip()
                ]
            except json.JSONDecodeError:
                return [json.loads(content)]

    def fetch(self):
        for entry in self._read_entries():
            self.inject('out', entry)


class JsonFileOutput(FileOutput):
    def __init__(self, filename: str, mode: str = 'a', name=None):
        super().__init__(
            filename,
            formatter=self._format_json,
            accept_fn=self._accept_dict_entry,
            mode=mode,
            name=name,
        )

    @staticmethod
    def _format_json(entry):
        return json.dumps(entry) + '\n'

    @staticmethod
    def _accept_dict_entry(entry):
        if not isinstance(entry, dict):
            raise TypeError(f'JSON file output expects dict objects, got {type(entry)}')
        return True
