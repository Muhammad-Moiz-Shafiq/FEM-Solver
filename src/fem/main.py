"""
main.py - starts the program and runs the command prompt.

    python -m fem.main                  interactive prompt
    python -m fem.main truss.inp        run a file, then keep the prompt open
    python -m fem.main truss.inp --batch    run a file and quit
    python -m fem.main --no-plot        no plot window

Input side: prompt_toolkit (colours while typing, Tab completion, history,
Ctrl+R search, argument hint in the bottom bar).
Output side: Rich (tables, coloured messages) - see commands.py.
"""

import argparse
import os
import re
import sys

from prompt_toolkit import PromptSession
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.history import FileHistory
from prompt_toolkit.lexers import Lexer
from prompt_toolkit.styles import Style
from rich.console import Console
from rich.panel import Panel

# Allow running this file directly (VS Code Run button, "python fem/main.py"):
# put the project folder (the one that contains fem/) on the import path.
if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fem.commands import ALIASES, COMMANDS, CommandProcessor, split_line
from fem.model import Model

VERSION = "0.1.0"
HISTORY_FILE = os.path.join(os.path.expanduser("~"), ".fem_history")

BANNER = r"""
 ███████╗███████╗███╗   ███╗
 ██╔════╝██╔════╝████╗ ████║
 █████╗  █████╗  ██╔████╔██║
 ██╔══╝  ██╔══╝  ██║╚██╔╝██║
 ██║     ███████╗██║ ╚═╝ ██║
 ╚═╝     ╚══════╝╚═╝     ╚═╝"""

STYLE = Style.from_dict({
    "command": "#5fafff bold",
    "unknown": "#ff5f5f",
    "number": "#d7af5f",
    "option": "#87d787",
    "comma": "#808080",
    "comment": "#6c6c6c italic",
    "prompt.name": "#5fafff bold",
    "prompt.proc": "#ffaf00 bold",
    "bottom-toolbar": "bg:#262626 #bcbcbc noreverse",
})

NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
OPTIONS = {opt for spec in COMMANDS.values() for opt in spec.options} - set(COMMANDS)


def _known(name):
    return ALIASES.get(name, name) in COMMANDS


class FemLexer(Lexer):
    """Colours a line while it is typed: command, numbers, options, comment."""

    def lex_document(self, document):
        def get_line(lineno):
            line = document.lines[lineno]
            code, bang, comment = line.partition("!")
            out = []
            for i, part in enumerate(code.split(",")):
                if i:
                    out.append(("class:comma", ","))
                word = part.strip().upper()
                if i == 0:
                    style = "class:command" if _known(word) else "class:unknown"
                elif NUMBER.match(word):
                    style = "class:number"
                elif word in OPTIONS:
                    style = "class:option"
                else:
                    style = ""
                out.append((style if word else "", part))
            if bang:
                out.append(("class:comment", bang + comment))
            return out
        return get_line


class FemCompleter(Completer):
    """Tab: command names in the first field, options after a comma."""

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        if "!" in text:
            return
        fields = text.split(",")
        word = fields[-1].strip().upper()
        if len(fields) == 1:
            for name, spec in COMMANDS.items():
                if name.startswith(word):
                    yield Completion(name, -len(fields[-1].lstrip()), display_meta=spec.description)
            return
        name = ALIASES.get(fields[0].strip().upper(), fields[0].strip().upper())
        spec = COMMANDS.get(name)
        for opt in (spec.options if spec else []):
            if opt.startswith(word):
                yield Completion(opt, -len(fields[-1].lstrip()))


def make_toolbar(session):
    """Bottom bar: the syntax of the command being typed."""
    def toolbar():
        name, _ = split_line(session.default_buffer.text)
        name = ALIASES.get(name, name)
        if name in COMMANDS:
            s = COMMANDS[name]
            return HTML(f" <b>{s.syntax}</b>   {s.description}")
        return HTML(" Tab completes  ·  ↑↓ history  ·  Ctrl+R search  ·  HELP for commands")
    return toolbar


def print_banner(console):
    console.print(f"[bold #5fafff]{BANNER}[/]")
    console.print(Panel.fit(
        f"[bold]2D linear static FEM solver[/]  v{VERSION}\n"
        "Elements: ROD, BEAM   ·   type [bold cyan]HELP[/] for commands, "
        "[bold cyan]EXIT[/] to quit", border_style="#5fafff"))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fem", description="2D FEM solver")
    parser.add_argument("file", nargs="?", help="command file to run first")
    parser.add_argument("--batch", action="store_true", help="run the file and quit")
    parser.add_argument("--no-plot", action="store_true", help="no plot window")
    args = parser.parse_args(argv)

    # Windows may default to cp1252, which cannot print ✓ ⚠ or the banner.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    console = Console()
    model = Model()
    plotter = None
    if not args.no_plot and not args.batch:
        from fem.plot import Plotter          # import only when needed (slow-ish)
        plotter = Plotter(model)
    proc = CommandProcessor(model, console, plotter)

    if args.batch:
        if not args.file:
            parser.error("--batch needs a file")
        ok = proc.execute(f"/INPUT,{args.file}")
        return 0 if ok else 1

    print_banner(console)
    if args.file:
        proc.execute(f"/INPUT,{args.file}")

    session = PromptSession(
        history=FileHistory(HISTORY_FILE),
        auto_suggest=AutoSuggestFromHistory(),
        completer=FemCompleter(),
        complete_while_typing=True,
        lexer=FemLexer(),
        style=STYLE,
    )
    toolbar = make_toolbar(session)

    while proc.running:
        message = HTML(f"<prompt.name>FEM</prompt.name> "
                       f"<prompt.proc>[{proc.processor}]</prompt.proc> &gt; ")
        try:
            line = session.prompt(message, bottom_toolbar=toolbar,
                                  inputhook=plotter.inputhook if plotter else None)
        except KeyboardInterrupt:
            continue                  # Ctrl+C clears the line
        except EOFError:
            break                     # Ctrl+D / Ctrl+Z quits
        proc.execute(line)

    console.print("[dim]Bye.[/dim]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
