import os

import huggingface_hub

from .llm import LLM


class HuggingFace(LLM):
    def __init__(self, config, preprocess_fn=lambda x: x, *, response_format=None, name=None,
                 response_repair=None):
        super().__init__(config, preprocess_fn, name=name, response_repair=response_repair)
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
            details = {}
            if isinstance(error, huggingface_hub.errors.BadRequestError):
                details.update(server_message=error.server_message, request_id=error.request_id)
                if error.response is not None:
                    details.update(status_code=error.response.status_code, response_body=error.response.text)
            self.log_exception(f'{self.name}: Hugging Face request failed', error, details)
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
