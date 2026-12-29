import asyncio
import unittest

from uworkflow.gallery.core import JoinParallel, JoinSerial
from uworkflow.gallery.core.node import Node, _all_nodes
from uworkflow.main import tick


class RecordingNode(Node):
    def __init__(self, name=None):
        super().__init__(name=name)
        self.received = []

    async def process(self):
        self.received.extend(self._take_messages('in'))


class JoinTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.nodes = []

    def make_node(self, cls, *args):
        node = cls(*args)
        node.debug = False
        self.nodes.append(node)
        return node

    def tearDown(self):
        for node in self.nodes:
            node.reset()
            _all_nodes.pop(node.id, None)

    async def test_parallel_waits_for_each_endpoint_and_flushes_all(self):
        join = self.make_node(JoinParallel)
        sink = self.make_node(Node)
        join.link(sink)
        join.inject('A', 1)
        join.inject('A', 2)
        await join.process()
        self.assertEqual(list(sink.ep['in']), [])
        join.inject('B', 3)
        await join.process()
        self.assertEqual(list(sink.ep['in']), [1, 2, 3])

    async def test_serial_waits_for_n_and_flushes_all_accumulated_inputs(self):
        join = self.make_node(JoinSerial)
        sink = self.make_node(Node)
        join.link(sink)
        join.cep['N'] = 3
        join.inject('in', 1)
        join.inject('in', 2)
        await join.process()
        self.assertEqual(list(sink.ep['in']), [])
        join.inject('in', 3)
        join.inject('in', 4)
        await join.process()
        self.assertEqual(list(sink.ep['in']), [1, 2, 3, 4])
        join.inject('in', 5)
        await join.process()
        self.assertEqual(list(join.ep['in']), [5])

    async def test_serial_requires_positive_integer_n(self):
        join = self.make_node(JoinSerial)
        join.inject('in', 'message')
        for value, error in ((None, ValueError), (0, ValueError), (-1, ValueError),
                             (True, TypeError), (1.5, TypeError), ('2', TypeError)):
            with self.subTest(value=value), self.assertRaises(error):
                join.cep['N'] = value
                await join.process()
        self.assertEqual(list(join.ep['in']), ['message'])

    async def test_serial_collects_posts_via_workflow(self):
        source = self.make_node(Node)
        join = self.make_node(JoinSerial)
        sink = self.make_node(RecordingNode)
        source.link(join)
        join.link(sink)
        join.cep['N'] = 2
        source.inject('out', 'first')
        source.post()
        await tick()
        self.assertEqual(sink.received, [])
        source.inject('out', 'second')
        source.post()
        await tick()
        self.assertEqual(sink.received, ['first', 'second'])

    async def test_timeout_flushes_partial_batches_for_both_classes(self):
        for cls, endpoint in ((JoinParallel, 'A'), (JoinSerial, 'in')):
            with self.subTest(cls=cls):
                join = self.make_node(cls)
                sink = self.make_node(Node)
                join.link(sink)
                if isinstance(join, JoinSerial):
                    join.cep['N'] = 2
                join.cep['timeout'] = 0.01
                join.inject(endpoint, 'partial')
                await join.process()
                await asyncio.sleep(0.05)
                self.assertEqual(list(sink.ep['in']), ['partial'])

    async def test_serial_reset_cancels_timeout(self):
        join = self.make_node(JoinSerial)
        sink = self.make_node(Node)
        join.link(sink)
        join.cep.update(N=2, timeout=0.01)
        join.inject('in', 'discarded')
        await join.process()
        join.reset()
        await asyncio.sleep(0.05)
        self.assertEqual(list(sink.ep['in']), [])


if __name__ == '__main__':
    unittest.main()
