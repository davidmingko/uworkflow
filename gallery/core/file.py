import atexit
import os
import threading
from contextlib import contextmanager

from .input import Input
from .output import Output

IDLE_TIMEOUT_SECONDS = 30


class _FileHandleCache:
    def __init__(self):
        self._handles = {}
        self._timers = {}
        self._generations = {}
        self._lock = threading.RLock()

    @contextmanager
    def access(self, filename, mode):
        key = (os.path.abspath(os.fspath(filename)), mode)
        with self._lock:
            if mode != 'r':
                os.makedirs(os.path.dirname(key[0]), exist_ok=True)
            if mode == 'r':
                for (path, cached_mode), cached_handle in self._handles.items():
                    if path == key[0] and cached_mode != 'r' and not cached_handle.closed:
                        cached_handle.flush()
                        self._schedule_flush((path, cached_mode))
            handle = self._handles.get(key)
            if handle is None or handle.closed:
                handle = open(key[0], mode)
                self._handles[key] = handle
            elif mode == 'w':
                handle.seek(0)
                handle.truncate()
            try:
                yield handle
            finally:
                self._schedule_flush(key)

    def _schedule_flush(self, key):
        previous = self._timers.pop(key, None)
        if previous is not None:
            previous.cancel()

        generation = self._generations.get(key, 0) + 1
        self._generations[key] = generation
        timer = threading.Timer(
            IDLE_TIMEOUT_SECONDS,
            self._flush_if_idle,
            args=(key, generation),
        )
        timer.daemon = True
        self._timers[key] = timer
        timer.start()

    def _flush_if_idle(self, key, generation):
        with self._lock:
            if self._generations.get(key) != generation:
                return
            self._timers.pop(key, None)
            handle = self._handles.get(key)
            if handle is not None and not handle.closed:
                handle.flush()

    def flush_all(self):
        with self._lock:
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()
            for handle in self._handles.values():
                if not handle.closed:
                    handle.flush()


_file_handle_cache = _FileHandleCache()
atexit.register(_file_handle_cache.flush_all)


@contextmanager
def cached_file(filename, mode):
    with _file_handle_cache.access(filename, mode) as handle:
        yield handle


class FileInput(Input):
    def __init__(self, filename: str, constant=True, name=None):
        if not name:
            name = filename.split('/')[-1]
        super().__init__(name=name)
        self.filename = filename
        if constant:
            self.properties['constant'] = constant
            self.fetch()

    def fetch(self):
        with cached_file(self.filename, 'r') as file:
            file.seek(0)
            self.inject('out', { 'content': file.read() })

    async def process(self):
        if not self.properties.get('constant'):
            self.fetch()
        await super().process()


class FileOutput(Output):
    def __init__(self, filename: str, formatter=lambda x: x, accept_fn=lambda x: x, mode: str = 'a', name=None):
        self.filename = filename
        self.mode = mode
        assert self.mode in ('w', 'a')
        super().__init__(formatter=formatter, accept_fn=accept_fn, name=name)

    async def process(self):
        with cached_file(self.filename, self.mode) as file:
            entries = self.ep['in']
            while entries:
                msg = entries[0]
                if self.accept_fn(msg):
                    formatted = self.formatter(msg)
                    self.log('info', f'Write', {'file': self.filename, 'data': formatted})
                    file.write(formatted)
                entries.popleft()
