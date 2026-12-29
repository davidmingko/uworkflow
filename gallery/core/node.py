import csv
import json
import math
import os
import threading
import traceback
import uuid
from collections import defaultdict, deque
from datetime import datetime

_all_nodes = dict()
_rank_order = []
_ranks_dirty = True
_log_file = os.environ.get('UWORKFLOW_DEBUG_CSV') or None
_log_lock = threading.RLock()


def configure_log_file(path: str | os.PathLike[str] | None):
    """Set the shared CSV log destination, or use the console when path is None."""
    global _log_file
    if path is not None:
        path = os.fspath(path)
        if not isinstance(path, str) or not path:
            raise ValueError('Log file must be a non-empty path or None')
    with _log_lock:
        _log_file = path


def _json_log_value(value, active):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (dict, list, tuple, deque, set, frozenset)):
        if id(value) in active:
            return '<circular reference>'
        active.add(id(value))
        try:
            if isinstance(value, dict):
                keys = [str(key) for key in value]
                if len(set(keys)) != len(keys):
                    return {'__mapping_entries__': [
                        {'key': key, 'key_type': type(original).__name__,
                         'value': _json_log_value(item, active)}
                        for key, (original, item) in zip(keys, value.items())
                    ]}
                return {
                    key: _json_log_value(item, active)
                    for key, item in zip(keys, value.values())
                }
            return [_json_log_value(item, active) for item in value]
        finally:
            active.remove(id(value))
    return str(value)


class LogSource:
    def __init__(self, name: str, debug: bool = True):
        self.name = name
        self.debug = debug

    def log(
        self, level: str, subject: str, details: dict | None = None, *,
        source_node: str | None = None, source_endpoint: str = '',
        dest_node: str = '', dest_endpoint: str = '',
    ):
        if not isinstance(level, str):
            raise TypeError('Log level must be a string')
        level = level.lower()
        if level not in ('debug', 'info', 'warning', 'error'):
            raise ValueError(f'Unknown log level: {level!r}')
        if not isinstance(subject, str) or not subject:
            raise ValueError('Log subject must be a non-empty string')
        if details is not None and not isinstance(details, dict):
            raise TypeError('Log details must be a dict or None')
        if source_node is None:
            source_node = self.name
        if any(not isinstance(value, str) for value in (source_node, source_endpoint, dest_node, dest_endpoint)):
            raise TypeError('Log node and endpoint names must be strings')
        if level in ('debug', 'info') and not self.debug:
            return
        timestamp = datetime.now().astimezone().isoformat(timespec='milliseconds')
        date, time = timestamp.split('T', 1)
        encoded = json.dumps(_json_log_value(details if details is not None else {}, set()),
                             ensure_ascii=False, allow_nan=False)
        with _log_lock:
            if _log_file is None:
                print(f'{timestamp} {level.upper()} {subject} {encoded}')
            else:
                with open(_log_file, 'a', encoding='utf-8', newline='') as file:
                    csv.writer(file, lineterminator='\n').writerow((
                        date, time, level, source_node, source_endpoint,
                        dest_node, dest_endpoint, subject, encoded,
                    ))

    def log_exception(
        self, subject: str, error: BaseException, details: dict | None = None, *,
        source_node: str | None = None, source_endpoint: str = '',
        dest_node: str = '', dest_endpoint: str = '',
    ):
        context = dict(details) if details is not None else {}
        context['exception'] = {
            'type': type(error).__name__,
            'message': str(error),
            'traceback': ''.join(traceback.format_exception(type(error), error, error.__traceback__)),
        }
        self.log('error', subject, context, source_node=source_node, source_endpoint=source_endpoint,
                 dest_node=dest_node, dest_endpoint=dest_endpoint)


def rank_nodes():
    global _rank_order, _ranks_dirty

    nodes = list(_all_nodes.values())
    indegree = {node: 0 for node in nodes}
    successors = {node: [] for node in nodes}

    for node in nodes:
        for connections in node.conn.values():
            for dest, _ in connections:
                if dest not in indegree:
                    raise ValueError(f'Connected node {dest} is not registered in _all_nodes')
                successors[node].append(dest)
                indegree[dest] += 1

    for node in nodes:
        node.rank = -1

    roots = deque(node for node in nodes if indegree[node] == 0)
    for root in roots:
        root.rank = 0

    ranked_count = 0
    while roots:
        node = roots.popleft()
        ranked_count += 1
        for dest in successors[node]:
            dest.rank = max(dest.rank, node.rank + 1)
            indegree[dest] -= 1
            if indegree[dest] == 0:
                roots.append(dest)

    if ranked_count != len(nodes):
        cyclic_nodes = [node.name for node in nodes if indegree[node] > 0]
        raise ValueError(f'Cannot rank cyclic node graph: {cyclic_nodes}')

    _rank_order = sorted(nodes, key=lambda node: node.rank)
    _ranks_dirty = False

class Node(LogSource):
    def __init__(
        self,
        name=None,
        endpoints=('in', 'out'),
        node_id=None,
        control=(),
    ):
        global _ranks_dirty

        endpoints = tuple(endpoints)
        control = tuple(control)
        if any(not isinstance(name, str) or not name for name in endpoints):
            raise ValueError('Data endpoint names must be non-empty strings')
        if any(not isinstance(name, str) or not name for name in control):
            raise ValueError('Control endpoint names must be non-empty strings')
        if len(set(endpoints)) != len(endpoints):
            raise ValueError('Data endpoint names must be unique')
        if len(set(control)) != len(control):
            raise ValueError('Control endpoint names must be unique')
        if set(endpoints).intersection(control):
            raise ValueError('Data and control endpoint names must not overlap')

        self.id = node_id if node_id is not None else uuid.uuid4().hex
        self.properties = dict()
        self.ep = { name:deque() for name in endpoints }
        self.cep = { name:None for name in control }
        self.conn = defaultdict(list)
        self.debug = True #False
        self.name = name if name else self.__class__.__name__ + ':' + str(self.id)[-4:]
        self.rank = -1
        self._active = False
        self.log('info', 'Initialized', {})
        _all_nodes[self.id] = self
        _ranks_dirty = True

    def __repr__(self):
        return self.name

    @staticmethod
    def deref(node_id: int):
        return _all_nodes.get(node_id)

    def link(self, dest, my_ep='out', dest_ep='in'):
        global _ranks_dirty

        if not isinstance(dest, Node):
            raise TypeError(f'Node connections require a Node destination, got {type(dest)}')
        if dest_ep is None:
            dest_ep = my_ep
        source_type = self._endpoint_type(my_ep)
        if source_type is None:
            raise IndexError(
                f'Unknown source endpoint {my_ep!r} on {self}; data endpoints: '
                f'{list(self.ep)}, control endpoints: {list(self.cep)}'
            )
        destination_type = dest._endpoint_type(dest_ep)
        if destination_type is None:
            raise IndexError(
                f'Unknown destination endpoint {dest_ep!r} on {dest}; data endpoints: '
                f'{list(dest.ep)}, control endpoints: {list(dest.cep)}'
            )
        if source_type != destination_type:
            raise TypeError(
                f'Cannot link {source_type} endpoint {my_ep!r} on {self} to '
                f'{destination_type} endpoint {dest_ep!r} on {dest}'
            )
        self.conn[my_ep].append((dest,dest_ep))
        _ranks_dirty = True

    def _endpoint_type(self, endpoint):
        if not isinstance(endpoint, str):
            return None
        if endpoint in self.ep:
            return 'data'
        if endpoint in self.cep:
            return 'control'
        return None

    def inject(self, my_ep, data):
        try:
            self.ep[my_ep].append(data)
        except KeyError as error:
            self.log_exception(f'Invalid input endpoint', error, {
                'endpoint': my_ep, 'available_endpoints': list(self.ep),
            }, source_node='', dest_node=self.name, dest_endpoint=str(my_ep))
            raise IndexError(f'Attempted to inject data into endpoint "{my_ep}" of {self}, ' +\
                             f'must be one of {list(self.ep.keys())}.') from error
        self._on_data_received(my_ep)

    def _on_data_received(self, endpoint):
        if self._endpoint_type(endpoint) != 'data':
            raise TypeError(f'Received data for non-data endpoint {endpoint!r} on {self}')

    def _take_messages(self, my_ep):
        try:
            messages = self.ep[my_ep]
        except KeyError as error:
            self.log_exception(f'Invalid input endpoint', error, {
                'endpoint': my_ep, 'available_endpoints': list(self.ep),
            }, source_endpoint=str(my_ep))
            raise IndexError(f'Cannot take messages from endpoint "{my_ep}" of {self}, ' +\
                             f'must be one of {list(self.ep.keys())}.') from error
        entries = list(messages)
        messages.clear()
        return entries

    def filter(self, my_ep, accept_fn=lambda x: True, reject_fn=lambda x: False):
        return [ msg for msg in self.ep[my_ep] if accept_fn(msg) and not reject_fn(msg) ]

    def reset(self, recurse=False):
        if not self.properties.get('constant', False):
            for v in self.ep.values():
                try:
                    v.clear()
                except AttributeError:
                    pass
        if recurse:
            for connection in self.conn:
                connection.reset()

    def route_data(self, source_ep, dest_ep, dest=None, clear_source=True):
        if dest is None: dest = self
        # pass all data internally from source to destination endpoint (no processing, just routing)
        source_data = self.ep[source_ep]
        if source_data and self.debug:
            action = 'Routing' if dest is self else 'Posting'
            self.log('info', f'{action} endpoint data', {'data': list(source_data)},
                     source_endpoint=source_ep, dest_node=dest.name, dest_endpoint=dest_ep)
        dest.ep[dest_ep].extend(source_data)
        if source_data:
            dest._on_data_received(dest_ep)
        if clear_source:
            self.ep[source_ep] = deque()

    def post(self, reset=True):
        for output_ep, dest_list in self.conn.items():
            if output_ep in self.ep:
                data_list = self.ep[output_ep]
                if data_list:
                    for dest, dest_ep in dest_list:
                        self.route_data(output_ep, dest_ep, dest, clear_source=False)
                        dest._active = True
                    data_list.clear()
            elif output_ep in self.cep:
                value = self.cep[output_ep]
                for dest,dest_ep in dest_list:
                    dest.cep[dest_ep] = value
                    #dest._active = True
            else:
                raise IndexError(f'Unknown connected endpoint {output_ep!r} on {self}')
        if reset:
            self.reset()

    def inherit_metadata(self, dest_entries, src_entries):
        metadata = dict()
        assert 'pop' in dir(dest_entries)
        assert 'pop' in dir(src_entries)
        for dest_entry in dest_entries:
            for src_entry in src_entries:
                for k,v in src_entry.get('metadata',{}).items():
                    metadata[k] = v
            dest_entry['metadata'] = metadata

    def print_heading(self, heading, width=100):
        if len(heading) < width - 4 - 4:
            heading = f'--- {heading} '
            heading += '-' * (width - len(heading) - 1) + '<'
        self.log('info', heading, {})

    async def process(self):
        self._active = False
        self.post()
