import asyncio
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from uworkflow.gallery.core.console import ConsoleInput, ConsoleOutput
from uworkflow.gallery.llm import ChatLogInput, ChatLogOutput, HuggingFace
from uworkflow.main import run

class ChatConsoleInput(ConsoleInput):
    async def process(self):
        chat_in.fetch()
        if chat_in.ep['out']:
            chat_in.post()
        await super().process()
        self._active = True


ci = ChatConsoleInput()
co = ConsoleOutput()
chatlog_path = Path('chatlog.jsonl')
chatlog_path.touch(exist_ok=True)
chat_in = ChatLogInput(str(chatlog_path), constant=False)
chat_out = ChatLogOutput(str(chatlog_path), mode='a')
llm = HuggingFace({
    'model': 'openai/gpt-oss-20b:cheapest',
    'url': 'https://router.huggingface.co/v1',
    'use_huggingface_hub': True
})

ci.link(llm, dest_ep='user')
chat_in.link(llm, dest_ep='hist_in')
llm.link(chat_out, my_ep='hist_out')
llm.link(co)

llm.debug = True
ci._active = True

async def main():
    await run()

try:
    asyncio.run(main())
except KeyboardInterrupt:
    print('user requested exit!')
except:
    raise
finally:
    print('done.')
