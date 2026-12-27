import asyncio
import json
from abc import ABC, abstractmethod
from collections import deque
from typing import Any

from ..core.node import Node

lock = asyncio.Lock()


def locked():
    return lock.locked()


class LLM(Node, ABC):
    def __init__(self, config, preprocess_fn=lambda x: x, name=None):
        super().__init__(name=name, endpoints=['system', 'hist_in', 'hist_out', 'user', 'response_format', 'out', 'debug'])
        self._init_config(config)
        asyncio.run(self._init_provider())
        self.preprocess_fn = preprocess_fn

    def _init_config(self, config):
        if isinstance(config, str):
            with open(config, 'r') as file:
                provider_config = json.loads(file.read())
                model_selector = provider_config.get('model_selector', 0)
                self.model = provider_config.get(model_selector)
                self.base_url = provider_config.get('base_url')
        elif isinstance(config, dict):
            self.model = config['model']
            self.base_url = config['url']
        else:
            raise TypeError(f'LLM config type {type(config)} not supported.')

    @abstractmethod
    async def _init_provider(self):
        raise NotImplementedError

    @abstractmethod
    def _parse_response(self, response):
        raise NotImplementedError

    async def process(self):
        system_messages = self._take_messages('system')
        history_batches = self._take_messages('hist_in')
        response_formats = self._take_messages('response_format')
        history = []
        for batch in history_batches:
            history.extend(batch if isinstance(batch, list) else [batch])
        if any(not isinstance(message, dict) for message in history):
            raise TypeError('LLM history entries must be dict objects')
        user_messages = self._take_messages('user')
        response_format = (
            response_formats[-1]
            if response_formats
            else getattr(self, 'default_response_format', None)
        )

        def squeeze(role, msgs: str|dict) -> list[dict]:
            content = list()
            for msg in msgs:
                if isinstance(msg, str):
                    content.append(msg)
                elif isinstance(msg, dict):
                    msg_content = msg.get('content')
                    if not msg_content:
                        raise TypeError(f'Missing "content" field in message: {msg}')
                    content.append(msg_content)
                else:
                    raise TypeError(f'Unsupported type {type(msg)} in message queue: {msg}')
            return [{ 'role': role, 'content': '\n'.join(content) }] if len(msgs) > 0 else []

        messages = self.preprocess_fn(
            squeeze('system', system_messages) +
            list(history) +
            squeeze('user', user_messages)
        )

        self.log('info', f'{self.name}: Contacting model', {'model': self.model})
        response_options: dict[str, Any] = {}
        if response_format is not None:
            response_options['response_format'] = response_format

        try:
            async with lock:
                response = self.client_llm.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    max_tokens=65536,
                    stream=False,
                    **response_options,
                )
        finally:
            self.log('info', f'{self.name}: LLM request complete', {'model': self.model})

        result, completion_info = self._parse_response(response)
        metadata_sources = [message for message in user_messages if isinstance(message, dict)]
        self.inherit_metadata([result], metadata_sources)
        self.ep['out'] = deque([result])
        self.ep['debug'] = deque([completion_info])
        history_output = []
        for message in user_messages:
            content = message if isinstance(message, str) else message['content']
            history_output.append({'role': 'user', 'content': content})
        history_output.append({'role': 'assistant', 'content': result['content']})
        self.ep['hist_out'] = deque(history_output)
        await super().process()
