import asyncio
import sys
from pathlib import Path

import discord

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from uworkflow.gallery.core import Chunker, Function
from uworkflow.gallery.core.console import ConsoleOutput
from uworkflow.gallery.core.node import Node
from uworkflow.gallery.discord.bot import DiscordBot
from uworkflow.gallery.llm import ChatLogInput, ChatLogOutput, HuggingFace
from uworkflow.main import tick


class DiscordChannelOutput(Node):
    def __init__(self):
        super().__init__(endpoints=['in'])

    async def process(self):
        for entry in self._take_messages('in'):
            channel = entry.get('metadata', {}).get('discord', {}).get('channel')
            if channel is None:
                raise ValueError('Discord response is missing its channel metadata')
            await channel.send(entry['content'])


class ChatDiscordBot(DiscordBot):
    async def on_message(self, message):
        if message.author == self.user:
            return

        async with message_lock:
            channel_log = Path('chatlogs') / f'{message.channel.id}.jsonl'
            channel_log.parent.mkdir(parents=True, exist_ok=True)
            channel_log.touch(exist_ok=True)
            chat_in.filename = str(channel_log)
            chat_out.filename = str(channel_log)
            chat_in.fetch()
            chat_in.post()
            await super().on_message(message)
            await tick()


message_lock = asyncio.Lock()
bot = ChatDiscordBot()
fn = Function(lambda x: x)
llm = HuggingFace({
    'model': 'openai/gpt-oss-20b:cheapest',
    'url': 'https://router.huggingface.co/v1',
    'use_huggingface_hub': True
})
chnk = Chunker()
co = ConsoleOutput()
chat_in = ChatLogInput('chatlogs/unassigned.jsonl', constant=False)
chat_in.properties['constant'] = True
chat_out = ChatLogOutput('chatlogs/unassigned.jsonl', mode='a')
channel_out = DiscordChannelOutput()

bot.link(fn)
fn.link(llm, dest_ep='user')
llm.link(co, my_ep='debug')
llm.link(chnk)
llm.link(chat_out, my_ep='hist_out')
chat_in.link(llm, dest_ep='hist_in')
chnk.link(channel_out)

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
