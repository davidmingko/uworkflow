import asyncio
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import uworkflow.gallery.core as core

ci = core.ConsoleInput()
co = core.ConsoleOutput()
llm = core.LLM({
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
