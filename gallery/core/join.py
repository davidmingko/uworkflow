import asyncio
import math
import time
from collections.abc import Sequence

from .node import Node


class Join(Node):
    """Collect inputs until all endpoints receive data or the timeout expires.

    The timeout control value is measured in seconds. ``None`` disables the
    timer, and a finite timeout is measured from the first input of each batch.
    """

    def __init__(self, input_endpoints: Sequence[str] = ('A', 'B'), node_id=None):
        if isinstance(input_endpoints, (str, bytes)) or not isinstance(input_endpoints, Sequence):
            raise TypeError('Join input endpoints must be a sequence of names')
        input_endpoints = tuple(input_endpoints)
        if any(not isinstance(endpoint, str) or not endpoint for endpoint in input_endpoints):
            raise ValueError('Join input endpoints must be non-empty strings')
        if not input_endpoints:
            raise ValueError('Join requires at least one input endpoint')
        if len(set(input_endpoints)) != len(input_endpoints):
            raise ValueError('Join input endpoints must be unique')
        if {'in', 'out', 'timeout'}.intersection(input_endpoints):
            raise ValueError('Join input endpoints cannot use reserved endpoint names')

        super().__init__(
            endpoints=[*input_endpoints, 'out'],
            node_id=node_id,
            control=['timeout'],
        )
        self.input_endpoints = input_endpoints
        self._batch_started_at = None
        self._timeout_handle = None
        self._armed_timeout = None

    def _on_data_received(self, endpoint):
        if endpoint in self.input_endpoints and self._batch_started_at is None:
            self._batch_started_at = time.monotonic()
        if endpoint in self.input_endpoints:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return
            self._schedule_timeout()

    async def process(self):
        if not any(self.ep[endpoint] for endpoint in self.input_endpoints):
            self._cancel_timeout()
            self._batch_started_at = None
            return

        if self._batch_started_at is None:
            self._batch_started_at = time.monotonic()

        if all(self.ep[endpoint] for endpoint in self.input_endpoints):
            self._flush()
            return

        self._schedule_timeout()

    def reset(self, recurse=False):
        super().reset(recurse)
        if not any(self.ep[endpoint] for endpoint in self.input_endpoints):
            self._cancel_timeout()
            self._batch_started_at = None

    def _schedule_timeout(self):
        timeout = self.cep['timeout']
        if timeout is None:
            self._cancel_timeout()
            return
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise TypeError('Join timeout must be a number of seconds or None')
        if not math.isfinite(timeout) or timeout < 0:
            raise ValueError('Join timeout must be finite and non-negative')
        if self._timeout_handle is not None and timeout == self._armed_timeout:
            return

        self._cancel_timeout()
        self._armed_timeout = timeout
        remaining = timeout - (time.monotonic() - self._batch_started_at)
        self._timeout_handle = asyncio.get_running_loop().call_later(
            max(0.0, remaining),
            self._on_timeout,
        )

    def _on_timeout(self):
        self._timeout_handle = None
        self._armed_timeout = None
        if any(self.ep[endpoint] for endpoint in self.input_endpoints):
            self._flush()
        else:
            self._batch_started_at = None

    def _cancel_timeout(self):
        if self._timeout_handle is not None:
            self._timeout_handle.cancel()
        self._timeout_handle = None
        self._armed_timeout = None

    def _flush(self):
        self._cancel_timeout()
        self._batch_started_at = None
        for endpoint in self.input_endpoints:
            self.route_data(endpoint, 'out')
        self.post()


__all__ = ['Join']
