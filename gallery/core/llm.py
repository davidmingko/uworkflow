import asyncio
import huggingface_hub
import json
import os
from openai import OpenAI
from collections import deque
from .node import Node

lock = asyncio.Lock()

def locked():
    return lock.locked()

class LLM(Node):
    def __init__(self, config, preprocess_fn=lambda x: x):
        super().__init__(endpoints=['system','history','user','response_format'])
        self._init_config(config)
        coro = self._init_huggingface if self.use_huggingface_hub else self._init_openai
        asyncio.run(coro())
        self.preprocess_fn = preprocess_fn

    def _init_config(self, config):
        if isinstance(config, str): # config file
            with open(config, 'r') as file:
                provider_config = json.loads(file.read())
                model_selector = provider_config.get('model_selector',0)
                self.model = provider_config.get(model_selector)
                self.base_url = provider_config.get('base_url')
                self.use_huggingface_hub = provider_config.get('use_huggingface_hub')
        elif isinstance(config, dict):
                self.model = config['model']
                self.base_url = config['url']
                self.use_huggingface_hub = config.get('use_huggingface_hub',False)
        else:
             raise TypeError(f'LLM config type {type(config)} not supported.')

    async def _init_openai(self):
        self.client_llm = OpenAI(
            base_url=self.base_url,
            api_key=os.environ["HF_TOKEN"],
        )

    async def _init_huggingface(self):
        # Discern between model ID, provider and selection policy
        provider = None
        if ':' in self.model:
            fields = self.model.split(':')
            self.model = fields[0]
            if fields[1] in ('fastest','cheapest','preferred'):
                self.model += ':' + fields[1]
                provider = None
            else:
                provider = fields[1]

        self.client_llm = huggingface_hub.InferenceClient(
            provider=provider,
            api_key=os.environ["HF_TOKEN"],
        )

    async def process(self):
        system_messages = self.ep.pop('system',  list())
        history         = self.ep.pop('history', list())
        user_messages   = self.ep.pop('user',    list())
        response_format = self.ep.get('response_format', list())
        if not response_format:
            response_format = { "type": "text" }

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
            return [ { 'role': role, 'content': '\n'.join(content) } ] if len(msgs) > 0 else []

        messages = self.preprocess_fn(squeeze('system', system_messages) +
                                      list(history) +
                                      squeeze('user', user_messages))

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
        except Exception as e:
            if e is huggingface_hub.errors.BadRequestError:
                print("--- Hugging Face Error Details ---")
                print(f"Server Message: {e.server_message}") 
                print(f"Request ID: {e.request_id}") 
                if e.response is not None:
                    print(f"HTTP Status Code: {e.response.status_code}")
                    print(f"Raw Response Body: {e.response.text}")
            raise e
        finally:
            self.print(f'LLM request complete.')

        result = dict()
        self.inherit_metadata([ result ], user_messages)

        if hasattr(response,'_raw_response'):
            # JSON schema endpoint supported
            completion_info = {
                'raw_completion': response._raw_response,
                'tokens_used': response._raw_response.usage.total_tokens,
                'content': response._raw_response.choices[0].message.reasoning,
            }
            result['finish_reason'] = response._raw_response.choices[0].finish_reason
            result['content'] = response.data
        else:
            # JSON schema endpoint NOT supported
            completion_info = {
                'raw_completion': response,
                'tokens_used': response.usage.total_tokens,
                'prompt_tokens': response.usage.prompt_tokens,
                'completion_tokens': response.usage.completion_tokens,
                #'total_time': response.usage.total_time,
                'content': response.choices[0].message.reasoning,
            }
            result['finish_reason'] = response.choices[0].finish_reason
            result['content'] = response.choices[0].message.content

        self.ep['out']   = deque([ result ])
        self.ep['debug'] = deque([ completion_info ])
        await super().process()
