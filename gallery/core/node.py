import uuid
from collections import defaultdict, deque

_all_nodes = dict()
_activated = set()

class Node(object):
    def __init__(self, endpoints=['in','out'], node_id=None):
        self.id = node_id if node_id is not None else uuid.uuid4().hex
        self.properties = dict()
        self.ep = { name:deque() for name in endpoints }
        self.conn = defaultdict(list)
        self.debug = False
        _all_nodes[self.id] = self
        self.name = self.__class__.__name__ + ':' + str(self.id)[-4:]
        self.rank = -1
        self.print(f'init {self.name}')

    def __repr__(self):
        return self.name

    @staticmethod
    def deref(node_id: int):
        return _all_nodes.get(node_id)

    def link(self, dest, my_ep='out', dest_ep='in'):
        if dest_ep is None:
            dest_ep = my_ep
        if dest_ep not in dest.ep:
            raise IndexError(f'Attempted to link output endpoint {my_ep} for {self} ' +\
                             f'to destination endpoint {dest_ep} of {dest}, but {dest_ep} ' +\
                             f'can only be one of {list(dest.ep.keys())}.')
        self.conn[my_ep].append((dest,dest_ep))

    def inject(self, my_ep, data):
        try:
            self.ep[my_ep].append(data)
        except KeyError:
            print(f'my endpoint data: {self.ep}')
            raise IndexError(f'Attempted to inject data into endpoint "{my_ep}" of {self}, ' +\
                             f'must be one of {list(self.ep.keys())}.')

    def filter(self, my_ep, accept_fn=lambda x: True, reject_fn=lambda x: False):
        return [ msg for msg in self.ep[my_ep] if accept_fn(msg) and not reject_fn(msg) ]

    def rank_recurse(self, value=0):
        if value >= self.rank:
            self.rank = value
        for L in self.conn.values():
            for dest, _ in L:
                dest.rank_recurse(value+1)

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

    def post(self, reset=True):
        for output_ep, dest_list in self.conn.items():
            data_list = self.ep.get(output_ep)
            assert type(data_list) is deque
            self.print(f'{self} post from endpoint {output_ep} to {dest_list}: {data_list}')
            while data_list:
                d = data_list.popleft()
                for dest,dest_ep in dest_list:
                    dest.inject(dest_ep, d)
                    if dest.rank == self.rank + 1:
                        _activated.add(dest)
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
        if self.rank == -1:
            self.rank_recurse()
        self.post()
        while _activated:
            dest = _activated.pop()
            self.print_heading(f'{self} r{self.rank} activating {dest} r{dest.rank}')
            await dest.process()
