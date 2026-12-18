import asyncio
import sys
from pathlib import Path

import discord

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from uworkflow.gallery.core import Chunker, Function
from uworkflow.gallery.core.console import ConsoleOutput
from uworkflow.gallery.discord.bot import DiscordBot
from uworkflow.gallery.llm import HuggingFace

bot = DiscordBot()
fn = Function(lambda x: x)
llm = HuggingFace({
    'model': 'openai/gpt-oss-20b:cheapest',
    'url': 'https://router.huggingface.co/v1',
    'use_huggingface_hub': True
})
chnk = Chunker()
co = ConsoleOutput()

bot.link(fn)
fn.link(llm, dest_ep='user')
llm.link(co, my_ep='debug')
llm.link(chnk)
chnk.link(bot)

llm.debug = True

async def greet(interaction: discord.Interaction, name: str, times: int = 1):
    await interaction.response.send_message(f"{name}!" * times)

async def main():
    bot.register_command("greet", "Say hello", greet)
    await bot.sync_commands()
    await bot.process()

try:
    asyncio.run(main())
except KeyboardInterrupt:
    print('user requested exit!')
except:
    raise
finally:
    print('done.')
