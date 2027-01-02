import asyncio

from .gallery.core import node as _node

TICK_INTERVAL_SECONDS = 0.05
_tick_lock = asyncio.Lock()


async def tick(*, on_error=None):
    async with _tick_lock:
        if _node._ranks_dirty:
            _node.rank_nodes()
        for node in _node._rank_order:
            if not node._active:
                continue
            node._active = False
            try:
                await node.process()
            except Exception as error:
                node.log_exception(f'{node.name}: Processing failed', error)
                if on_error is not None:
                    on_error(node, error)
                raise


async def run():
    while True:
        await tick()
        await asyncio.sleep(TICK_INTERVAL_SECONDS)
