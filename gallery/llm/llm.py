import asyncio
import json
from abc import ABC, abstractmethod
from collections import deque

from ..core.node import Node

lock = asyncio.Lock()


def locked():
    return lock.locked()


class LLM(Node, ABC):
    def __init__(self, config, preprocess_fn=lambda x: x):
        super().__init__(endpoints=['system', 'history', 'user', 'response_format'])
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
        system_messages = self.ep.pop('system', list())
        history = self.ep.pop('history', list())
        user_messages = self.ep.pop('user', list())
        response_format = self.ep.get('response_format', list())
        if not response_format:
            response_format = { 'type': 'text' }

        def squeeze(role, msgs):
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

        self.print(f'Contacting {self.model}...')

        try:
            async with lock:
                response = self.client_llm.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    response_format=response_format,
                    max_tokens=65536,
                    stream=False
                )
        finally:
            self.print('LLM request complete.')

        result, completion_info = self._parse_response(response)
        self.inherit_metadata([result], user_messages)
        self.ep['out'] = deque([result])
        self.ep['debug'] = deque([completion_info])
        await super().process()
