import asyncio
import inspect
import unittest
from unittest.mock import patch

from uworkflow.gallery.core import (
    Chunker, ConsoleInput, ConsoleOutput, Demux, Error, FileInput, FileOutput,
    Function, Image, JoinParallel, JoinSerial, JsonFileInput, JsonFileOutput,
    Mux, PromptInput, SchemaValidator, Select, Template, YamlFileInput,
    YamlFileOutput,
)
from uworkflow.gallery.core.context import ep
from uworkflow.gallery.core.input import Input
from uworkflow.gallery.core.node import Node, _all_nodes
from uworkflow.gallery.core.output import Output
from uworkflow.gallery.discord.bot import DiscordChannelInput, DiscordChannelOutput
from uworkflow.gallery.llm import ChatLogInput, ChatLogOutput, HuggingFace, OpenAI
from uworkflow.gallery.postgresql.database import PostgreSQLInput, PostgreSQLOutput
from uworkflow.gallery.sqlite import SQLiteInput, SQLiteOutput, close_connections


class NodeNameTests(unittest.TestCase):
    def test_explicit_and_default_names_across_node_families(self):
        async def init_provider(node):
            pass

        model = {'model': 'example', 'url': 'https://example.invalid'}
        factories = [
            (Node, lambda **kw: Node(**kw)),
            (ep, lambda **kw: ep(**kw)),
            (Input, lambda **kw: Input(**kw)),
            (PromptInput, lambda **kw: PromptInput(**kw)),
            (ConsoleInput, lambda **kw: ConsoleInput(**kw)),
            (Output, lambda **kw: Output(**kw)),
            (ConsoleOutput, lambda **kw: ConsoleOutput(str, **kw)),
            (FileInput, lambda **kw: FileInput('unused', False, **kw)),
            (FileOutput, lambda **kw: FileOutput('unused', **kw)),
            (JsonFileInput, lambda **kw: JsonFileInput('unused', False, **kw)),
            (JsonFileOutput, lambda **kw: JsonFileOutput('unused', 'a', **kw)),
            (YamlFileInput, lambda **kw: YamlFileInput('unused', False, **kw)),
            (YamlFileOutput, lambda **kw: YamlFileOutput('unused', {}, **kw)),
            (ChatLogInput, lambda **kw: ChatLogInput('unused', False, **kw)),
            (ChatLogOutput, lambda **kw: ChatLogOutput('unused', 'a', **kw)),
            (Function, lambda **kw: Function(lambda x: x, **kw)),
            (Image, lambda **kw: Image(**kw)),
            (Select, lambda **kw: Select(lambda *_: [], **kw)),
            (Template, lambda **kw: Template(**kw)),
            (Chunker, lambda **kw: Chunker(100, **kw)),
            (SchemaValidator, lambda **kw: SchemaValidator(**kw)),
            (Error, lambda **kw: Error(**kw)),
            (Mux, lambda **kw: Mux(('A', 'B'), **kw)),
            (Demux, lambda **kw: Demux(('A', 'B'), **kw)),
            (JoinParallel, lambda **kw: JoinParallel(('A', 'B'), **kw)),
            (JoinSerial, lambda **kw: JoinSerial(**kw)),
            (SQLiteInput, lambda **kw: SQLiteInput('items', ':memory:', **kw)),
            (SQLiteOutput, lambda **kw: SQLiteOutput('items', ':memory:', **kw)),
            (PostgreSQLInput, lambda **kw: PostgreSQLInput('items', 'mock', **kw)),
            (PostgreSQLOutput, lambda **kw: PostgreSQLOutput('items', 'mock', **kw)),
            (HuggingFace, lambda **kw: HuggingFace(model, **kw)),
            (OpenAI, lambda **kw: OpenAI(model, **kw)),
            (DiscordChannelInput, lambda **kw: DiscordChannelInput(**kw)),
            (DiscordChannelOutput, lambda **kw: DiscordChannelOutput(**kw)),
        ]
        original_nodes = set(_all_nodes)
        try:
            with (
                patch('uworkflow.gallery.postgresql.database._resolve_dsn', return_value='mock'),
                patch('uworkflow.gallery.postgresql.database._PostgreSQLNode._ensure_table'),
                patch.object(HuggingFace, '_init_provider', init_provider),
                patch.object(OpenAI, '_init_provider', init_provider),
            ):
                for cls, factory in factories:
                    with self.subTest(cls=cls.__name__):
                        self.assertIsNone(inspect.signature(cls).parameters['name'].default)
                        explicit = factory(name='custom-name')
                        self.assertEqual(explicit.name, 'custom-name')
                        default = factory()
                        self.assertTrue(default.name.startswith(f'{cls.__name__}:'))
                        if isinstance(explicit, DiscordChannelInput):
                            asyncio.run(explicit.close())
                            asyncio.run(default.close())
        finally:
            for node_id in set(_all_nodes) - original_nodes:
                _all_nodes.pop(node_id, None)
            close_connections()


if __name__ == '__main__':
    unittest.main()
