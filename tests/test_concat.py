import tempfile
import unittest
from pathlib import Path

from uworkflow.gallery.core import Concat
from uworkflow.gallery.core.node import Node, _all_nodes


class ConcatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.previous_nodes = set(_all_nodes)
        self.directory = tempfile.TemporaryDirectory()
        self.concat = Concat(name='concat')
        self.sink = Node(endpoints=['in'])
        self.concat.debug = self.sink.debug = False
        self.concat.link(self.sink)

    async def asyncTearDown(self):
        self.directory.cleanup()
        for node_id in set(_all_nodes) - self.previous_nodes:
            _all_nodes.pop(node_id, None)

    async def test_concatenates_content_and_files_in_input_order(self):
        first = Path(self.directory.name) / 'first.txt'
        second = Path(self.directory.name) / 'second.txt'
        first.write_bytes('one\r\n'.encode('utf-8'))
        second.write_text('two', encoding='utf-8')
        self.concat.inject('in', {'content': 'start:'})
        self.concat.inject('in', {'files': [str(second), str(first)]})
        self.concat.inject('in', {'content': ':end'})
        self.concat.inject('in', {'files': [str(second)]})
        await self.concat.process()
        self.assertEqual(self.sink._take_messages('in'), ['start:twoone\r\n:endtwo'])

    async def test_empty_batch_and_empty_inputs(self):
        await self.concat.process()
        self.assertFalse(self.sink.ep['in'])
        self.concat.inject('in', {'files': []})
        self.concat.inject('in', {'content': ''})
        await self.concat.process()
        self.assertEqual(self.sink._take_messages('in'), [''])

    async def test_invalid_inputs_and_unreadable_files_do_not_emit_partial_output(self):
        missing = str(Path(self.directory.name) / 'missing')
        for message, error in (
            ('text', TypeError), ({}, ValueError),
            ({'content': 'text', 'files': []}, ValueError),
            ({'content': 5}, TypeError), ({'files': 'file'}, TypeError),
            ({'files': [None]}, TypeError), ({'files': ['']}, ValueError),
            ({'files': [missing]}, FileNotFoundError),
        ):
            with self.subTest(message=message):
                self.concat.inject('in', {'content': 'prefix'})
                self.concat.inject('in', message)
                with self.assertRaises(error):
                    await self.concat.process()
                self.assertFalse(self.sink.ep['in'])


if __name__ == '__main__':
    unittest.main()
