import asyncio
import sys
from pathlib import Path

import discord

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import uworkflow.gallery.core as core
from uworkflow.gallery.discord.bot import DiscordBot

bot = DiscordBot()
ci = core.ConsoleInput()
fn = core.Function(lambda x: x)
llm = core.LLM({
    'model': 'openai/gpt-oss-20b:cheapest',
    'url': 'https://router.huggingface.co/v1',
    'use_huggingface_hub': True
})
chnk = core.Chunker()
co = core.ConsoleOutput()

bot.link(fn)
ci.link(fn)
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
