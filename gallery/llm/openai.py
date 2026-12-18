import os

from openai import OpenAI as OpenAIClient

from .llm import LLM


class OpenAI(LLM):
    async def _init_provider(self):
        self.client_llm = OpenAIClient(
            base_url=self.base_url,
            api_key=os.environ['OPENAI_TOKEN'],
        )

    def _parse_response(self, response):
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
