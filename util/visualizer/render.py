import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .graph import Connection, Endpoint, WorkflowGraph, WorkflowNode, snapshot_workflow


BACKGROUND = '#101722'
BOX_FILL = '#192535'
BOX_BORDER = '#60758c'
TEXT = '#edf4fc'
MUTED_TEXT = '#9bb0c5'
DATA_COLOR = '#56b4e9'
CONTROL_COLOR = '#f4b860'

MARGIN = 36
COLUMN_GAP = 170
NODE_GAP = 34
HEADER_HEIGHT = 58
PORT_ROW_HEIGHT = 25
WIRE_LANE_HEIGHT = 14


@dataclass
class _NodeBox:
    node: WorkflowNode
    width: int
    height: int
    other_lines: tuple[str, ...]
    x: int = 0
    y: int = 0

    def input_y(self, endpoint_name: str) -> int:
        index = next(i for i, endpoint in enumerate(self.node.inputs) if endpoint.name == endpoint_name)
        return self.y + HEADER_HEIGHT + 10 + index * PORT_ROW_HEIGHT

    def output_y(self, endpoint_name: str) -> int:
        index = next(i for i, endpoint in enumerate(self.node.outputs) if endpoint.name == endpoint_name)
        return self.y + HEADER_HEIGHT + 10 + index * PORT_ROW_HEIGHT


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _text_width(text: str, font) -> int:
    left, _, right, _ = font.getbbox(text)
    return right - left


def _wrap_text(text: str, font, max_width: int) -> tuple[str, ...]:
    lines = []
    current = ''
    for word in text.split():
        candidate = f'{current} {word}'.strip()
        if _text_width(candidate, font) <= max_width:
            current = candidate
            continue

        if current:
            lines.append(current)
            current = ''
        while word and _text_width(word, font) > max_width:
            part = ''
            for character in word:
                if part and _text_width(part + character, font) > max_width:
                    break
                part += character
            lines.append(part)
            word = word[len(part):]
        current = word

    if current:
        lines.append(current)
    return tuple(lines)


def _endpoint_label(endpoint: Endpoint) -> str:
    marker = 'D' if endpoint.kind == 'data' else 'C'
    return f'{marker}: {endpoint.name}'


def _endpoint_color(kind: str) -> str:
    return DATA_COLOR if kind == 'data' else CONTROL_COLOR


def _make_box(node: WorkflowNode, body_font, header_font) -> _NodeBox:
    input_labels = [_endpoint_label(endpoint) for endpoint in node.inputs]
    output_labels = [_endpoint_label(endpoint) for endpoint in node.outputs]
    header_width = max(
        _text_width(f'CLASS: {node.class_name}', header_font),
        _text_width(f'INSTANCE: {node.instance_name}', body_font),
    )
    row_count = max(len(input_labels), len(output_labels), 1)
    paired_width = max(
        (
            ( _text_width(input_labels[index], body_font) if index < len(input_labels) else 0)
            + (_text_width(output_labels[index], body_font) if index < len(output_labels) else 0)
            + 44
            for index in range(row_count)
        ),
        default=0,
    )
    width = max(300, header_width + 24, paired_width)

    if node.unconnected:
        other_text = 'Other endpoints: ' + ', '.join(
            _endpoint_label(endpoint) for endpoint in node.unconnected
        )
        other_lines = _wrap_text(other_text, body_font, width - 24)
    else:
        other_lines = ()
    other_height = 10 + len(other_lines) * 18 if other_lines else 0
    height = 14 + HEADER_HEIGHT + row_count * PORT_ROW_HEIGHT + other_height + 12
    return _NodeBox(node, width, height, other_lines)


def _draw_segment(draw, start, end, color: str, dashed: bool) -> None:
    x1, y1 = start
    x2, y2 = end
    if not dashed:
        draw.line((start, end), fill=color, width=2)
        return

    length = math.hypot(x2 - x1, y2 - y1)
    if length == 0:
        return
    unit_x = (x2 - x1) / length
    unit_y = (y2 - y1) / length
    position = 0.0
    while position < length:
        dash_end = min(position + 7, length)
        draw.line(
            (
                (round(x1 + unit_x * position), round(y1 + unit_y * position)),
                (round(x1 + unit_x * dash_end), round(y1 + unit_y * dash_end)),
            ),
            fill=color,
            width=2,
        )
        position += 12


def _draw_connection(draw, edge: Connection, boxes: dict[object, _NodeBox], lane_y: int | None) -> None:
    source = boxes[edge.source_id]
    destination = boxes[edge.destination_id]
    source_x = source.x + source.width
    source_y = source.output_y(edge.source_endpoint)
    destination_x = destination.x
    destination_y = destination.input_y(edge.destination_endpoint)
    color = _endpoint_color(edge.kind)

    if lane_y is None:
        middle_x = (source_x + destination_x) // 2
        points = [
            (source_x, source_y),
            (middle_x, source_y),
            (middle_x, destination_y),
            (destination_x - 8, destination_y),
        ]
    else:
        points = [
            (source_x, source_y),
            (source_x + 18, source_y),
            (source_x + 18, lane_y),
            (destination_x - 18, lane_y),
            (destination_x - 18, destination_y),
            (destination_x - 8, destination_y),
        ]

    for start, end in zip(points, points[1:]):
        _draw_segment(draw, start, end, color, edge.kind == 'control')
    draw.polygon(
        (
            (destination_x - 5, destination_y),
            (destination_x - 13, destination_y - 5),
            (destination_x - 13, destination_y + 5),
        ),
        fill=color,
    )


def _draw_box(draw, box: _NodeBox, body_font, header_font) -> None:
    x, y, width, height = box.x, box.y, box.width, box.height
    draw.rounded_rectangle(
        (x, y, x + width, y + height),
        radius=9,
        fill=BOX_FILL,
        outline=BOX_BORDER,
        width=2,
    )
    draw.text((x + 12, y + 9), f'CLASS: {box.node.class_name}', font=header_font, fill=TEXT)
    draw.text((x + 12, y + 33), f'INSTANCE: {box.node.instance_name}', font=body_font, fill=MUTED_TEXT)
    draw.line((x + 1, y + HEADER_HEIGHT, x + width - 1, y + HEADER_HEIGHT), fill=BOX_BORDER, width=1)

    for endpoint in box.node.inputs:
        center_y = box.input_y(endpoint.name)
        label = _endpoint_label(endpoint)
        draw.text((x + 13, center_y - 6), label, font=body_font, fill=TEXT)
        color = _endpoint_color(endpoint.kind)
        draw.ellipse((x - 4, center_y - 4, x + 4, center_y + 4), fill=color)

    for endpoint in box.node.outputs:
        center_y = box.output_y(endpoint.name)
        label = _endpoint_label(endpoint)
        draw.text(
            (x + width - 13 - _text_width(label, body_font), center_y - 6),
            label,
            font=body_font,
            fill=TEXT,
        )
        color = _endpoint_color(endpoint.kind)
        draw.ellipse(
            (x + width - 4, center_y - 4, x + width + 4, center_y + 4),
            fill=color,
        )

    if box.other_lines:
        start_y = y + HEADER_HEIGHT + max(len(box.node.inputs), len(box.node.outputs), 1) * PORT_ROW_HEIGHT + 8
        for line_index, line in enumerate(box.other_lines):
            draw.text((x + 12, start_y + line_index * 18), line, font=body_font, fill=MUTED_TEXT)


def render_workflow_png(output_path: str | Path) -> Path:
    output_path = Path(output_path)
    if output_path.suffix.lower() != '.png':
        raise ValueError('Workflow image path must have a .png extension')

    graph: WorkflowGraph = snapshot_workflow()
    body_font = _font(14)
    header_font = _font(16)
    if not graph.nodes:
        image = Image.new('RGB', (640, 240), BACKGROUND)
        draw = ImageDraw.Draw(image)
        draw.text((36, 36), 'Workflow graph', font=header_font, fill=TEXT)
        draw.text((36, 90), 'No workflow nodes are registered.', font=body_font, fill=MUTED_TEXT)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(output_path, format='PNG')
        return output_path

    boxes = {
        node.node_id: _make_box(node, body_font, header_font)
        for node in graph.nodes
    }
    columns = {}
    for node in graph.nodes:
        columns.setdefault(node.rank, []).append(boxes[node.node_id])

    column_widths = {
        rank: max(box.width for box in rank_boxes)
        for rank, rank_boxes in columns.items()
    }
    column_x = {}
    current_x = MARGIN
    for rank in sorted(columns):
        column_x[rank] = current_x
        current_x += column_widths[rank] + COLUMN_GAP

    long_edges = [
        edge
        for edge in graph.connections
        if boxes[edge.destination_id].node.rank - boxes[edge.source_id].node.rank > 1
    ]
    title_height = 42
    nodes_top = title_height + 28 + len(long_edges) * WIRE_LANE_HEIGHT
    max_bottom = nodes_top
    for rank in sorted(columns):
        current_y = nodes_top
        for box in columns[rank]:
            box.x = column_x[rank]
            box.y = current_y
            current_y += box.height + NODE_GAP
        max_bottom = max(max_bottom, current_y - NODE_GAP)

    width = current_x - COLUMN_GAP + MARGIN
    height = max_bottom + 72
    image = Image.new('RGB', (max(width, 640), max(height, 240)), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.text((MARGIN, 12), 'Workflow graph', font=header_font, fill=TEXT)

    long_edge_lanes = {}
    for index, edge in enumerate(long_edges):
        long_edge_lanes[id(edge)] = title_height + 16 + index * WIRE_LANE_HEIGHT
    for edge in graph.connections:
        _draw_connection(draw, edge, boxes, long_edge_lanes.get(id(edge)))

    for box in boxes.values():
        _draw_box(draw, box, body_font, header_font)

    legend_y = height - 38
    draw.line((MARGIN, legend_y + 7, MARGIN + 30, legend_y + 7), fill=DATA_COLOR, width=2)
    draw.polygon(
        ((MARGIN + 30, legend_y + 7), (MARGIN + 22, legend_y + 2), (MARGIN + 22, legend_y + 12)),
        fill=DATA_COLOR,
    )
    draw.text((MARGIN + 38, legend_y), 'Data endpoint', font=body_font, fill=MUTED_TEXT)
    control_x = MARGIN + 150
    _draw_segment(draw, (control_x, legend_y + 7), (control_x + 30, legend_y + 7), CONTROL_COLOR, True)
    draw.text((control_x + 38, legend_y), 'Control endpoint', font=body_font, fill=MUTED_TEXT)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format='PNG')
    return output_path
