from .gallery.core import node as _node


async def tick():
    if _node._ranks_dirty:
        _node.rank_nodes()
    for node in _node._rank_order:
        await node.process()
