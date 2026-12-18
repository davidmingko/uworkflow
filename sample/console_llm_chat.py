import asyncio
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from uworkflow.gallery.core.console import ConsoleInput, ConsoleOutput
from uworkflow.gallery.llm import HuggingFace

ci = ConsoleInput()
co = ConsoleOutput()
llm = HuggingFace({
    'model': 'openai/gpt-oss-20b:cheapest',
    'url': 'https://router.huggingface.co/v1',
    'use_huggingface_hub': True
})

ci.link(llm, dest_ep='user')
llm.link(co)

llm.debug = True

async def main():
    while True:
        await ci.process()

try:
    asyncio.run(main())
except KeyboardInterrupt:
    print('user requested exit!')
except:
    raise
finally:
    print('done.')
