from collections.abc import Sequence

from .node import Node


class Demux(Node):
    """Route the ``in`` queue to the remembered selected output endpoint."""

    def __init__(self, output_endpoints: Sequence[str] = ('A', 'B'), node_id=None):
        if isinstance(output_endpoints, (str, bytes)) or not isinstance(output_endpoints, Sequence):
            raise TypeError('Demux output endpoints must be a sequence of names')
        output_endpoints = tuple(output_endpoints)
        if any(not isinstance(endpoint, str) or not endpoint for endpoint in output_endpoints):
            raise ValueError('Demux output endpoints must be non-empty strings')
        if len(output_endpoints) < 2 or output_endpoints[:2] != ('A', 'B'):
            raise ValueError('Demux output endpoints must start with "A" and "B"')
        if len(set(output_endpoints)) != len(output_endpoints):
            raise ValueError('Demux output endpoints must be unique')
        if {'in', 'out', 'select'}.intersection(output_endpoints):
            raise ValueError('Demux output endpoints cannot use reserved endpoint names')

        super().__init__(
            endpoints=['in', *output_endpoints],
            node_id=node_id,
            control=['select'],
        )
        self.output_endpoints = output_endpoints
        self._selection = 'A'

    async def process(self):
        requested = self.cep['select']
        if requested is not None:
            if not isinstance(requested, str):
                raise TypeError('Demux selection must be an output endpoint name')
            if requested not in self.output_endpoints:
                raise ValueError(
                    f'Unknown Demux output endpoint {requested!r}; '
                    f'expected one of {self.output_endpoints}'
                )
            self._selection = requested

        for message in self._take_messages('in'):
            self.inject(self._selection, message)
        self.post(reset=False)


__all__ = ['Demux']
