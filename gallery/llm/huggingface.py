import os

import huggingface_hub

from .llm import LLM


class HuggingFace(LLM):
    def __init__(self, config, preprocess_fn=lambda x: x, *, response_format=None, name=None):
        super().__init__(config, preprocess_fn, name=name)
        self.default_response_format = response_format

    async def _init_provider(self):
        provider = None
        if ':' in self.model:
            fields = self.model.split(':')
            self.model = fields[0]
            if fields[1] in ('fastest', 'cheapest', 'preferred'):
                self.model += ':' + fields[1]
            else:
                provider = fields[1]
        self.client_llm = huggingface_hub.InferenceClient(
            provider=provider,
            api_key=os.environ['HF_TOKEN'],
        )

    async def process(self):
        try:
            await super().process()
        except Exception as error:
            self._print_error_details(error)
            raise

    def _parse_response(self, response):
        if hasattr(response, '_raw_response'):
            raw_response = response._raw_response
            completion_info = {
                'raw_completion': raw_response,
                'tokens_used': raw_response.usage.total_tokens,
                'content': raw_response.choices[0].message.reasoning,
            }
            result = {
                'finish_reason': raw_response.choices[0].finish_reason,
                'content': response.data,
            }
        else:
            completion_info = {
                'raw_completion': response,
                'tokens_used': response.usage.total_tokens,
                'prompt_tokens': response.usage.prompt_tokens,
                'completion_tokens': response.usage.completion_tokens,
                'content': response.choices[0].message.reasoning,
            }
            result = {
                'finish_reason': response.choices[0].finish_reason,
                'content': response.choices[0].message.content,
            }
        return result, completion_info

    def _print_error_details(self, error):
        if isinstance(error, huggingface_hub.errors.BadRequestError):
            print('--- Hugging Face Error Details ---')
            print(f'Server Message: {error.server_message}')
            print(f'Request ID: {error.request_id}')
            if error.response is not None:
                print(f'HTTP Status Code: {error.response.status_code}')
                print(f'Raw Response Body: {error.response.text}')
