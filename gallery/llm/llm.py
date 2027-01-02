import asyncio
import json
import re
from abc import ABC, abstractmethod
from collections import deque
from typing import Any

from ..core.node import Node

lock = asyncio.Lock()
_USER_DELIMITER = re.compile(r'(\\)?\[\[(/?)(model-only|history-only)\]\]')


def locked():
    return lock.locked()


def _filter_user_content(content: str) -> tuple[str, str]:
    model_parts = []
    history_parts = []
    target = None
    position = 0

    def append(text: str):
        if target != 'history-only':
            model_parts.append(text)
        if target != 'model-only':
            history_parts.append(text)

    for match in _USER_DELIMITER.finditer(content):
        append(content[position:match.start()])
        escaped, closing, name = match.groups()
        if escaped:
            append(match.group()[1:])
        elif closing:
            if target != name:
                raise ValueError(f'Unexpected closing user delimiter [[/{name}]]')
            target = None
        else:
            if target is not None:
                raise ValueError(f'Nested user delimiter [[{name}]] is not supported')
            target = name
        position = match.end()

    if target is not None:
        raise ValueError(f'Unclosed user delimiter [[{target}]]')
    append(content[position:])
    return ''.join(model_parts), ''.join(history_parts)


class LLM(Node, ABC):
    def __init__(self, config, preprocess_fn=lambda x: x, name=None, response_repair=None):
        super().__init__(name=name, endpoints=['system', 'hist_in', 'hist_out', 'user', 'response_format', 'out', 'debug'])
        self._init_config(config)
        asyncio.run(self._init_provider())
        self.preprocess_fn = preprocess_fn
        self.response_repair = response_repair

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
        model_user_messages = []
        history_user_messages = []
        for message in user_messages:
            if isinstance(message, str):
                content = message
            elif isinstance(message, dict):
                content = message.get('content')
                if not content:
                    raise TypeError(f'Missing "content" field in message: {message}')
                if not isinstance(content, str):
                    raise TypeError('User message content must be a string')
            else:
                raise TypeError(f'Unsupported type {type(message)} in message queue: {message}')
            model_content, history_content = _filter_user_content(content)
            if model_content.strip() or model_content == content:
                model_user_messages.append(model_content)
            if history_content.strip() or history_content == content:
                history_user_messages.append(history_content)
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

        _system_messages = squeeze('system', system_messages)
        _model_user_messages = squeeze('user', model_user_messages)

        messages = self.preprocess_fn(
            _system_messages +
            list(history) +
            _model_user_messages
        )

        self.log('info', f'Contacting model',
                 {'model': self.model, 'system': _system_messages, 'user': _model_user_messages })
        response_options: dict[str, Any] = {}
        if response_format is not None:
            response_options['response_format'] = response_format

        async def complete(request_messages):
            async with lock:
                response = await asyncio.to_thread(
                    self.client_llm.chat.completions.create,
                    model=self.model,
                    messages=request_messages,
                    max_tokens=65536,
                    stream=False,
                    **response_options,
                )
            return self._parse_response(response)

        result, completion_info = await complete(messages)
        self.log('info', f'request complete',
                 {'model': self.model, 'result': result, 'completion_info': completion_info})
        metadata_sources = [message for message in user_messages if isinstance(message, dict)]
        self.inherit_metadata([result], metadata_sources)
        if self.response_repair is not None:
            result = await self.response_repair(self, result, messages, complete)

        self.inherit_metadata([result], metadata_sources)
        self.ep['out'] = deque([result])
        self.ep['debug'] = deque([completion_info])
        history_output = []
        for content in history_user_messages:
            history_output.append({'role': 'user', 'content': content})
        history_output.append({'role': 'assistant', 'content': result['content']})
        self.ep['hist_out'] = deque(history_output)
        await super().process()
