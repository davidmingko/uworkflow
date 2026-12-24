from .gallery.core import node as _node


async def tick():
    if _node._ranks_dirty:
        _node.rank_nodes()
    for node in _node._rank_order:
        if not node._active:
            continue
        if node.rank > 0:
            node._active = False
        await node.process()
