import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest

from conftest import bearer_auth
from tui_trello.backend import BackendError
from tui_trello.backend.trello import CARD_FIELDS, COPY_KEEPS, TrelloBackend
from tui_trello.models import Board, CardList

PAYLOADS = {
    "/1/boards/b1": {"id": "b1", "name": "Roadmap"},
    "/1/boards/b1/lists": [{"id": "l2", "name": "Done", "pos": 2}, {"id": "l1", "name": "To do", "pos": 1}],
    "/1/boards/b1/cards": [{"id": "c1", "name": "Card", "idList": "l1", "idBoard": "b1"},
                           {"id": "c2", "name": "In an archived list", "idList": "l9", "idBoard": "b1"}],
    "/1/boards/b1/members": [{"id": "m1", "fullName": "Ada Lovelace", "username": "ada"}],
    "/1/boards/b1/labels": [{"id": "lb1", "name": "bug", "color": "red"}],
    "/1/cards/c1": {"id": "c1", "name": "Card", "idList": "l2", "idBoard": "b1"},
    "/1/cards/c6": {"id": "c6", "name": "Newer", "idList": "l1", "idBoard": "b1"},
    "/1/boards/b1/cards/closed": [
        {"id": "c5", "name": "Older", "idList": "l1", "idBoard": "b1", "closed": True,
         "dateLastActivity": "2026-11-01T09:00:00.000Z"},
        {"id": "c6", "name": "Newer", "idList": "l1", "idBoard": "b1", "closed": True,
         "dateLastActivity": "2026-11-10T09:00:00.000Z"}],
    "/1/cards": {"id": "c3", "name": "New one", "desc": "Why", "idList": "l1", "idBoard": "b1",
                 "url": "https://trello.com/c/c3"},
    "/1/cards/c1/checklists": [{"id": "cl1", "name": "Tasks", "pos": 1, "checkItems": [
        {"id": "i1", "name": "Write it", "state": "incomplete", "pos": 1}]}],
    "/1/cards/c1/checkItem/i1": {"id": "i1", "name": "Write it", "state": "complete", "pos": 1},
    "/1/labels/lb1": {"id": "lb1", "name": "defect", "color": "sky"},
    "/1/checklists/cl1": {"id": "cl1", "name": "Renamed", "pos": 3},
    "/1/checklists/cl1/checkItems": {"id": "i2", "name": "Test it", "state": "incomplete", "pos": 2},
    "/1/cards/c1/actions": [
        {"id": "a1", "type": "commentCard", "date": "2026-11-18T09:00:00.000Z", "data": {"text": "Ship it?"},
         "memberCreator": {"fullName": "Grace Hopper"}, "reactions": [
             {"id": "r1", "idMember": "m1", "idModel": "a1", "idEmoji": "1F44D", "member": {"fullName": "Ada Lovelace"},
              "emoji": {"unified": "1F44D", "native": "👍", "shortName": "+1", "skinVariation": None}}]},
    ],
    "/1/search": {"cards": [
        {"id": "c1", "name": "Renew passport", "idList": "l1", "idBoard": "b1", "url": "https://trello.com/c/c1",
         "board": {"id": "b1", "name": "Home"}, "list": {"id": "l1", "name": "To do"}},
        {"id": "c7", "name": "Old passport", "idList": "l1", "idBoard": "b1", "closed": True,
         "board": {"id": "b1", "name": "Home"}, "list": {"id": "l1", "name": "To do"}},
        {"id": "c8", "name": "In a dead list", "idList": "l9", "idBoard": "b1",
         "board": {"id": "b1", "name": "Home"}, "list": {"id": "l9", "name": "Old", "closed": True}},
        {"id": "c9", "name": "On a closed board", "idList": "l8", "idBoard": "b2",
         "board": {"id": "b2", "name": "Gone", "closed": True}, "list": {"id": "l8", "name": "Done"}}]},
    "/1/actions/a1/reactions": {"id": "r2", "idMember": "m1", "idEmoji": "1F389",
                                "emoji": {"unified": "1F389", "native": "🎉", "shortName": "tada"}},
    "/1/cards/c1/attachments": [{"id": "at1", "name": "notes.txt", "isUpload": True, "bytes": 5,
                                 "url": "https://trello.com/1/cards/c1/attachments/at1/download/notes.txt"}],
    "/1/members/me/notifications": [
        {"id": "n1", "type": "mentionedOnCard", "unread": True, "date": "2026-11-18T09:00:00.000Z",
         "memberCreator": {"fullName": "Grace Hopper"},
         "data": {"card": {"id": "c1", "name": "Card"}, "board": {"id": "b1", "name": "Roadmap"}, "text": "@ada hi"}},
        {"id": "n2", "type": "addedToBoard", "unread": False, "date": "2026-11-17T09:00:00.000Z",
         "memberCreator": {"fullName": "Alan Turing"}, "data": {"board": {"id": "b1", "name": "Roadmap"}}},
    ],
}


def make_backend(requests: list[httpx.Request], status: int = 200) -> TrelloBackend:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, json=PAYLOADS.get(request.url.path, {}))

    return TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))


async def test_board_snapshot() -> None:
    requests: list[httpx.Request] = []
    snapshot = await make_backend(requests).board_snapshot("b1")
    assert [lst.name for lst in snapshot.lists] == ["To do", "Done"]
    assert snapshot.cards_in("l1")[0].name == "Card"
    assert [c.id for c in snapshot.cards] == ["c1"]  # c2's list is archived
    assert not any(c.closed for c in snapshot.cards)
    assert snapshot.members["m1"].initials == "AL"


async def test_requests_carry_a_bearer_token_and_no_key() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    await backend.board_snapshot("b1")
    await backend.comments("c1")
    await backend.notifications()
    assert {r.url.path for r in requests} >= {"/1/boards/b1", "/1/cards/c1/actions", "/1/members/me/notifications"}
    for request in requests:
        assert request.headers["authorization"] == "Bearer ACCESS"
        assert not {"key", "token"} & set(request.url.params)


async def test_move_card() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    snapshot = await backend.board_snapshot("b1")
    moved = await backend.move_card(snapshot.cards[0], "l2")
    assert moved.list_id == "l2"
    assert requests[-1].method == "PUT"
    assert requests[-1].url.params["idList"] == "l2"


async def test_checklists() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    [checklist] = await backend.checklists("c1")
    assert requests[-1].url.params["checkItem_fields"] == "name,state,pos,due,idMember"
    ticked = await backend.set_check_item("c1", checklist.items[0], True)
    assert ticked.checked
    assert (requests[-1].method, requests[-1].url.params["state"]) == ("PUT", "complete")
    added = await backend.add_check_item("cl1", "Test it")
    assert added.name == "Test it" and not added.checked
    assert (requests[-1].method, requests[-1].url.params["name"]) == ("POST", "Test it")


async def test_comment_reactions() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    [comment] = await backend.comments("c1")
    assert requests[-1].url.params["reactions"] == "true"
    assert comment.reaction_counts("m1") == [("+1", "👍", 1, True)]
    added = await backend.add_reaction("a1", "tada")
    assert (added.short_name, added.native, added.member_id) == ("tada", "🎉", "m1")
    assert (requests[-1].method, requests[-1].read()) == ("POST", b'{"shortName":"tada"}')
    await backend.remove_reaction("a1", "r1")
    assert (requests[-1].method, requests[-1].url.path) == ("DELETE", "/1/actions/a1/reactions/r1")


async def test_attachments(tmp_path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        listed = PAYLOADS["/1/cards/c1/attachments"]
        return httpx.Response(200, json=listed if request.method == "GET" else listed[0])

    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))
    [attachment] = await backend.attachments("c1")
    assert (attachment.name, attachment.is_upload) == ("notes.txt", True)
    assert "isUpload" in requests[-1].url.params["fields"]
    path = tmp_path / "plan.pdf"
    path.write_bytes(b"%PDF-1.7 plan")
    await backend.attach_file("c1", path)
    upload = requests[-1]
    assert (upload.method, upload.url.path, upload.url.params["name"]) == (
        "POST", "/1/cards/c1/attachments", "plan.pdf")
    assert upload.headers["content-type"].startswith("multipart/form-data")
    body = upload.read()
    assert b'name="file"; filename="plan.pdf"' in body and b"%PDF-1.7 plan" in body and b"application/pdf" in body
    await backend.attach_link("c1", "https://example.com/pr/42")
    assert requests[-1].url.params["url"] == "https://example.com/pr/42" and "name" not in requests[-1].url.params


async def test_no_permission() -> None:
    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(
        lambda request: httpx.Response(401, text="unauthorized permission requested")))
    with pytest.raises(BackendError, match="don't have access"):
        await backend.comments("c1")


async def test_unauthorised() -> None:
    with pytest.raises(BackendError, match="401"):
        await make_backend([], status=401).boards()


async def test_notifications() -> None:
    from tui_trello.ui.render import notification_summary

    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    mention, board = await backend.notifications()
    assert "reactions" in requests[-1].url.params["fields"].split(",")  # not sent unless asked for by name
    assert (mention.card_id, mention.board_name, mention.text, mention.unread) == ("c1", "Roadmap", "@ada hi", True)
    assert notification_summary(mention) == "Grace Hopper mentioned you on Card"
    assert notification_summary(board) == "Alan Turing added you to the board Roadmap"
    await backend.mark_notifications_read(["n1"])
    assert (requests[-1].method, requests[-1].url.path, requests[-1].url.params["unread"]) == (
        "PUT", "/1/notifications/n1", "false")
    await backend.mark_all_notifications_read()
    assert (requests[-1].method, requests[-1].url.path) == ("POST", "/1/notifications/all/read")


async def test_marking_read_without_the_scope() -> None:
    """A login from before write:member:trello was asked for: Trello says 403, the app says log in again."""
    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(
        lambda request: httpx.Response(403, text="unauthorized notification requested.")))
    with pytest.raises(BackendError, match="tui-trello login"):
        await backend.mark_notifications_read(["n1"])


async def test_set_description_sends_the_text_in_the_body() -> None:
    import json

    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    snapshot = await backend.board_snapshot("b1")
    long = "word " * 3000  # too long for a URL
    await backend.set_description(snapshot.cards[0], long)
    assert requests[-1].method == "PUT" and "desc" not in requests[-1].url.params
    assert json.loads(requests[-1].content) == {"desc": long}


async def test_create_card() -> None:
    import json

    requests: list[httpx.Request] = []
    card = await make_backend(requests).create_card("l1", "New one", "Why")
    assert (requests[-1].method, requests[-1].url.path) == ("POST", "/1/cards")
    assert json.loads(requests[-1].content) == {"idList": "l1", "name": "New one", "desc": "Why", "pos": "bottom"}
    assert (card.id, card.name, card.desc, card.list_id, card.board_id) == ("c3", "New one", "Why", "l1", "b1")


async def test_create_card_without_a_description() -> None:
    import json

    requests: list[httpx.Request] = []
    await make_backend(requests).create_card("l1", "New one")
    assert json.loads(requests[-1].content) == {"idList": "l1", "name": "New one", "pos": "bottom"}


def failing_with(error: Exception) -> TrelloBackend:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    return TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(("backend", "unsure"), [
    (failing_with(httpx.ConnectError("refused")), False),  # never sent
    (failing_with(httpx.ConnectTimeout("no answer")), False),
    (failing_with(httpx.PoolTimeout("no free connection")), False),
    (failing_with(httpx.UnsupportedProtocol("no scheme")), False),
    (failing_with(httpx.LocalProtocolError("bad header")), False),
    (failing_with(httpx.ProxyError("proxy refused")), False),
    (failing_with(httpx.InvalidURL("bad URL")), False),
    (failing_with(httpx.ReadTimeout("slow")), True),  # sent: Trello may have made the card
    (failing_with(httpx.RemoteProtocolError("dropped")), True),
    (failing_with(httpx.WriteTimeout("half sent")), True),
    (make_backend([], status=502), True),
    (make_backend([], status=400), False),
])
async def test_create_card_outcome_unknown(backend: TrelloBackend, unsure: bool) -> None:
    with pytest.raises(BackendError) as caught:
        await backend.create_card("l1", "New one")
    assert getattr(caught.value, "unsure", None) is unsure


async def test_card_and_board_by_short_link() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    PAYLOADS["/1/cards/Xy12Zw34"] = {"id": "c9", "name": "Linked", "idList": "l1", "idBoard": "b1",
                                     "closed": True, "list": {"id": "l1", "closed": True}}
    PAYLOADS["/1/boards/AbCd1234"] = {"id": "b1", "name": "Roadmap", "url": "https://trello.com/b/AbCd1234/roadmap"}
    try:
        card = await backend.card("Xy12Zw34")
        assert card.id == "c9" and card.closed
        assert (await backend.board("AbCd1234")).name == "Roadmap"
    finally:
        del PAYLOADS["/1/cards/Xy12Zw34"], PAYLOADS["/1/boards/AbCd1234"]
    card_request, board_request = requests
    assert card_request.url.path == "/1/cards/Xy12Zw34" and card_request.url.params["fields"] == CARD_FIELDS
    assert "closed" in CARD_FIELDS.split(",")
    assert card_request.url.params["list"] == "true" and card_request.url.params["list_fields"] == "closed"
    assert card.list_closed
    assert board_request.url.path == "/1/boards/AbCd1234"


async def test_unknown_short_link_is_an_error() -> None:
    with pytest.raises(BackendError, match="404"):
        await make_backend([], status=404).card("nope")
    with pytest.raises(BackendError, match="404"):
        await make_backend([], status=404).board("nope")


def preview_payloads(card_closed=False, list_closed=False, board_closed=False) -> dict:
    return {
        "/1/cards/Xy12Zw34": {
            "id": "c9", "name": "Linked", "idList": "l1", "idBoard": "b1", "closed": card_closed,
            "list": {"id": "l1", "name": "To do", "closed": list_closed},
            "board": {"id": "b1", "name": "Roadmap", "closed": board_closed},
            "members": [{"id": "m1", "fullName": "Ada Lovelace", "username": "ada"}],
        },
    }


async def test_card_preview() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    PAYLOADS.update(preview_payloads())
    try:
        preview = await backend.card_preview("Xy12Zw34")
    finally:
        for path in preview_payloads():
            del PAYLOADS[path]
    assert preview.card.id == "c9" and preview.location == "Roadmap › To do" and preview.archived == ""
    assert preview.members["m1"].full_name == "Ada Lovelace"
    assert [(r.method, r.url.path) for r in requests] == [("GET", "/1/cards/Xy12Zw34")]  # one request
    params = requests[0].url.params
    assert params["fields"] == CARD_FIELDS
    assert params["list"] == "true" and params["list_fields"] == "name,closed"
    assert params["board"] == "true" and params["board_fields"] == "name,closed"
    assert params["members"] == "true" and params["member_fields"] == "fullName,username"


@pytest.mark.parametrize(("flags", "archived"), [
    ({"card_closed": True}, "card"), ({"list_closed": True}, "list"), ({"board_closed": True}, "board"),
    ({"card_closed": True, "board_closed": True}, "card")])
async def test_card_preview_archived(flags: dict, archived: str) -> None:
    backend = make_backend([])
    PAYLOADS.update(preview_payloads(**flags))
    try:
        assert (await backend.card_preview("Xy12Zw34")).archived == archived
    finally:
        for path in preview_payloads():
            del PAYLOADS[path]


async def test_card_preview_404() -> None:
    with pytest.raises(BackendError, match="404"):
        await make_backend([], status=404).card_preview("nope")


async def test_archive_card() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    snapshot = await backend.board_snapshot("b1")
    await backend.archive_card(snapshot.cards[0])
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/cards/c1")
    assert requests[-1].url.params["closed"] == "true"


async def test_delete_card() -> None:
    requests: list[httpx.Request] = []
    await make_backend(requests).delete_card("c1")
    assert (requests[-1].method, requests[-1].url.path) == ("DELETE", "/1/cards/c1")


async def test_edit_comment_sends_the_text_in_the_body() -> None:
    import json

    requests: list[httpx.Request] = []
    await make_backend(requests).edit_comment("c1", "a1", "Better words")
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/cards/c1/actions/a1/comments")
    assert json.loads(requests[-1].content) == {"text": "Better words"} and "text" not in requests[-1].url.params


async def test_delete_comment() -> None:
    requests: list[httpx.Request] = []
    await make_backend(requests).delete_comment("c1", "a1")
    assert (requests[-1].method, requests[-1].url.path) == ("DELETE", "/1/cards/c1/actions/a1/comments")


async def test_search_cards() -> None:
    requests: list[httpx.Request] = []
    hits = await make_backend(requests).search_cards("passp")
    searches = [r for r in requests if r.url.path == "/1/search"]
    assert [r.url.params["query"] for r in searches] == ["passp", "passp is:archived"]
    for request in searches:
        params = request.url.params
        assert (params["modelTypes"], params["partial"], params["cards_limit"]) == ("cards", "true", "50")
        assert (params["card_board"], params["card_list"], params["card_fields"]) == ("true", "true", CARD_FIELDS)
    # both requests got the same payload: the cards are merged, not repeated
    assert [h.card.id for h in hits] == ["c1", "c7", "c8", "c9"]
    assert [(h.location, h.archived) for h in hits] == [
        ("Home › To do", ""), ("Home › To do", "card"), ("Home › Old", "list"), ("Gone › Done", "board")]


async def test_search_cards_lists_open_before_archived() -> None:
    cards = PAYLOADS["/1/search"]["cards"]
    archived = [c for c in cards if c.get("closed")]
    open_ = [c for c in cards if not c.get("closed") and not (c.get("list") or {}).get("closed")
             and not (c.get("board") or {}).get("closed")]
    assert archived and open_

    def handler(request: httpx.Request) -> httpx.Response:
        found = open_ if "is:archived" in request.url.params["query"] else archived  # the archived come first
        return httpx.Response(200, json={"cards": found})

    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))
    hits = await backend.search_cards("passp")
    assert [bool(h.archived) for h in hits] == [False] * len(open_) + [True] * len(archived)


async def test_search_cards_survives_one_failing_request() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if "is:archived" in request.url.params["query"]:
            return httpx.Response(500, json={})
        return httpx.Response(200, json=PAYLOADS["/1/search"])

    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))
    assert await backend.search_cards("passp")


async def test_search_cards_fails_when_both_requests_do() -> None:
    with pytest.raises(BackendError):
        await make_backend([], status=500).search_cards("passp")


def test_card_fields_include_subscribed() -> None:
    assert "subscribed" in CARD_FIELDS.split(",")


def make_member_backend(requests: list[httpx.Request], status: int = 200) -> TrelloBackend:
    read_back = {"id": "c1", "name": "Card", "idList": "l1", "idBoard": "b1", "idMembers": ["m1", "m2"],
                 "subscribed": True}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, json=read_back if request.method == "GET" else {})

    return TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))


async def test_add_member_reads_the_card_back() -> None:
    requests: list[httpx.Request] = []
    backend = make_member_backend(requests)
    snapshot = await make_backend([]).board_snapshot("b1")
    card = await backend.add_member(snapshot.cards[0], "m2")
    post, get = requests
    assert (post.method, post.url.path, post.url.params["value"]) == ("POST", "/1/cards/c1/idMembers", "m2")
    assert (get.method, get.url.path) == ("GET", "/1/cards/c1")
    assert (card.member_ids, card.subscribed) == (("m1", "m2"), True)


async def test_remove_member_reads_the_card_back() -> None:
    requests: list[httpx.Request] = []
    backend = make_member_backend(requests)
    snapshot = await make_backend([]).board_snapshot("b1")
    await backend.remove_member(snapshot.cards[0], "m1")
    delete, get = requests
    assert (delete.method, delete.url.path) == ("DELETE", "/1/cards/c1/idMembers/m1")
    assert (get.method, get.url.path) == ("GET", "/1/cards/c1")


@pytest.mark.parametrize("watching", [True, False])
async def test_set_watching(watching: bool) -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    snapshot = await backend.board_snapshot("b1")
    await backend.set_watching(snapshot.cards[0], watching)
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/cards/c1")
    assert requests[-1].url.params["subscribed"] == ("true" if watching else "false")


async def test_add_member_unauthorised() -> None:
    snapshot = await make_backend([]).board_snapshot("b1")
    with pytest.raises(BackendError):
        await make_member_backend([], status=401).add_member(snapshot.cards[0], "m2")


@pytest.mark.parametrize("verb", ["add_member", "remove_member"])
async def test_member_change_survives_a_failed_read_back(verb: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500 if request.method == "GET" else 200, json={})

    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))
    snapshot = await make_backend([]).board_snapshot("b1")
    card = replace(snapshot.cards[0], member_ids=("m1",))
    updated = await getattr(backend, verb)(card, "m2" if verb == "add_member" else "m1")
    assert updated.member_ids == (("m1", "m2") if verb == "add_member" else ())


def test_card_fields_include_the_start_date() -> None:
    assert "start" in CARD_FIELDS.split(",")


@pytest.mark.parametrize("verb, field", [("set_due", "due"), ("set_start", "start")])
async def test_set_a_date_sends_utc_in_the_body_and_none_as_null(verb: str, field: str) -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    card = (await backend.board_snapshot("b1")).cards[0]
    await getattr(backend, verb)(card, datetime(2026, 12, 3, 12, tzinfo=timezone(timedelta(hours=8))))
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/cards/c1")
    assert json.loads(requests[-1].content) == {field: "2026-12-03T04:00:00.000Z"}
    await getattr(backend, verb)(card, None)
    assert json.loads(requests[-1].content) == {field: None}


async def test_set_due_complete() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    card = (await backend.board_snapshot("b1")).cards[0]
    await backend.set_due_complete(card, True)
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/cards/c1")
    assert requests[-1].url.params["dueComplete"] == "true"


async def test_rename_card_sends_the_name_in_the_body() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    card = (await backend.board_snapshot("b1")).cards[0]
    await backend.rename_card(card, "A [new] name & more")
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/cards/c1")
    assert json.loads(requests[-1].content) == {"name": "A [new] name & more"}


async def test_archived_cards_newest_first() -> None:
    requests: list[httpx.Request] = []
    cards = await make_backend(requests).archived_cards("b1")
    assert (requests[-1].method, requests[-1].url.path) == ("GET", "/1/boards/b1/cards/closed")
    assert [c.id for c in cards] == ["c6", "c5"]


async def test_restore_card() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    card = (await backend.archived_cards("b1"))[0]
    await backend.restore_card(card)
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/cards/c6")
    assert requests[-1].url.params["closed"] == "false"


async def test_move_card_to_a_numeric_position() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    card = (await backend.board_snapshot("b1")).cards[0]
    await backend.move_card(card, "l1", "1.5")
    assert requests[-1].url.params["pos"] == "1.5" and requests[-1].url.params["idList"] == "l1"


def make_recording_backend(requests: list[httpx.Request], replies: dict[tuple[str, str], object]) -> TrelloBackend:
    """A backend whose replies are by (method, path); anything else is an empty object."""
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=replies.get((request.method, request.url.path), {}))

    return TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))


LIST_REPLY = {"id": "l3", "name": "Ideas", "idBoard": "b1", "pos": 1.5}


async def test_lists_are_open_ones_by_pos() -> None:
    requests: list[httpx.Request] = []
    lists = await make_backend(requests).lists("b1")
    assert [lst.name for lst in lists] == ["To do", "Done"]
    assert (requests[-1].method, requests[-1].url.path, requests[-1].url.params["filter"]) == (
        "GET", "/1/boards/b1/lists", "open")


async def test_create_list_sends_the_name_in_the_body() -> None:
    requests: list[httpx.Request] = []
    backend = make_recording_backend(requests, {("POST", "/1/lists"): LIST_REPLY})
    created = await backend.create_list("b1", "Ideas", "12.5")
    assert (created.id, created.name, created.board_id, created.pos) == ("l3", "Ideas", "b1", 1.5)
    assert json.loads(requests[-1].content) == {"name": "Ideas", "idBoard": "b1", "pos": "12.5"}
    assert "name" not in requests[-1].url.params


async def test_rename_archive_and_move_a_list() -> None:
    requests: list[httpx.Request] = []
    backend = make_recording_backend(requests, {("PUT", "/1/lists/l3"): LIST_REPLY})
    card_list = CardList("l3", "Old", "b1", 1)
    assert (await backend.rename_list(card_list, "Ideas")).name == "Ideas"
    assert (requests[-1].method, requests[-1].url.path, json.loads(requests[-1].content)) == (
        "PUT", "/1/lists/l3", {"name": "Ideas"})
    await backend.archive_list(card_list)
    assert (requests[-1].method, requests[-1].url.params["closed"]) == ("PUT", "true")
    await backend.move_list(card_list, "top")
    assert (requests[-1].method, requests[-1].url.path, requests[-1].url.params["pos"]) == ("PUT", "/1/lists/l3", "top")


async def test_move_card_to_board() -> None:
    requests: list[httpx.Request] = []
    backend = make_recording_backend(requests, {("PUT", "/1/cards/c1"): {
        "id": "c1", "name": "Card", "idList": "l9", "idBoard": "b2"}})
    snapshot = await make_backend([]).board_snapshot("b1")
    moved = await backend.move_card_to_board(snapshot.cards[0], "b2", "l9")
    assert (moved.board_id, moved.list_id) == ("b2", "l9")
    params = requests[-1].url.params
    assert (requests[-1].method, params["idBoard"], params["idList"], params["pos"]) == ("PUT", "b2", "l9", "top")
    assert params["fields"] == CARD_FIELDS


async def test_copy_card_keeps_everything_but_comments() -> None:
    requests: list[httpx.Request] = []
    backend = make_recording_backend(requests, {("POST", "/1/cards"): {
        "id": "c9", "name": "Copy", "idList": "l1", "idBoard": "b1"}})
    snapshot = await make_backend([]).board_snapshot("b1")
    copy = await backend.copy_card(snapshot.cards[0], "l1", "Copy", "12.5")
    assert copy.id == "c9"
    assert json.loads(requests[-1].content) == {"idCardSource": "c1", "idList": "l1", "name": "Copy", "pos": "12.5",
                                                 "keepFromSource": COPY_KEEPS}
    assert "comments" not in COPY_KEEPS.split(",") and "checklists" in COPY_KEEPS.split(",")
    assert requests[-1].url.params["fields"] == CARD_FIELDS


async def test_create_and_close_a_board() -> None:
    requests: list[httpx.Request] = []
    backend = make_recording_backend(requests, {("POST", "/1/boards"): {
        "id": "b9", "name": "Garden", "url": "https://trello.com/b/b9/garden"}})
    board = await backend.create_board("Garden")
    assert (board.id, board.name, board.starred) == ("b9", "Garden", False)
    assert json.loads(requests[-1].content) == {"name": "Garden"}
    await backend.close_board("b9")
    assert (requests[-1].method, requests[-1].url.path, requests[-1].url.params["closed"]) == (
        "PUT", "/1/boards/b9", "true")


async def test_starring_a_board_posts_a_star_when_there_is_none() -> None:
    requests: list[httpx.Request] = []
    backend = make_recording_backend(requests, {("GET", "/1/members/me/boardStars"): [
        {"id": "s1", "idBoard": "other", "pos": 1}]})
    board = Board("b1", "Roadmap")
    assert (await backend.set_starred(board, True)).starred
    assert [(r.method, r.url.path) for r in requests] == [("GET", "/1/members/me/boardStars"),
                                                          ("POST", "/1/members/me/boardStars")]
    assert requests[-1].url.params["idBoard"] == "b1" and requests[-1].url.params["pos"] == "bottom"


async def test_starring_a_starred_board_sends_nothing_after_the_lookup() -> None:
    requests: list[httpx.Request] = []
    backend = make_recording_backend(requests, {("GET", "/1/members/me/boardStars"): [{"id": "s1", "idBoard": "b1"}]})
    assert (await backend.set_starred(Board("b1", "Roadmap", starred=True), True)).starred
    assert [r.method for r in requests] == ["GET"]


async def test_unstarring_deletes_the_star_of_that_board() -> None:
    requests: list[httpx.Request] = []
    backend = make_recording_backend(requests, {("GET", "/1/members/me/boardStars"): [
        {"id": "s1", "idBoard": "other"}, {"id": "s2", "idBoard": "b1"}]})
    assert not (await backend.set_starred(Board("b1", "Roadmap", starred=True), False)).starred
    assert (requests[-1].method, requests[-1].url.path) == ("DELETE", "/1/members/me/boardStars/s2")
    requests.clear()
    await backend.set_starred(Board("b3", "Unstarred already"), False)
    assert [r.method for r in requests] == ["GET"]


async def test_boards_come_starred_first_then_by_name() -> None:
    backend = make_recording_backend([], {("GET", "/1/members/me/boards"): [
        {"id": "b1", "name": "beta"}, {"id": "b2", "name": "Zed", "starred": True},
        {"id": "b3", "name": "Alpha"}]})
    assert [b.name for b in await backend.boards()] == ["Zed", "Alpha", "beta"]


async def test_update_a_check_item_sends_a_json_body_and_a_null_clears() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    [checklist] = await backend.checklists("c1")
    item = checklist.items[0]
    due = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
    await backend.update_check_item("c1", item, name="Write more", pos="top", due=due, member_id="m1")
    request = requests[-1]
    assert (request.method, request.url.path) == ("PUT", "/1/cards/c1/checkItem/i1")
    assert json.loads(request.content) == {"name": "Write more", "pos": "top", "due": "2026-12-05T09:00:00.000Z",
                                           "idMember": "m1"}
    await backend.update_check_item("c1", item, due=None, member_id=None, pos="2.5")
    assert json.loads(requests[-1].content) == {"pos": 2.5, "due": None, "idMember": None}
    await backend.update_check_item("c1", item, name="Only the name")
    assert json.loads(requests[-1].content) == {"name": "Only the name"}


async def test_the_check_item_due_date_refused_names_the_paid_workspace() -> None:
    backend = make_backend([], status=400)
    [checklist] = await make_backend([]).checklists("c1")
    with pytest.raises(BackendError, match="paid workspace"):
        await backend.update_check_item("c1", checklist.items[0], due=datetime(2026, 12, 5, tzinfo=UTC))
    with pytest.raises(BackendError, match="Trello returned 400"):  # a rename isn't blamed on the plan
        await backend.update_check_item("c1", checklist.items[0], name="x")


async def test_delete_a_check_item_and_a_checklist() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    await backend.delete_check_item("c1", "i1")
    assert (requests[-1].method, requests[-1].url.path) == ("DELETE", "/1/cards/c1/checkItem/i1")
    await backend.delete_checklist("cl1")
    assert (requests[-1].method, requests[-1].url.path) == ("DELETE", "/1/checklists/cl1")


async def test_update_a_checklist_keeps_its_items_when_the_reply_has_none() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    [checklist] = await backend.checklists("c1")
    updated = await backend.update_checklist(checklist, name="Renamed", pos="bottom")
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/checklists/cl1")
    assert json.loads(requests[-1].content) == {"name": "Renamed", "pos": "bottom"}
    assert updated.name == "Renamed" and updated.items == checklist.items


async def test_delete_an_attachment() -> None:
    requests: list[httpx.Request] = []
    await make_backend(requests).delete_attachment("c1", "at1")
    assert (requests[-1].method, requests[-1].url.path) == ("DELETE", "/1/cards/c1/attachments/at1")


async def test_rename_an_attachment_and_a_refusal_says_trello_doesnt_allow_it() -> None:
    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    [attachment] = await backend.attachments("c1")
    renamed = await backend.rename_attachment("c1", attachment, "better.txt")
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/cards/c1/attachments/at1")
    assert json.loads(requests[-1].content) == {"name": "better.txt"}
    assert renamed.name == "better.txt" and renamed.is_upload  # the reply had no attachment in it: the old, renamed
    for status in (400, 404, 405):
        refusing = make_backend([], status=status)
        with pytest.raises(BackendError, match="Trello doesn't let apps rename attachments"):
            await refusing.rename_attachment("c1", attachment, "better.txt")
    with pytest.raises(BackendError, match="Trello returned 500"):
        await make_backend([], status=500).rename_attachment("c1", attachment, "x")


def download_backend(requests: list[httpx.Request], status: int = 200, content: bytes = b"hello") -> TrelloBackend:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, content=content)

    return TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))


async def test_a_download_goes_to_the_api_host_with_the_bearer_token(tmp_path) -> None:
    requests: list[httpx.Request] = []
    backend = download_backend(requests)
    attachment = await fetch_attachment(backend)
    dest = tmp_path / "saved.txt"
    await backend.download_attachment("c1", attachment, dest)
    request = requests[-1]
    assert str(request.url) == "https://api.trello.com/1/cards/c1/attachments/at1/download/my%20notes.txt"
    assert request.headers["authorization"] == "Bearer ACCESS"  # never the attachment's own host
    assert dest.read_bytes() == b"hello" and [p.name for p in tmp_path.iterdir()] == ["saved.txt"]


async def fetch_attachment(backend: TrelloBackend):
    from tui_trello.models import Attachment

    return Attachment("at1", "my notes.txt", "https://elsewhere.example/notes", is_upload=True,
                      file_name="my notes.txt")


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_download_raises_download_refused_and_leaves_no_file(tmp_path, status) -> None:
    from tui_trello.backend import DownloadRefused

    backend = download_backend([], status=status)
    dest = tmp_path / "saved.txt"
    with pytest.raises(DownloadRefused):
        await backend.download_attachment("c1", await fetch_attachment(backend), dest)
    assert list(tmp_path.iterdir()) == []  # neither the file nor its part file


async def test_a_failed_download_leaves_no_partial_file(tmp_path) -> None:
    dest = tmp_path / "saved.txt"
    backend = download_backend([], status=500)
    with pytest.raises(BackendError, match="500"):
        await backend.download_attachment("c1", await fetch_attachment(backend), dest)
    assert list(tmp_path.iterdir()) == []

    def breaks_midway(request: httpx.Request) -> httpx.Response:
        async def body():
            yield b"hel"
            raise httpx.ReadError("connection lost")

        return httpx.Response(200, content=body())

    broken = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(breaks_midway))
    with pytest.raises(BackendError, match="Could not reach Trello"):
        await broken.download_attachment("c1", await fetch_attachment(broken), dest)
    assert list(tmp_path.iterdir()) == []


async def test_a_download_that_cant_be_written_is_an_error(tmp_path) -> None:
    backend = download_backend([])
    with pytest.raises(BackendError, match="Could not write"):
        await backend.download_attachment("c1", await fetch_attachment(backend), tmp_path / "nowhere" / "x.txt")


async def test_update_a_label_sends_a_json_body_and_a_null_colour_clears() -> None:
    from tui_trello.models import Label

    requests: list[httpx.Request] = []
    backend = make_backend(requests)
    label = Label("lb1", "bug", "red")
    updated = await backend.update_label(label, name="defect", color="sky")
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/labels/lb1")
    assert json.loads(requests[-1].content) == {"name": "defect", "color": "sky"}
    assert (updated.name, updated.color) == ("defect", "sky")  # what Trello answered
    await backend.update_label(label, color=None)
    assert json.loads(requests[-1].content) == {"color": None}
    await backend.update_label(label, name="only")
    assert json.loads(requests[-1].content) == {"name": "only"}


async def test_delete_a_label() -> None:
    requests: list[httpx.Request] = []
    await make_backend(requests).delete_label("lb1")
    assert (requests[-1].method, requests[-1].url.path) == ("DELETE", "/1/labels/lb1")
