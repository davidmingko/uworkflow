import uuid
from collections import defaultdict, deque

_all_nodes = dict()
_rank_order = []
_ranks_dirty = True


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

class Node(object):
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
        _all_nodes[self.id] = self
        self.name = name if name else self.__class__.__name__ + ':' + str(self.id)[-4:]
        self.rank = -1
        self._active = False
        _ranks_dirty = True
        self.print(f'init {self.name}')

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
        except KeyError:
            print(f'my endpoint data: {self.ep}')
            raise IndexError(f'Attempted to inject data into endpoint "{my_ep}" of {self}, ' +\
                             f'must be one of {list(self.ep.keys())}.')
        self._on_data_received(my_ep)

    def _on_data_received(self, endpoint):
        if self._endpoint_type(endpoint) != 'data':
            raise TypeError(f'Received data for non-data endpoint {endpoint!r} on {self}')

    def _take_messages(self, my_ep):
        try:
            messages = self.ep[my_ep]
        except KeyError:
            raise IndexError(f'Cannot take messages from endpoint "{my_ep}" of {self}, ' +\
                             f'must be one of {list(self.ep.keys())}.')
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
        dest.ep[dest_ep].extend(source_data)
        if source_data:
            dest._on_data_received(dest_ep)
        if clear_source:
            self.ep[source_ep] = deque()

    def post(self, reset=True):
        postings = 0
        for output_ep, dest_list in self.conn.items():
            if output_ep in self.ep:
                data_list = self.ep[output_ep]
                if data_list:
                    self.print(f'{self} post from endpoint {output_ep} to {dest_list}: {data_list}')
                    for dest, dest_ep in dest_list:
                        self.route_data(output_ep, dest_ep, dest, clear_source=False)
                        dest._active = True
                        postings += 1
                    data_list.clear()
            elif output_ep in self.cep:
                value = self.cep[output_ep]
                for dest,dest_ep in dest_list:
                    dest.cep[dest_ep] = value
                    #dest._active = True
            else:
                raise IndexError(f'Unknown connected endpoint {output_ep!r} on {self}')
        #if postings == 0 and len(self.conn) > 0:
        #    self.print(f'WARNING: {self} did not post')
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

    def print(self, fmt, **kwargs):
        if self.debug:
            print(fmt, **kwargs)

    def print_heading(self, heading, width=100):
        if len(heading) < width - 4 - 4:
            heading = f'--- {heading} '
            heading += '-' * (width - len(heading) - 1) + '<'
        self.print(heading)

    async def process(self):
        self._active = False
        self.post()
