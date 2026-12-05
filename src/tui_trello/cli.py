from __future__ import annotations

import argparse
import asyncio
import sys

from tui_trello import __version__, links
from tui_trello.config import LAYOUTS, Settings
from tui_trello.remote import RemoteFiles

OPENABLE_KINDS = ("board", "card", "comment", "attachment")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="tui-trello", description="A keyboard-first terminal client for Trello.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--demo", action="store_true", help="use built-in sample data instead of Trello")
    parser.add_argument("--no-remote", action="store_true",
                        help="make no request to GitHub for news (see [remote])")
    start = parser.add_mutually_exclusive_group()
    start.add_argument("--board", help="board id or short link to open")
    start.add_argument("--open", metavar="URL",
                       help="open this Trello board, card, comment or attachment link at start-up "
                            "(quote it: 'https://trello.com/c/...#comment-...')")
    parser.add_argument("--layout", choices=LAYOUTS, help="screen to start on")
    commands = parser.add_subparsers(dest="command", metavar="{login,logout,keys}")
    commands.add_parser("login", help="authorise tui-trello in the browser and save the login")
    commands.add_parser("logout", help="forget the saved login")
    commands.add_parser("keys", help="list every key action and its key, and check [keys] in config.toml")
    args = parser.parse_args(argv)
    if args.open is not None and args.command:
        parser.error("--open can't be used with login, logout or keys")

    settings = Settings.load()
    if args.no_remote:
        settings.remote = False
    remote = RemoteFiles() if settings.remote else None
    if args.command == "login":
        sys.exit(cmd_login(settings))
    if args.command == "logout":
        sys.exit(cmd_logout())
    if args.command == "keys":
        sys.exit(cmd_keys(settings))

    if args.board:
        settings.default_board = args.board
    if args.layout:
        settings.layout = args.layout
    elif args.open is not None:
        settings.layout = "browser"  # a card opens over its board, whatever config.toml starts on

    from tui_trello.drafts import Drafts, drafts_path

    if args.demo:
        from tui_trello.backend.demo import DemoBackend

        backend = DemoBackend()
        if args.open is not None:
            check_open_url(parser, args.open, getattr(backend, "link_hosts", links.TRELLO_HOSTS))
        settings.default_board = settings.default_board if args.board else "b-product"
        drafts = Drafts(drafts_path().with_name("demo-drafts.json"))  # not mixed in with real cards' drafts
    else:
        if args.open is not None:  # checked before trello_backend can start a login
            check_open_url(parser, args.open, links.TRELLO_HOSTS)
        backend = trello_backend(settings)
        drafts = Drafts()

    from tui_trello.ui.app import TrelloApp
    from tui_trello.ui.bidi import explicit_mode

    # The app lays out RTL text itself; stop bidi terminals reordering whole screen lines (see ui/bidi.py).
    with explicit_mode(sys.__stdout__ if sys.__stdout__ and sys.__stdout__.isatty() else None):
        TrelloApp(backend, settings, drafts, open_url=args.open or "", remote=remote).run()


def check_open_url(parser: argparse.ArgumentParser, url: str, hosts: frozenset[str]) -> None:
    """Stop with a usage error unless `url` is a link the app can open."""
    if links.parse(url, hosts).kind not in OPENABLE_KINDS:
        parser.error(f"--open: not a Trello board, card, comment or attachment link: {url!r}")


def trello_backend(settings: Settings):
    from tui_trello.auth import RETIRED_LOGIN, OAuth2Auth, load_credentials, retired_login
    from tui_trello.backend.trello import TrelloBackend

    credentials = load_credentials()
    if credentials is None:
        for warning in settings.retired:  # so a user with an old token learns why they are asked to log in (CR41)
            print(warning, file=sys.stderr)
        # Said once: the app's start-up toast shows `settings.warnings`, which would say them again.
        settings.warnings = [w for w in settings.warnings if w not in settings.retired]
        settings.retired = []
        print(RETIRED_LOGIN if retired_login() else "Not logged in to Trello yet.")
        if cmd_login(settings):
            sys.exit(1)
        return trello_backend(settings)
    return TrelloBackend(OAuth2Auth(credentials))


def cmd_login(settings: Settings) -> int:
    from tui_trello.auth import LoginError, OAuth2Auth, delete_credentials, login_oauth2, save_credentials, whoami

    async def run():
        credentials = await login_oauth2(port=settings.oauth_port)
        # Save before checking, so a refresh during the check doesn't leave a used refresh token on disk.
        save_credentials(credentials)
        try:
            return await whoami(OAuth2Auth(credentials))
        except BaseException:  # LoginError, or interrupted: don't keep credentials that weren't checked
            delete_credentials()
            raise

    try:
        name = asyncio.run(run())
    except LoginError as exc:
        print(f"Login failed: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        return 130
    print(f"Logged in as {name}.")
    return 0


def cmd_keys(settings: Settings) -> int:
    """Print every key id with the key in use, as a `[keys]` table to copy from; the problems with `[keys]` (and only
    those) go to stderr, and the status is 1 if there are any."""
    from tui_trello.ui.keymap import KeyMap

    keymap = KeyMap.build(settings.keys)
    print(keymap.listing(), end="")
    problems = settings.key_warnings + keymap.warnings
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


def cmd_logout() -> int:
    from tui_trello.auth import credentials_path, delete_credentials

    if delete_credentials():
        print(f"Removed {credentials_path()}. To revoke access too, see https://trello.com/my/account (Applications).")
    else:
        print("Not logged in.")
    return 0
