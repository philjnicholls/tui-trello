# TODO

Ordered by how much each item helps users: earlier sprints fill gaps people hit every day; later ones are polish,
rarer workflows and internal tidying.

## Needs a real Trello login

Built and tested against the demo and a fake Trello server; what the real service answers can't be checked from a
development machine. Try each on a real board:

* check saving an upload with `ctrl+s` (the app tries the OAuth login's token on Trello's API host; if Trello
  refuses it, `ctrl+s` explains how to save from the browser, and a way that needs another login is still to find)
* check renaming an attachment (`ctrl+r` in the `a` popup): Trello documents no endpoint for it; if it refuses, take
  the rename out
* check removing a cover, watching a list or a board, clearing a custom field, a check item's due date and assignee on
  a free workspace, and voting on a board without the Voting Power-Up
* check Arabic joining in GNOME Terminal (VTE), Konsole and mlterm: open the demo's Arabic board (`b`, "مشروع")
* check the annotated screenshots and `docs/screenshots/demo.gif`: are the callouts well placed, does the recording
  read well
