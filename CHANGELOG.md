# Changelog

All notable changes to tui-trello are listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Before 1.0.0, any release may change the command line,
`config.toml` or the `[keys]` ids.

## [Unreleased]

### Added

- Lists: `H` opens a menu for the list (new list after it, rename, archive, move to the start or end), and `<` and
  `>` move it one place along the board. They work in the browser and in triage, where the list is the highlighted
  card's. `:new_list`, `:rename_list`, `:archive_list`, `:list_first` and `:list_last` have no key and run from the
  command line, or can be given one in `[keys]`.
- Move a card to another board: `m` has a last row, Another board…, which picks a board and then its list.
- Copy a card (`P`) to a list on its board or on another, under a name you choose. The copy keeps the description,
  labels, members, checklists, attachments and dates, but not the comments.
- Boards: in the board picker (`b`), type a new name to make a board; `ctrl+s` stars or unstars the highlighted one and
  `alt+c` closes it (asks first). Closing the open board leaves the browser and triage empty until you pick another.
- `P`, `H`, `<` and `>` are new default keys: a `[keys]` override that already uses one of them is refused, so move it
  to another key.

## [0.2.0] - 2026-11-27

### Added

- Card members: join or leave a card (`J`), add or remove board members (`M`); my work follows at once. Watch or
  unwatch a card (`w`), shown with 👀. `M`, `J` and `w` are new default keys: a `[keys]` override that already uses one
  of them is refused, so move it to another key.
- Due and start dates: `S` sets, changes or clears them (type `fri`, `+2w`, `3 dec 17:00`, `2026-12-03`) and marks the
  due date complete. A start date shows as `▷` before the due date.
- Rename a card (`T`).
- Reorder cards within a list: `]` and `[` move one place down and up, `}` and `{` to the bottom and top.
- Archived cards: `U` in the browser or triage lists the open board's archived cards and restores them.
- A `:` command line, as in vim or tmux: type a command's name (`card.rename`, or just `rename`) and press enter.
  Every key has a command, a command can have no default key (`card.due_complete`, which ticks the due date, is the
  first) and any command can be given a key in `[keys]`.
- `T`, `S`, `[`, `]`, `{`, `}` and `U` are new default keys: a `[keys]` override that already uses one of them is
  refused, so move it to another key.

### Changed

- `:` opens the new command line; the command palette is on `ctrl+p` (`app.commands`). A `[keys]` override that uses
  `ctrl+p` in a view is now refused.

## [0.1.0] - 2026-11-25

First public release.

### Added

- Four views: the Miller-column browser, triage, my work and notifications.
- Log in with OAuth 2.0 and PKCE (`tui-trello login`).
- Search every board on Trello, archived cards included, and filter the cards on screen.
- Create, move, archive and delete cards; edit descriptions; manage labels, checklists and attachments.
- Drafts of comments, descriptions and new cards, kept if the app is closed or Trello can't be reached.
- Comments with replies, reactions, editing and deleting, and @mentions.
- Links to Trello cards, comments, boards and attachments: follow them in the app, or preview them in a popup.
- Right-to-left text (Arabic and other RTL scripts) laid out by the app, including terminals that reorder text themselves.
- Markdown in descriptions and comments, and `:shortcode:` emoji.
- Configurable keys: `[keys]` in `config.toml`, listed by `tui-trello keys`, with two-key sequences.
- Notifications with unread counts, in-app toasts and desktop alerts.
- `--open URL` to start on a Trello link, and `--demo` to try the app with sample data.
- `--version`.
- News about tui-trello, shown with `N`, read from the public repository (turn off with `[remote] enabled = false` or
  `--no-remote`).

[Unreleased]: https://github.com/philjnicholls/tui-trello/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/philjnicholls/tui-trello/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/philjnicholls/tui-trello/releases/tag/v0.1.0
