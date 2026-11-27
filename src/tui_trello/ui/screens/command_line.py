"""The command line (`:`): a one-line popup along the bottom of a view where any command is run by its name.

A command is a key id (`card.rename`); the part after the dot (`rename`) is accepted as well. The commands are the
ones the key catalogue has for the screen the line was opened over (`keymap.commands_for`), so there is nothing to
register twice, and a command with no key is reached only here.
"""

from __future__ import annotations

import functools
from collections.abc import Callable

from textual import on
from textual.actions import parse
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.fuzzy import Matcher
from textual.screen import Screen
from textual.widgets import Input, Label, OptionList

from tui_trello.ui import keymap
from tui_trello.ui.screens.base import CardActionsScreen
from tui_trello.ui.screens.picker import Choice, PickerScreen

EXACT, PREFIX, FUZZY, DESCRIPTION = 10**9, 500, 100, 50  # how much each kind of match counts; an exact one beats
# any other, whatever the matcher scores (it is not capped at 1)


def no_match_text(typed: str, keys: keymap.KeyMap | None = None) -> str:
    """The toast for text that matched no command."""
    keys = keys or keymap.KeyMap.default()
    return f"No command “{typed}” here ({keys.fill('{app.help}')} lists the keys; tui-trello keys lists every command)"


@functools.lru_cache(maxsize=32)
def matcher_for(query: str) -> Matcher:
    return Matcher(query)


def command_choices(screen_cls: type, keys: keymap.KeyMap,
                    allowed: Callable[[str, Binding | str], bool] = lambda *_: True) -> list[Choice[str]]:
    """One choice per command `screen_cls` has, in catalogue order, for those `allowed` says work now. The label is
    the id, the search text what it does, and the hint what it does and its key (`:<id>` if it has none)."""
    return [Choice(key_id, key_id, f"{keys.entries[key_id].description}  {keys.fill('{' + key_id + '}')}",
                   search=keys.entries[key_id].description)
            for key_id, what in keymap.commands_for(screen_cls) if allowed(key_id, what)]


class CommandLineScreen(PickerScreen[str]):
    """Type a command's name, Enter to run the highlighted one. Dismisses with its id, "" if nothing matched (what
    was typed is `typed`), or None if cancelled."""

    DEFAULT_CSS = """
    CommandLineScreen { align: left bottom; }
    CommandLineScreen > Vertical { width: 100%; max-width: 100%; max-height: 100%; border: none; padding: 0; }
    CommandLineScreen OptionList { max-height: 10; }
    CommandLineScreen Horizontal { height: 1; }
    CommandLineScreen .prompt { width: 1; }
    CommandLineScreen Input, CommandLineScreen Input:focus { width: 1fr; margin-bottom: 0; }
    """

    BINDINGS = [Binding("tab", "complete", "Complete", show=False, id="command_line.complete")]

    AUTO_FOCUS = "Input"  # the list comes first, so that the prompt is on the last row
    PLACEHOLDER = "command (tab completes)"

    def __init__(self, screen: Screen) -> None:
        keys = keymap.of(screen.app)

        def allowed(key_id: str, what: Binding | str) -> bool:
            target = screen if isinstance(what, Binding) and key_id in own_ids else screen.app
            _, name, params = parse(what.action if isinstance(what, Binding) else what)
            return bool(target.check_action(name, params))

        own_ids = {b.id for b in keymap.class_bindings(type(screen))}
        super().__init__("", command_choices(type(screen), keys, allowed))
        self.typed = ""

    def compose(self) -> ComposeResult:
        with Vertical():
            yield OptionList()
            with Horizontal():
                yield Label(":", classes="prompt")
                yield Input(placeholder=self.PLACEHOLDER)

    @staticmethod
    def score(matcher: Matcher, choice: Choice) -> float:
        """An exact id or short name first, then a prefix of either, then a fuzzy match on either, then a fuzzy match
        on what the command does, at half weight."""
        query = matcher.query.strip().lower().replace("-", "_")
        key_id, short = choice.label, keymap.short_name(choice.label)
        if query in (key_id, short):
            return EXACT
        if key_id.startswith(query) or short.startswith(query):
            return PREFIX + FUZZY * matcher.match(short)
        fuzzy = matcher_for(query)
        return max(FUZZY * max(fuzzy.match(key_id), fuzzy.match(short)), DESCRIPTION * matcher.match(choice.search))

    def action_complete(self) -> None:
        options = self.query_one(OptionList)
        if options.highlighted is not None and self.shown:
            box = self.query_one(Input)
            box.value = self.shown[options.highlighted].value
            box.cursor_position = len(box.value)

    @on(Input.Submitted)
    def on_nothing_matched(self) -> None:
        if not self.shown:  # the picker's own handler chooses the highlighted row, if there is one
            self.typed = self.query_text.strip()
            self.dismiss("")


async def run_command(screen: Screen, key_id: str) -> None:
    """Run the command as its key would: the action of its binding, on the screen it was found on or on the app."""
    if key_id.startswith("card.") and isinstance(screen, CardActionsScreen) and screen.current_card() is None:
        screen.notify(f"No card is highlighted for {key_id}", severity="warning", markup=False)
        return
    what = dict(keymap.commands_for(type(screen))).get(key_id)
    if isinstance(what, str):  # a chord
        await screen.app.run_action(what)
    elif what is not None:
        if key_id in {b.id for b in keymap.class_bindings(type(screen))}:
            await screen.run_action(what.action)
        else:
            await screen.app.run_action(what.action)
