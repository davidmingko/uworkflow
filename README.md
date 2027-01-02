# μworkflow

μworkflow (Micro Work Flow) is a Python library for building asynchronous workflows from
connected nodes. Nodes exchange messages through named endpoints, allowing
applications to combine input, transformations, routing, storage, LLM
requests, and output in a directed graph.

## Contents

- [`gallery/core/`](gallery/core/): the `Node` base class and nodes for
  console and file I/O, JSON and YAML, functions, Jinja templates, message
  chunking, and routing.
- [`gallery/llm/`](gallery/llm/): Hugging Face and OpenAI LLM nodes and JSONL
  chat-history input and output.
- [`gallery/discord/`](gallery/discord/): Discord channel input and output,
  slash-command registration, and event helpers.
- [`gallery/sqlite/`](gallery/sqlite/) and
  [`gallery/postgresql/`](gallery/postgresql/): database input and output
  nodes. SQLite also provides a synchronous `SQLiteTable` API and transactions
  across tables in the same database.
- [`main.py`](main.py): the workflow scheduler.
- [`util/visualizer/`](util/visualizer/): a PNG renderer for the current
  workflow graph.
- [`sample/`](sample/): console and Discord LLM chat examples.
- [`tests/`](tests/): workflow tests.

## Getting started

Use Python 3.10 or later. Run the following commands from the directory
containing `uworkflow/`, so the package is importable. The core gallery imports
Jinja2, PyYAML, and jsonschema:

```sh
python3 -m pip install Jinja2 PyYAML jsonschema
```

This minimal workflow transforms a message and prints the result:

```python
import asyncio

from uworkflow.gallery.core import ConsoleOutput, Function, PromptInput
from uworkflow.main import tick


async def main():
    source = PromptInput(name="source")
    uppercase = Function(
        lambda message: {"content": message["content"].upper()},
        name="uppercase",
    )
    output = ConsoleOutput(name="console")

    source.link(uppercase)
    uppercase.link(output)
    await source.process({"content": "Hello, workflow!"})
    await tick()


asyncio.run(main())
```

The output includes `HELLO, WORKFLOW!` as well as node diagnostics.
`link()` defaults to connecting `out` to `in`; use `my_ep` and `dest_ep`
to select other endpoints. A data post activates downstream nodes. `tick()`
processes active nodes in graph order, while `run()` repeatedly calls `tick()`
until cancelled. Cyclic graphs are rejected.

Nodes have queued data endpoints (`ep`) and optional control endpoints
(`cep`). `inject()` adds data to an endpoint but does not itself schedule the
node; a node can post to its connections with `post()`, or its `process()`
method can be called explicitly. Custom nodes typically consume input,
populate output, and call `await super().process()` to post their results.
Node names can be supplied explicitly; otherwise a name is generated.

## Routing and batching

`Function` applies a callable to each message. `Mux` selects one input
endpoint, and `Demux` selects one output endpoint, using their `select`
control endpoint. `JoinParallel` waits for data on each configured input;
`JoinSerial` waits for at least `cep['N']` messages on its single input.
Both joins accept a `timeout` control value in seconds, or `None` to wait
without a timeout. On timeout, a partial batch is emitted.

## Integrations

Install the packages needed by the integrations you use:

```sh
# The LLM package imports both providers.
python3 -m pip install huggingface_hub openai
python3 -m pip install discord.py
python3 -m pip install 'psycopg[binary]'  # PostgreSQL
python3 -m pip install Pillow              # workflow visualization
```

The LLM nodes use `HF_TOKEN` for Hugging Face and `OPENAI_TOKEN` for OpenAI.
`DiscordChannelInput` uses `DISCORD_TOKEN`, and its message-content intent
must also be enabled for the bot in Discord. PostgreSQL requires a running
server and accepts a DSN or PostgreSQL environment variables; see
[`gallery/postgresql/database.py`](gallery/postgresql/database.py).
SQLite uses Python's built-in `sqlite3` module.

`DiscordChannelInput` routes a message beginning with the bot's mention to
its `su` endpoint and other messages to `out`. The node does **not** authorize
`su` messages: applications must check permissions before connecting it to a
privileged workflow.

The chat examples can be run from the directory containing `uworkflow/`:

```sh
python3 -m uworkflow.sample.console_llm_chat
python3 -m uworkflow.sample.discord_llm_chat
```

They require the relevant credentials and network access, and create local
chat-log files. The Discord example additionally requires a configured bot.

LLM `user` messages can contain `[[model-only]]...[[/model-only]]` and
`[[history-only]]...[[/history-only]]` sections. The former is excluded from
`hist_out`; the latter is excluded from the current completion. Escape a
delimiter with a backslash to include it literally. Nested or unmatched
delimiters are errors.

To render the registered workflow, call
`render_workflow_png("workflow.png")` from `uworkflow.util.visualizer` after
creating and linking its nodes.

## Logging

Nodes provide `log(level, subject, details)` and `log_exception()`. Levels
are `debug`, `info`, `warning`, and `error`. Diagnostics go to the console by
default; set `UWORKFLOW_DEBUG_CSV` before starting Python, or call
`configure_log_file(path)`, to append CSV records instead. Set a node's
`debug` to `False` to suppress its debug and info logs.

Logs can contain message data, SQL, and exception details. Protect log files
and credentials appropriately. In the parent project, Tree Log Viewer can
display the CSV logs.

## Tests

From the directory containing `uworkflow/`:

```sh
python3 -m unittest discover -s uworkflow/tests
```

The LLM filter tests also import the LLM provider packages listed above.
