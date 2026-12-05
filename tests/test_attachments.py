"""The attachments popup: rename, delete (ctrl+r) and save (ctrl+s)."""

from pathlib import Path

from textual.widgets import OptionList, TextArea

from helpers import labels, pick, screen_lines, settle, toasts
from tui_trello.backend import BackendError
from tui_trello.ui.screens.picker import (
    AttachmentPickerScreen,
    ConfirmScreen,
    PickerScreen,
    TextPromptScreen,
    default_download_path,
    shown_path,
)

SKETCH = b"\x89PNG\r\n\x1a\n sketch"


async def open_attachments(app, pilot) -> str:
    """The attachments popup of "Move cards between lists": an upload (picker-sketch.png) and a link."""
    await pilot.pause()
    await pilot.press("j", "j", "l")
    card = app.screen.current_card()
    assert card.attachment_count == 2
    await pilot.press("a")
    await settle(pilot)
    assert isinstance(app.screen, AttachmentPickerScreen)
    return card.id


async def row_menu(app, pilot, row: int) -> list[str]:
    app.screen.query_one(OptionList).highlighted = row
    await pilot.press("ctrl+r")
    await settle(pilot)
    assert isinstance(app.screen, PickerScreen) and not isinstance(app.screen, AttachmentPickerScreen)
    return labels(app.screen)


async def type_path(pilot, text: str) -> None:
    pilot.app.screen.query_one(TextArea).select_all()
    await pilot.press(*text, "enter")
    await settle(pilot)


async def test_the_menu_for_an_upload_and_for_a_link(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await open_attachments(app, pilot)
        assert await row_menu(app, pilot, 0) == ["Rename…", "Delete (asks first)", "Save to a file…"]
        await pilot.press("escape")
        await settle(pilot)
        assert await row_menu(app, pilot, 1) == ["Rename…", "Delete (asks first)"]


async def test_delete_asks_first_and_the_badge_drops(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_attachments(app, pilot)
        await row_menu(app, pilot, 0)
        await pick(pilot, "Delete (asks first)")
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("n")
        await settle(pilot)
        assert app.store.find_card(card_id).attachment_count == 2
        await row_menu(app, pilot, 0)
        await pick(pilot, "Delete (asks first)")
        await pilot.press("y")
        await settle(pilot)
        assert app.store.find_card(card_id).attachment_count == 1
        assert app.store.snapshot.card(card_id).attachment_count == 1
        assert [a.name for a in app.store._attachments[card_id]] == ["Pull request #42"]
        assert labels(app.screen)[:1] == ["Pull request #42"]


async def test_rename_changes_the_row_and_the_card_pane(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_attachments(app, pilot)
        await row_menu(app, pilot, 0)
        await pick(pilot, "Rename…")
        await type_path(pilot, "wireframe.png")
        assert app.store._attachments[card_id][0].name == "wireframe.png"
        assert labels(app.screen)[0] == "wireframe.png"
        await pilot.press("escape")
        await settle(pilot)
        assert any("wireframe.png" in line for line in screen_lines(app))


async def test_a_refused_rename_says_so_and_the_name_stays(app, backend, monkeypatch) -> None:
    async def refuse(*args):
        raise BackendError("Trello doesn't let apps rename attachments; rename it on trello.com")

    monkeypatch.setattr(backend, "rename_attachment", refuse)
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_attachments(app, pilot)
        await row_menu(app, pilot, 0)
        await pick(pilot, "Rename…")
        await type_path(pilot, "wireframe.png")
        assert app.store._attachments[card_id][0].name == "picker-sketch.png"
        assert "doesn't let apps rename" in toasts(app)[-1]


async def test_save_writes_the_file_at_the_typed_path(app, tmp_path) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await open_attachments(app, pilot)
        await pilot.press("ctrl+s")
        await settle(pilot)
        assert isinstance(app.screen, TextPromptScreen)
        await type_path(pilot, str(tmp_path / "sketch.png"))
        assert (tmp_path / "sketch.png").read_bytes() == SKETCH
        assert toasts(app)[-1] == f"Saved to {shown_path(tmp_path / 'sketch.png')}"
        assert [p.name for p in tmp_path.iterdir() if p.is_file()] == ["sketch.png"]
        # The next save starts in the folder of this one.
        await pilot.press("ctrl+s")
        await settle(pilot)
        assert app.screen.query_one(TextArea).text == shown_path(tmp_path / "picker-sketch.png")


async def test_save_from_the_menu_and_into_a_folder(app, tmp_path) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await open_attachments(app, pilot)
        await row_menu(app, pilot, 0)
        await pick(pilot, "Save to a file…")
        await type_path(pilot, str(tmp_path))  # a folder: the file keeps its own name
        assert (tmp_path / "picker-sketch.png").read_bytes() == SKETCH


async def test_save_asks_before_replacing_a_file(app, tmp_path) -> None:
    (tmp_path / "sketch.png").write_bytes(b"mine")
    async with app.run_test(size=(120, 40)) as pilot:
        await open_attachments(app, pilot)
        await pilot.press("ctrl+s")
        await settle(pilot)
        await type_path(pilot, str(tmp_path / "sketch.png"))
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("n")
        await settle(pilot)
        assert (tmp_path / "sketch.png").read_bytes() == b"mine"
        await pilot.press("ctrl+s")
        await settle(pilot)
        await type_path(pilot, str(tmp_path / "sketch.png"))
        await pilot.press("y")
        await settle(pilot)
        assert (tmp_path / "sketch.png").read_bytes() == SKETCH


async def test_save_into_a_folder_that_isnt_there_is_refused(app, tmp_path) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await open_attachments(app, pilot)
        await pilot.press("ctrl+s")
        await settle(pilot)
        await type_path(pilot, str(tmp_path / "nowhere" / "sketch.png"))
        assert toasts(app)[-1].startswith("No folder ")


async def test_a_refused_download_shows_the_explanation_and_the_next_save_makes_no_request(
        app, backend, tmp_path, monkeypatch) -> None:
    from tui_trello.backend import DownloadRefused

    calls = []

    async def refuse(card_id, attachment, dest):
        calls.append(attachment.id)
        raise DownloadRefused("Trello refused the download (401)")

    monkeypatch.setattr(backend, "download_attachment", refuse)
    async with app.run_test(size=(120, 40)) as pilot:
        await open_attachments(app, pilot)
        await pilot.press("ctrl+s")
        await settle(pilot)
        await type_path(pilot, str(tmp_path / "sketch.png"))
        assert len(calls) == 1 and app.store.downloads_refused
        [toast] = app._notifications
        assert toast.message == AttachmentPickerScreen.SAVE_IN_BROWSER and toast.title == "Can't save picker-sketch.png"
        await pilot.press("ctrl+s")  # no prompt, no request: straight to the explanation
        await settle(pilot)
        assert isinstance(app.screen, AttachmentPickerScreen) and len(calls) == 1
        assert toasts(app) == [toast.message, toast.message]


async def test_a_failed_download_is_an_error_and_a_later_one_may_work(app, backend, tmp_path, monkeypatch) -> None:
    original = backend.download_attachment

    async def fail(card_id, attachment, dest):
        raise BackendError("Could not reach Trello: boom")

    monkeypatch.setattr(backend, "download_attachment", fail)
    async with app.run_test(size=(120, 40)) as pilot:
        await open_attachments(app, pilot)
        await pilot.press("ctrl+s")
        await settle(pilot)
        await type_path(pilot, str(tmp_path / "sketch.png"))
        assert toasts(app)[-1] == "Could not reach Trello: boom" and not app.store.downloads_refused
        monkeypatch.setattr(backend, "download_attachment", original)
        await pilot.press("ctrl+s")
        await settle(pilot)
        await type_path(pilot, str(tmp_path / "sketch.png"))
        assert (tmp_path / "sketch.png").exists()


def test_the_default_save_path(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    assert default_download_path("notes.txt") == tmp_path / "notes.txt"  # no ~/Downloads: the working directory
    (tmp_path / "Downloads").mkdir()
    assert default_download_path("notes.txt") == tmp_path / "Downloads" / "notes.txt"
    assert default_download_path("../../etc/passwd") == tmp_path / "Downloads" / "passwd"  # only the name
    monkeypatch.setattr(AttachmentPickerScreen, "last_dir", tmp_path / "elsewhere")
    assert default_download_path("notes.txt") == tmp_path / "elsewhere" / "notes.txt"
    assert shown_path(tmp_path / "Downloads" / "a.txt") == "~/Downloads/a.txt"
    assert shown_path(Path("/etc/a.txt")) == "/etc/a.txt"
