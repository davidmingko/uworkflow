import asyncio
import discord
from discord import app_commands
import os
import sys
import traceback
import inspect
from collections.abc import Callable, Mapping
from typing import Any, Optional, Union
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
    """Route leading bot mentions to ``su``; consumers must authorize that endpoint."""

    def __init__(self, cogs: list[str] = [], name=None):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.typing = True
        commands.Bot.__init__(self, command_prefix='!', intents=intents)
        Node.__init__(self, name=name, endpoints=['out', 'cmd', 'su'])
        self.log('info', f'Discord client initialized', {'version': discord.__version__})
        self.my_cogs = cogs
        self.started = False
        self._start_task: asyncio.Task | None = None
        self._registered_commands: list[app_commands.Command] = []
        self._registered_events: dict[str, Callable] = {}
        self._pending_commands: list[tuple[str, str, Callable, bool]] = []

    # ------------------------------------------------------------------ #
    #  Slash-command registration
    # ------------------------------------------------------------------ #

    def register_command(
        self,
        name: Union[str, Mapping[str, Any]],
        description: Optional[str] = None,
        callback: Optional[Callable] = None,
        *,
        default_permission: bool = True,
    ) -> None:
        """Register a new slash command at runtime.

        Works both before and after the bot is ready. Commands registered
        before the bot is ready are queued and applied automatically when
        the bot calls ``on_ready``.

        Parameters
        ----------
        name : str or Mapping
            The command name (e.g. ``"my_command"``), or a definition mapping
            with ``name``, ``description``, and an ``arguments`` mapping.
        description : str, optional
            A short description shown in the Discord UI. Required when ``name``
            is a string.
        callback : Callable[[Interaction, *], Awaitable[Any]], optional
            An async function that receives a ``discord.Interaction`` as its
            first positional argument, followed by any keyword arguments that
            match the parameter names declared on the callback itself.
            Parameters are automatically exposed as slash-command arguments.
            If omitted, the command definition mapping can declare arguments;
            otherwise, the command has no arguments and its interaction data
            is posted to the ``cmd`` endpoint.
            The ``arguments`` mapping associates option names with definitions
            containing a ``type`` (``string``, ``integer``, ``number``, or
            ``boolean``), plus optional ``description``, ``required``, and
            ``default`` fields.
        default_permission : bool, optional
            Whether the command should be available to all users by default.
            Defaults to ``True``.

        Example
        -------
        .. code-block:: python

            async def greet(interaction: discord.Interaction, name: str, times: int = 1):
                await interaction.response.send_message(f"{name}!" * times)

            bot.register_command("greet", "Say hello", greet)
            bot.register_command({
                "name": "inspect",
                "description": "Pass command to the workflow",
                "arguments": {
                    "target": {"type": "string", "description": "What to inspect"},
                    "detail": {"type": "boolean", "default": False},
                },
            })
        """
        if isinstance(name, Mapping):
            if description is not None or callback is not None:
                raise TypeError('Pass a command definition mapping without description or callback')
            definition = name
            unknown_fields = set(definition) - {'name', 'description', 'arguments'}
            if unknown_fields:
                raise ValueError(f'Unknown command definition fields: {sorted(unknown_fields)}')
            name = definition.get('name')
            description = definition.get('description')
            arguments = definition.get('arguments', {})
            if not isinstance(name, str) or not name:
                raise ValueError('Command definitions require a non-empty name')
            if not isinstance(description, str) or not description:
                raise ValueError('Command definitions require a non-empty description')
            command_callback = self._command_input_callback(name, arguments)
        else:
            if not isinstance(name, str) or not name:
                raise ValueError('Command name must be a non-empty string')
            if not isinstance(description, str) or not description:
                raise ValueError('Command description must be a non-empty string')
            if callback is not None and not callable(callback):
                raise TypeError('Command callback must be callable or None')
            command_callback = (
                callback if callback is not None else self._command_input_callback(name)
            )

        cmd = app_commands.Command(
            name=name,
            callback=command_callback,
            description=description,
            parent=None,
        )
        # Set default permissions after creation to avoid TypeError
        # Convert bool to a Permissions object or None
        if default_permission:
            cmd.default_permissions = None  # Default: available to everyone
        else:
            cmd.default_permissions = discord.Permissions(0)  # No one can use by default
        self._registered_commands.append(cmd)

        if self.tree is not None:
            self.tree.add_command(cmd)
        else:
            self._pending_commands.append((name, description, command_callback, default_permission))

    def _command_input_callback(
        self,
        name: str,
        arguments: Optional[Mapping[str, Any]] = None,
    ) -> Callable:
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            raise TypeError('Command arguments must be a mapping')
        if len(arguments) > 25:
            raise ValueError('Discord slash commands support at most 25 arguments')

        argument_types = {
            'str': str,
            'string': str,
            'int': int,
            'integer': int,
            'float': float,
            'number': float,
            'bool': bool,
            'boolean': bool,
        }
        signature_parameters = [
            inspect.Parameter(
                'interaction',
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=discord.Interaction,
            )
        ]
        descriptions = {}
        for argument_name, definition in arguments.items():
            if not isinstance(argument_name, str) or not argument_name.isidentifier():
                raise ValueError(f'Invalid command argument name: {argument_name!r}')
            if argument_name == 'interaction':
                raise ValueError('"interaction" is reserved for the Discord interaction')
            if isinstance(definition, type):
                definition = {'type': definition}
            if not isinstance(definition, Mapping):
                raise TypeError(
                    f'Definition for command argument {argument_name!r} must be a mapping or type'
                )
            unknown_fields = set(definition) - {'type', 'description', 'required', 'default'}
            if unknown_fields:
                raise ValueError(
                    f'Unknown fields for command argument {argument_name!r}: '
                    f'{sorted(unknown_fields)}'
                )

            annotation = definition.get('type')
            if isinstance(annotation, str):
                annotation = argument_types.get(annotation.lower())
            if not isinstance(annotation, type):
                raise TypeError(
                    f'Command argument {argument_name!r} requires a supported type'
                )

            description = definition.get('description')
            if description is not None:
                if not isinstance(description, str):
                    raise TypeError(
                        f'Description for command argument {argument_name!r} must be a string'
                    )
                descriptions[argument_name] = description

            has_default = 'default' in definition
            required = definition.get('required', not has_default)
            if not isinstance(required, bool):
                raise TypeError(
                    f'Required flag for command argument {argument_name!r} must be a bool'
                )
            if required and has_default:
                raise ValueError(
                    f'Required command argument {argument_name!r} cannot have a default'
                )
            default = (
                definition['default']
                if has_default
                else None if not required else inspect.Parameter.empty
            )
            signature_parameters.append(
                inspect.Parameter(
                    argument_name,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    default=default,
                    annotation=annotation,
                )
            )

        async def callback(
            interaction: discord.Interaction,
            **command_arguments: Any,
        ) -> None:
            if not interaction.response.is_done():
                await interaction.response.defer()
            channel = interaction.channel
            data = self._build_input_data(
                author=interaction.user,
                guild=interaction.guild,
                channel=channel,
                content=f'/{name}',
                interaction=interaction,
            )
            data['command'] = {
                'name': name,
                'arguments': command_arguments,
            }
            self.log('info', f'Discord command received', data)
            self.inject('cmd', data)
            await Node.process(self)
            await self._after_command_input()

        interaction_parameter = signature_parameters[0]
        command_parameters = signature_parameters[1:]
        command_parameters.sort(key=lambda parameter: parameter.default is not inspect.Parameter.empty)
        setattr(
            callback,
            '__signature__',
            inspect.Signature([interaction_parameter, *command_parameters]),
        )
        if descriptions:
            setattr(callback, '__discord_app_commands_param_description__', descriptions)
        return callback

    async def _after_command_input(self):
        pass

    @staticmethod
    def _build_input_data(author, guild, channel, content, interaction=None) -> dict:
        discord_metadata = {
            'author': author,
            'guild': guild,
            'channel': channel,
            'category': getattr(channel, 'category', None),
        }
        if interaction is not None:
            discord_metadata['interaction'] = interaction
        return {
            'metadata': {
                'discord': discord_metadata,
            },
            'content': content,
        }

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
        self.log('info', f'Discord connected', {'user': self.user})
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
                    cmd.default_permissions = discord.Permissions(0)  # No one can use by default
                self._registered_commands.append(cmd)
                self.tree.add_command(cmd)
            self._pending_commands.clear()
        try:
            synced = await self.tree.sync()
            self.log('info', f'Discord commands synced', {'count': len(synced)})
        except Exception as e:
            self.log_exception(f'Failed to sync Discord commands', e)

    async def on_error(self, event, *args, **kwargs):
        self.log('error', f'Unhandled Discord event error', {
            'event': event, 'args': list(args), 'kwargs': kwargs,
            'traceback': traceback.format_exc(),
        })
        raise

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError):
        embed = discord.Embed(title="Error")
        if isinstance(error, commands.CommandInvokeError):
            error = error.original
        else:
            error_data = traceback_str(error)
            embed.description = f"Unknown error\n```py\n{error_data[:1000]}\n```"
        self.log_exception(f'Discord command failed', error)
        await ctx.send(embed=embed)

    async def process(self):
        if self._start_task is None and not self.started:
            self._start_task = asyncio.create_task(self.start(self.my_cogs))
        if self._start_task is not None:
            if self._start_task.done():
                self._start_task.result()
            else:
                self._active = True

    def _message_route(self, message):
        user = self.user
        if user is not None:
            for mention in (f'<@{user.id}>', f'<@!{user.id}>'):
                if message.content.startswith(mention):
                    return 'su', message.content[len(mention):].lstrip()
        return 'out', message.content

    async def on_message(self, message):
        if message.author == self.user:
            return

        endpoint, content = self._message_route(message)
        data = self._build_input_data(
            author=message.author,
            guild=message.guild,
            channel=message.channel,
            content=content,
        )
        self.log('info', f'Discord message received', data)
        await super().process(data, output_ep=endpoint)


class DiscordChannelOutput(Node):
    def __init__(self, name=None):
        super().__init__(name=name, endpoints=['in'])

    async def process(self):
        for entry in self._take_messages('in'):
            if not isinstance(entry, dict):
                raise TypeError(f'Discord output content must be a dict, got {type(entry).__name__}')
            discord_metadata = entry.get('metadata', {}).get('discord', {})
            interaction = discord_metadata.get('interaction')
            if interaction is not None:
                if not isinstance(interaction, discord.Interaction):
                    raise TypeError('Discord response interaction must be a Discord Interaction')
                if interaction.response.is_done():
                    await interaction.followup.send(entry['content'])
                else:
                    await interaction.response.send_message(entry['content'])
                continue

            channel = discord_metadata.get('channel')
            if channel is None:
                raise ValueError('Discord response is missing its channel metadata')
            await channel.send(entry['content'])
