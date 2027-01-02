import unittest

from uworkflow.gallery.core import node as node_module
from uworkflow.gallery.core.node import Node
from uworkflow.main import tick


class TickErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_reports_failing_node_and_preserves_exception(self):
        old_nodes = dict(node_module._all_nodes)
        old_rank_order = node_module._rank_order
        old_dirty = node_module._ranks_dirty
        node_module._all_nodes.clear()
        try:
            class FailingNode(Node):
                async def process(self):
                    raise ValueError('failed')

            node = FailingNode()
            node.debug = False
            node._active = True
            seen = []
            with self.assertRaisesRegex(ValueError, 'failed') as caught:
                await tick(on_error=lambda failed, error: seen.append((failed, error)))
            self.assertIs(seen[0][0], node)
            self.assertIs(seen[0][1], caught.exception)
        finally:
            node_module._all_nodes.clear()
            node_module._all_nodes.update(old_nodes)
            node_module._rank_order = old_rank_order
            node_module._ranks_dirty = old_dirty
