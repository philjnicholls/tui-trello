# Changelog

All notable changes to tui-trello are listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Before 1.0.0, any release may change the command line,
`config.toml` or the `[keys]` ids.

## [Unreleased]

## [0.3.0] - 2026-12-07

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
- Dates and times: a card due today shows its time (`◷ 17:00`), a card due next year its year, and the card pane has a
  dates line (due with how long until it, start, when the card was made, last activity). Comment headers show the
  local time, how long ago, and "edited" for a comment that was.
- Checklists: `ctrl+r` in the `x` popup opens a menu for the highlighted row: rename an item, give it a due date or an
  assignee, move it up, down, to the top or bottom, delete it (asks first), and rename, move or delete its checklist.
  An empty checklist has a row of its own. Due dates and assignees show in the popup and the card pane; Trello may
  refuse them on a free workspace, and says so.
- Attachments: `ctrl+r` in the `a` popup renames or deletes an attachment (asks first), and saves an upload; `ctrl+s`
  saves an upload again (asks where, starting in `~/Downloads`, and before replacing a file). If Trello refuses the
  app's login the file, the popup says how to save it from the browser and stops asking for the session. Trello
  documents no way to rename an attachment: if it refuses, the name stays and the toast says so.
- Labels: `ctrl+r` in the `t` popup renames, recolours or deletes (asks first) a label, shown at once on every card
  that has it.
- Custom fields: the card pane lists the board's custom fields with the card's values, and `F` sets them (text,
  number, date, tick box, list; a value can be cleared).
- History: `i` shows what happened to a card, `I` (in the browser and triage) what happened on the board: the last 50
  actions, newest first, each with the local time and how long ago; enter on a board row opens its card.
- Watching: `W` in the browser and triage watches the board or the highlighted list, or stops; 👀 marks what you
  watch, in the top bar, the board picker and the lists column.
- Covers: `O` sets a card's cover (a colour or one of its images) or removes it; the browser draws a colour cover as a
  bar above the name and an image cover as 🖼.
- Voting: `V` votes for a card or takes the vote back (the Voting Power-Up); cards show `👍3`, bold when one vote is
  yours. On a board without the Power-Up Trello refuses, and the toast says so.
- Stickers: the card pane shows a card's stickers as emoji, and `K` puts Trello's free stickers on a card or takes
  them off.
- Arabic letters are joined by the app (`[ui] arabic_shaping = false` turns it off, for a font without the joined
  forms), so terminals that shape by themselves no longer join them to the wrong neighbour.
- The demo has an example of every feature, the README has a tour of annotated screenshots, and `docs/screenshots/
  demo.gif` shows the new features.
- `F`, `i`, `I`, `W`, `O`, `V`, `K` and `ctrl+r` (in the checklist, label and attachment popups) are new default keys:
  a `[keys]` override that already uses one of them is refused, so move it to another key.

### Changed

- Every date is shown in local time, the due badge too (it was UTC): a card due at 07:00 on the 6th in Singapore shows
  `06 Dec`, and a card whose due time has passed is red even later the same day. Badges, the link list, comment
  pickers and attachment rows use the same form. The Due column in triage and my work is four cells wider.
- `ctrl+s` in the attachments popup saves the upload (it only explained how to save it from the browser).
- The demo's labels have an id of their own on each board, as Trello's do, and a card moved to another board keeps the
  labels with the same name and colour.

### Fixed

- The warning about retired settings (`TRELLO_TOKEN`, `[trello] token`, ...) was shown twice in one launch: on the
  command line before the login, and again in the app. It is said once.
- A malformed newsfeed reply (a protocol or decoding error) left the stored ETag in place; only a connect error or a
  timeout keeps it now.
- `tui-trello keys` picked out `[keys]` problems by their message prefix; they are kept in a list of their own.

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

[Unreleased]: https://github.com/philjnicholls/tui-trello/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/philjnicholls/tui-trello/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/philjnicholls/tui-trello/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/philjnicholls/tui-trello/releases/tag/v0.1.0
