from collections.abc import Sequence

from .node import Node


class Mux(Node):
    """Route the remembered selected input queue to the single ``out`` endpoint."""

    def __init__(self, input_endpoints: Sequence[str] = ('A', 'B'), node_id=None):
        if isinstance(input_endpoints, (str, bytes)) or not isinstance(input_endpoints, Sequence):
            raise TypeError('Mux input endpoints must be a sequence of names')
        input_endpoints = tuple(input_endpoints)
        if any(not isinstance(endpoint, str) or not endpoint for endpoint in input_endpoints):
            raise ValueError('Mux input endpoints must be non-empty strings')
        if len(input_endpoints) < 2 or input_endpoints[:2] != ('A', 'B'):
            raise ValueError('Mux input endpoints must start with "A" and "B"')
        if len(set(input_endpoints)) != len(input_endpoints):
            raise ValueError('Mux input endpoints must be unique')
        if {'in', 'out', 'select'}.intersection(input_endpoints):
            raise ValueError('Mux input endpoints cannot use reserved endpoint names')

        super().__init__(
            endpoints=[*input_endpoints, 'out'],
            node_id=node_id,
            control=['select'],
        )
        self.input_endpoints = input_endpoints
        self._selection = 'A'

    async def process(self):
        requested = self.cep['select']
        if requested is not None:
            if not isinstance(requested, str):
                raise TypeError('Mux selection must be an input endpoint name')
            if requested not in self.input_endpoints:
                raise ValueError(
                    f'Unknown Mux input endpoint {requested!r}; '
                    f'expected one of {self.input_endpoints}'
                )
            self._selection = requested

        for message in self._take_messages(self._selection):
            self.inject('out', message)
        self.post(reset=False)


__all__ = ['Mux']
