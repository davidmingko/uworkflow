import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from uworkflow.gallery.core.node import Node, _all_nodes
from uworkflow.gallery.core.template import Template
from uworkflow.gallery.llm.llm import LLM


class FakeLLM(LLM):
    async def _init_provider(self):
        self.create = Mock(return_value='response')
        self.client_llm = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=self.create)),
        )

    def _parse_response(self, response):
        return {'content': 'answer'}, {'content': response}


class UserFilterTests(unittest.TestCase):
    def setUp(self):
        self.previous_nodes = set(_all_nodes)
        self.llm = FakeLLM({'model': 'test', 'url': 'https://example.invalid'})
        self.llm.debug = False
        self.history = Node(endpoints=['in'])
        self.output = Node(endpoints=['in'])
        self.history.debug = self.output.debug = False
        self.llm.link(self.history, my_ep='hist_out')
        self.llm.link(self.output, my_ep='out')

    def tearDown(self):
        for node_id in set(_all_nodes) - self.previous_nodes:
            _all_nodes.pop(node_id, None)

    def test_filters_each_user_message_and_preserves_metadata(self):
        self.llm.inject('system', 'system text')
        self.llm.inject('hist_in', [{'role': 'assistant', 'content': 'previous'}])
        self.llm.inject('user', {
            'content': 'Start [[model-only]]private[[/model-only]] middle '
                       '[[history-only]]later[[/history-only]] end',
            'metadata': {'source': 'channel'},
        })
        self.llm.inject('user', 'Second [[model-only]]now[[/model-only]]')
        asyncio.run(self.llm.process())

        self.assertEqual(self.llm.create.call_args.kwargs['messages'], [
            {'role': 'system', 'content': 'system text'},
            {'role': 'assistant', 'content': 'previous'},
            {'role': 'user', 'content': 'Start private middle  end\nSecond now'},
        ])
        self.assertEqual(list(self.history.ep['in']), [
            {'role': 'user', 'content': 'Start  middle later end'},
            {'role': 'user', 'content': 'Second '},
            {'role': 'assistant', 'content': 'answer'},
        ])
        self.assertEqual(self.output.ep['in'][0]['metadata'], {'source': 'channel'})

    def test_only_sections_do_not_produce_empty_user_messages(self):
        self.llm.inject('user', '[[history-only]]later[[/history-only]]')
        self.llm.inject('user', '[[model-only]]now[[/model-only]]')
        self.llm.inject('user', '\n[[model-only]]also now[[/model-only]]\n')
        asyncio.run(self.llm.process())
        self.assertEqual(self.llm.create.call_args.kwargs['messages'], [
            {'role': 'user', 'content': 'now\n\nalso now\n'},
        ])
        self.assertEqual(list(self.history.ep['in']), [
            {'role': 'user', 'content': 'later'},
            {'role': 'assistant', 'content': 'answer'},
        ])

    def test_escaped_delimiters_are_literal_and_plain_input_is_unchanged(self):
        content = (r'\[[model-only]]literal\[[/model-only]] '
                   r'[[model-only]]one \[[history-only]] two[[/model-only]] '
                   r'[[unrecognized]]')
        self.llm.inject('user', content)
        self.llm.inject('user', {'content': 'plain text'})
        asyncio.run(self.llm.process())
        self.assertEqual(self.llm.create.call_args.kwargs['messages'], [{
            'role': 'user',
            'content': '[[model-only]]literal[[/model-only]] one [[history-only]] two '
                       '[[unrecognized]]\nplain text',
        }])
        self.assertEqual(list(self.history.ep['in']), [
            {'role': 'user', 'content': '[[model-only]]literal[[/model-only]]  [[unrecognized]]'},
            {'role': 'user', 'content': 'plain text'},
            {'role': 'assistant', 'content': 'answer'},
        ])

    def test_invalid_delimiters_fail_before_completion(self):
        for content in (
            '[[model-only]]unclosed',
            '[[/model-only]]',
            '[[model-only]]wrong[[/history-only]]',
            '[[model-only]]nested[[history-only]]text[[/history-only]][[/model-only]]',
        ):
            with self.subTest(content=content):
                self.llm.inject('user', content)
                with self.assertRaises(ValueError):
                    asyncio.run(self.llm.process())
        self.llm.create.assert_not_called()
        self.assertFalse(self.history.ep['in'])

    def test_sections_cannot_span_messages(self):
        self.llm.inject('user', '[[model-only]]first')
        self.llm.inject('user', 'second[[/model-only]]')
        with self.assertRaisesRegex(ValueError, 'Unclosed'):
            asyncio.run(self.llm.process())
        self.llm.create.assert_not_called()

    def test_preprocess_receives_filtered_messages(self):
        self.llm.preprocess_fn = Mock(side_effect=lambda messages: messages)
        self.llm.inject('user', 'visible[[history-only]]not sent[[/history-only]]')
        asyncio.run(self.llm.process())
        self.llm.preprocess_fn.assert_called_once_with([{'role': 'user', 'content': 'visible'}])

    def test_completion_does_not_block_the_event_loop(self):
        started = threading.Event()
        release = threading.Event()

        def complete(**kwargs):
            started.set()
            if not release.wait(5):
                raise TimeoutError('Completion was not released')
            return 'response'

        self.llm.create.side_effect = complete
        self.llm.inject('user', 'Act')

        async def run():
            task = asyncio.create_task(self.llm.process())
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                self.assertFalse(task.done())
            finally:
                release.set()
            await task

        asyncio.run(run())

    def test_template_variable_delimiters_are_filtered_after_rendering(self):
        template = Template()
        template.debug = False
        template.link(self.llm, dest_ep='user')
        template.inject('template', 'Action: {{ action }}')
        template.inject('vars', {
            'action': '{{ literal }} [[model-only]]temporary[[/model-only]] '
                      '[[history-only]]remember[[/history-only]]',
        })
        asyncio.run(template.process())
        asyncio.run(self.llm.process())
        self.assertEqual(self.llm.create.call_args.kwargs['messages'], [{
            'role': 'user', 'content': 'Action: {{ literal }} temporary ',
        }])
        self.assertEqual(list(self.history.ep['in'])[0], {
            'role': 'user', 'content': 'Action: {{ literal }}  remember',
        })


if __name__ == '__main__':
    unittest.main()
