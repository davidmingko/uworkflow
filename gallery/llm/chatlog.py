from ..core.json import JsonFileInput, JsonFileOutput

_ROLES = {'system', 'user', 'assistant'}


def _validate_chat_record(record):
    if not isinstance(record, dict):
        raise TypeError(f'Chat log entries must be dict objects, got {type(record)}')
    if 'role' not in record or 'content' not in record:
        raise ValueError('Chat log entries require "role" and "content" fields')
    role = record['role']
    if not isinstance(role, str) or role not in _ROLES:
        raise ValueError(f'Invalid chat log role: {role!r}')


class ChatLogInput(JsonFileInput):
    def fetch(self):
        entries = self._read_entries()
        records = []
        for entry in entries:
            records.extend(entry if isinstance(entry, list) else [entry])
        for record in records:
            _validate_chat_record(record)
        self.inject('out', records)


class ChatLogOutput(JsonFileOutput):
    @staticmethod
    def _format_json(entry):
        _validate_chat_record(entry)
        return JsonFileOutput._format_json(entry)
