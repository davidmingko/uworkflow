from dataclasses import dataclass

from ...gallery.core import node as node_registry


@dataclass(frozen=True)
class Endpoint:
    name: str
    kind: str


@dataclass(frozen=True)
class WorkflowNode:
    node_id: object
    class_name: str
    instance_name: str
    rank: int
    inputs: tuple[Endpoint, ...]
    outputs: tuple[Endpoint, ...]
    unconnected: tuple[Endpoint, ...]


@dataclass(frozen=True)
class Connection:
    source_id: object
    source_endpoint: str
    destination_id: object
    destination_endpoint: str
    kind: str


@dataclass(frozen=True)
class WorkflowGraph:
    nodes: tuple[WorkflowNode, ...]
    connections: tuple[Connection, ...]


def snapshot_workflow() -> WorkflowGraph:
    if node_registry._ranks_dirty:
        node_registry.rank_nodes()

    ranked_nodes = tuple(node_registry._rank_order)
    registered_nodes = tuple(node_registry._all_nodes.values())
    if set(ranked_nodes) != set(registered_nodes):
        node_registry.rank_nodes()
        ranked_nodes = tuple(node_registry._rank_order)

    registered = set(ranked_nodes)
    incoming = {node: set() for node in ranked_nodes}
    outgoing = {node: set() for node in ranked_nodes}
    connections = []

    for source in ranked_nodes:
        for source_endpoint, destinations in source.conn.items():
            for destination, destination_endpoint in destinations:
                if destination not in registered:
                    raise ValueError(
                        f'Connection from {source} points to an unregistered node'
                    )
                source_kind = source._endpoint_type(source_endpoint)
                destination_kind = destination._endpoint_type(destination_endpoint)
                if source_kind is None or source_kind != destination_kind:
                    raise ValueError(
                        f'Invalid connection from {source}.{source_endpoint} to '
                        f'{destination}.{destination_endpoint}'
                    )
                outgoing[source].add(source_endpoint)
                incoming[destination].add(destination_endpoint)
                connections.append(Connection(
                    source_id=source.id,
                    source_endpoint=source_endpoint,
                    destination_id=destination.id,
                    destination_endpoint=destination_endpoint,
                    kind=source_kind,
                ))

    nodes = []
    for node in ranked_nodes:
        endpoints = [
            Endpoint(name, 'data')
            for name in node.ep
        ] + [
            Endpoint(name, 'control')
            for name in node.cep
        ]
        nodes.append(WorkflowNode(
            node_id=node.id,
            class_name=node.__class__.__name__,
            instance_name=getattr(node, 'name', repr(node)),
            rank=node.rank,
            inputs=tuple(endpoint for endpoint in endpoints if endpoint.name in incoming[node]),
            outputs=tuple(endpoint for endpoint in endpoints if endpoint.name in outgoing[node]),
            unconnected=tuple(
                endpoint
                for endpoint in endpoints
                if endpoint.name not in incoming[node] and endpoint.name not in outgoing[node]
            ),
        ))

    return WorkflowGraph(tuple(nodes), tuple(connections))
