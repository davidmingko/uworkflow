import discord
from discord import app_commands
import os
import sys
import traceback
from collections.abc import Callable
from discord.ext import commands
from ..core import PromptInput, Node

def traceback_str(error=None) -> str:
    exc_type, exc_value, exc_traceback = sys.exc_info()
    
    # Fallback to the wrapper's built-in traceback if sys.exc_info evaluates to None
    if not exc_traceback and error:
        exc_type = type(error)
        exc_value = error
        exc_traceback = error.__traceback__
        
    # 2. Format the exception using the raw system elements
    trace_list = traceback.format_exception(exc_type, exc_value, exc_traceback)
    return "".join(trace_list)

class DiscordChannelInput(commands.Bot, PromptInput):
    def __init__(self, cogs: list[str] = []):
        print(f"discord_bot.py: discord v{discord.__version__}")
        intents = discord.Intents.default()
        intents.message_content = True
        intents.typing = True
        commands.Bot.__init__(self, command_prefix='!', intents=intents)
        Node.__init__(self, endpoints=['out'])
        self.my_cogs = cogs
        self.started = False
        self._registered_commands: list[app_commands.Command] = []
        self._registered_events: dict[str, Callable] = {}
        self._pending_commands: list[tuple[str, str, Callable, bool]] = []

    # ------------------------------------------------------------------ #
    #  Slash-command registration
    # ------------------------------------------------------------------ #

    def register_command(
        self,
        name: str,
        description: str,
        callback: Callable,
        *,
        default_permission: bool = True,
    ) -> None:
        """Register a new slash command at runtime.

        Works both before and after the bot is ready. Commands registered
        before the bot is ready are queued and applied automatically when
        the bot calls ``on_ready``.

        Parameters
        ----------
        name : str
            The command name (e.g. ``"my_command"``).
        description : str
            A short description shown in the Discord UI.
        callback : Callable[[Interaction, *], Awaitable[Any]]
            An async function that receives a ``discord.Interaction`` as its
            first positional argument, followed by any keyword arguments that
            match the parameter names declared on the callback itself.
            Parameters are automatically exposed as slash-command arguments.
        default_permission : bool, optional
            Whether the command should be available to all users by default.
            Defaults to ``True``.

        Example
        -------
        .. code-block:: python

            async def greet(interaction: discord.Interaction, name: str, times: int = 1):
                await interaction.response.send_message(f"{name}!" * times)

            bot.register_command("greet", "Say hello", greet)
        """
        cmd = app_commands.Command(
            name=name,
            callback=callback,
            description=description,
            parent=None,
        )
        # Set default permissions after creation to avoid TypeError
        # Convert bool to a Permissions object or None
        if default_permission:
            cmd.default_permissions = None  # Default: available to everyone
        else:
            cmd.default_permissions = app_commands.Permissions(0)  # No one can use by default
        self._registered_commands.append(cmd)

        if self.tree is not None:
            self.tree.add_command(cmd)
        else:
            self._pending_commands.append((name, description, callback, default_permission))

    def command(
        self,
        name: str,
        description: str = "",
        *,
        default_permission: bool = True,
    ):
        """Decorator to register a slash command at runtime.

        Parameters
        ----------
        name : str
            The command name.
        description : str
            A short description shown in the Discord UI.
        default_permission : bool, optional
            Whether the command should be available to all users by default.
            Defaults to ``True``.

        Example
        -------
        .. code-block:: python

            @bot.command("roll", "Roll a dice")
            async def roll_cmd(interaction: discord.Interaction, sides: int = 6):
                import random
                await interaction.response.send_message(f"Rolled {random.randint(1, sides)}")
        """
        def decorator(func: Callable) -> Callable:
            self.register_command(name, description, func, default_permission=default_permission)
            return func
        return decorator

    def remove_command(self, name: str) -> bool:
        """Remove a previously registered slash command.

        Parameters
        ----------
        name : str
            The command name to remove.

        Returns
        -------
        bool
            ``True`` if the command was found and removed, ``False`` otherwise.
        """
        for i, cmd in enumerate(self._registered_commands):
            if cmd.name == name:
                self._registered_commands.pop(i)
                if self.tree is not None:
                    self.tree.remove_command(name)
                return True
        return False

    # ------------------------------------------------------------------ #
    #  Event registration
    # ------------------------------------------------------------------ #

    def register_event(self, event_name: str, callback: Callable) -> None:
        """Register a Discord event listener at runtime.

        Parameters
        ----------
        event_name : str
            The Discord event name (e.g. ``"on_message"`` or ``"on_ready"``).
        callback : Callable
            An async function that will be called when the event fires.

        Example
        -------
        .. code-block:: python

            async def on_custom_event(bot, message):
                print(f"Custom event: {message.content}")

            bot.register_event("on_custom_event", on_custom_event)
        """
        if event_name not in self._registered_events:
            self._registered_events[event_name] = []
        self._registered_events[event_name].append(callback)

        # Attach the listener to this Bot instance so the discord.py event
        # dispatcher picks it up.
        self.add_listener(callback, event_name)

    def event(self, event_name: str):
        """Decorator to register a Discord event listener at runtime.

        Parameters
        ----------
        event_name : str
            The Discord event name (e.g. ``"on_message"`` or ``"on_ready"``).

        Example
        -------
        .. code-block:: python

            @bot.event("on_custom_event")
            async def on_custom_event(bot, message):
                print(f"Custom event: {message.content}")
        """
        def decorator(func: Callable) -> Callable:
            self.register_event(event_name, func)
            return func
        return decorator

    # ------------------------------------------------------------------ #
    #  Sync helper
    # ------------------------------------------------------------------ #

    async def sync_commands(self) -> None:
        """Sync all registered commands with Discord if the bot is ready.

        This method is safe to call before the bot has connected to Discord.
        If the application ID is not yet set (i.e., the bot has not received
        ``on_ready``), the call will be a no‑op and the sync will happen in
        :meth:`on_ready` instead.
        """
        if self.tree is None or getattr(self.tree, "application_id", None) is None:
            # Bot is not ready yet; defer syncing until on_ready.
            return
        await self.tree.sync()

    async def start(self, cogs=[], token=None):
        if token is None:
            token = os.getenv('DISCORD_TOKEN')
            if token is None:
                raise SystemError('Please specify DISCORD_TOKEN')
        for cog in cogs:
            await commands.Bot.load_extension(self, cog)
        self.started = True
        await commands.Bot.start(self, token)

    async def on_ready(self):
        print(f"Logged in as {self.user}")
        # Apply any commands that were registered before the bot was ready
        if self._pending_commands:
            for name, description, callback, default_permission in self._pending_commands:
                cmd = app_commands.Command(
                    name=name,
                    callback=callback,
                    description=description,
                    parent=None,
                )
                # Set default permissions after creation
                # Convert bool to a Permissions object or None
                if default_permission:
                    cmd.default_permissions = None  # Default: available to everyone
                else:
                    cmd.default_permissions = app_commands.Permissions(0)  # No one can use by default
                self._registered_commands.append(cmd)
                self.tree.add_command(cmd)
            self._pending_commands.clear()
        try:
            synced = await self.tree.sync()
            self.print(f"Successfully synced {len(synced)} command(s)")
        except Exception as e:
            print(f"Failed to sync commands: {e}")

    async def on_error(self, event, *args, **kwargs):
        with open('err.log', 'a') as f:
            s = f'Unhandled message error: event={event}, args={args[0]}\n'
            print(s)
            f.write(s)
        raise

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError):
        embed = discord.Embed(title="Error")
        if isinstance(error, commands.CommandInvokeError):
            error = error.original
        else:
            error_data = traceback_str(error)
            embed.description = f"Unknown error\n```py\n{error_data[:1000]}\n```"
        await ctx.send(embed=embed)

    async def process(self):
        if not self.started:
            await self.start(self.my_cogs)

    async def on_message(self, message):
        if message.author == self.user:
            return

        data = {
            'metadata': {
                'discord': {
                    'author'  : message.author,
                    'guild'   : message.guild,
                    'channel' : message.channel,
                    'category': message.channel.category,
                },
            },
            'content': message.content,
        }
        self.print(data)
        await super().process(data)


class DiscordChannelOutput(Node):
    def __init__(self):
        super().__init__(endpoints=['in'])

    async def process(self):
        for entry in self._take_messages('in'):
            if not isinstance(entry, dict):
                raise TypeError(f'Discord output content must be a dict, got {type(entry).__name__}')
            channel = entry.get('metadata', {}).get('discord', {}).get('channel')
            if channel is None:
                raise ValueError('Discord response is missing its channel metadata')
            await channel.send(entry['content'])
