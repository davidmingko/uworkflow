import copy
import re
from collections import deque, defaultdict
from .node import Node

def find_chars_in_reverse(P, chars) -> int:
    for i in range(len(P)-1,0,-1):
        if P[i] in chars:
            return i+1
    return -1

def find_cut_off_point(P, max_chunk_size) -> int:
    if len(P) <= max_chunk_size:
        return max_chunk_size
    ws_loc = find_chars_in_reverse(P[:max_chunk_size], ".,:;?)]}>/*-=")
    if ws_loc != -1:
        return ws_loc
    return max_chunk_size

def chunk_it(P, max_chunk_size=2000):
    if type(P) is str:
        P = re.split(r'\n|\\n', P)
    blob = []
    length = 0
    for p in P:
        if len(p) + length > max_chunk_size:
            chunk = '\n'.join(blob)
            while chunk != '':
                cut_off_point = find_cut_off_point(chunk, max_chunk_size)
                yield chunk[:cut_off_point].rstrip()
                chunk = chunk[cut_off_point:].lstrip()
            blob.clear()
            length = 0
        blob.append(p)
        length += len(p)
    if len(blob) > 0:
        chunk = '\n'.join(blob)
        while chunk != '':
            cut_off_point = find_cut_off_point(chunk, max_chunk_size)
            yield chunk[:cut_off_point].rstrip()
            chunk = chunk[cut_off_point:].lstrip()

def paginate(text: str) -> dict[list]:
    sections = {}
    for i,chunk in enumerate(chunk_it(text, max_chunk_size=3500)):
        sections[f'PAGE{i+1}'] = [ chunk ]
    return sections

def paginate_by_heading(text: str) -> dict[list]:
    headings = defaultdict(list)
    current_heading = None
    for line in text.splitlines():
        if line.startswith('# '):
            heading = line[2:].strip()
            current_heading = heading
        headings[current_heading].append(line)
    return headings

class Chunker(Node):
    def __init__(self, max_chunk_size=2000, name=None):
        super().__init__(name=name, endpoints=['in','out'])
        self.max_chunk_size = max_chunk_size

    async def process(self):
        self.ep['out'] = deque()
        while self.ep['in']:
            entry = self.ep['in'].popleft()
            assert isinstance(entry, dict)
            for p in chunk_it(entry['content'], max_chunk_size=self.max_chunk_size):
                new_entry = copy.copy(entry)
                new_entry['content'] = p
                self.ep['out'].append(new_entry)
        await super().process()