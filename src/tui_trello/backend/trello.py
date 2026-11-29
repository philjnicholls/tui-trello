"""Trello REST API backend (https://developer.atlassian.com/cloud/trello/rest/)."""

from __future__ import annotations

import asyncio
import mimetypes
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from tui_trello import when
from tui_trello.backend import BackendError
from tui_trello.models import (
    Attachment,
    Board,
    BoardSnapshot,
    Card,
    CardList,
    CardPreview,
    CheckItem,
    Checklist,
    Comment,
    Label,
    Member,
    Notification,
    Reaction,
    WorkSnapshot,
    sort_boards,
)

API_ROOT = "https://api.trello.com/1"

CHECK_ITEM_FIELDS = "name,state,pos"

ATTACHMENT_FIELDS = "name,url,isUpload,bytes,mimeType,date,fileName"

CARD_FIELDS = ("name,desc,idList,idBoard,labels,idMembers,due,start,dueComplete,pos,url,dateLastActivity,badges,"
               "closed,subscribed")

# What a copied card keeps of the original: everything but its comments.
COPY_KEEPS = "attachments,checklists,customFields,due,start,labels,members,stickers"

SEARCH_LIMIT = 50  # cards asked of each of a search's two requests

# Errors raised before any of the request went out: Trello can't have acted on it. Any other (a read timeout, a
# dropped connection) may come after Trello has.
NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.UnsupportedProtocol,
            httpx.LocalProtocolError, httpx.ProxyError, httpx.InvalidURL)


class TrelloBackend:
    def __init__(self, auth: httpx.Auth, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        """`auth` is an `OAuth2Auth` (tui_trello.auth)."""
        self._http = httpx.AsyncClient(base_url=API_ROOT, auth=auth, timeout=20, transport=transport)

    async def _request(self, method: str, path: str, *, body: dict[str, Any] | None = None,
                       files: dict[str, Any] | None = None, **params: Any) -> Any:
        """`params` go in the query string; `body` is sent as JSON, for text too long for a URL; `files` as a
        multipart upload, given longer to send."""
        timeout = httpx.Timeout(20, write=600) if files else httpx.USE_CLIENT_DEFAULT
        try:
            response = await self._http.request(method, path, params=params, json=body, files=files, timeout=timeout)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            # Only an error before the request went out is sure not to have reached Trello.
            unsure = not isinstance(exc, NOT_SENT)
            raise BackendError(f"Could not reach Trello: {exc}", unsure=unsure) from exc
        if response.status_code == 403 and "unauthorized notification" in response.text:
            raise BackendError("Marking notifications read needs a permission your login doesn't have yet. "
                               "Run `tui-trello login` again.")
        if response.status_code == 401 and "permission" in response.text:
            raise BackendError(f"You don't have access to that on Trello ({path}).")
        if response.status_code == 401:
            raise BackendError("Trello rejected the credentials (401). Run `tui-trello login` again.")
        if response.is_error:
            raise BackendError(f"Trello returned {response.status_code} for {path}: {response.text[:200]}",
                               unsure=response.is_server_error)
        return response.json()

    async def me(self) -> Member:
        return Member.from_api(await self._request("GET", "/members/me", fields="fullName,username"))

    async def boards(self) -> list[Board]:
        data = await self._request("GET", "/members/me/boards", filter="open", fields="name,url,starred")
        return sort_boards(Board.from_api(b) for b in data)

    async def board_snapshot(self, board_id: str) -> BoardSnapshot:
        board, lists, cards, members, labels = await asyncio.gather(
            self._request("GET", f"/boards/{board_id}", fields="name,url,starred"),
            self._request("GET", f"/boards/{board_id}/lists", filter="open", fields="name,idBoard,pos"),
            self._request("GET", f"/boards/{board_id}/cards", filter="open", fields=CARD_FIELDS),
            self._request("GET", f"/boards/{board_id}/members", fields="fullName,username"),
            self._request("GET", f"/boards/{board_id}/labels", fields="name,color"),
        )
        # "open" cards include ones in archived lists, which Trello's own board hides; so do we.
        open_lists = {lst["id"] for lst in lists}
        return BoardSnapshot(
            board=Board.from_api(board),
            lists=sorted((CardList.from_api(lst) for lst in lists), key=lambda lst: lst.pos),
            cards=[Card.from_api(c) for c in cards if c["idList"] in open_lists],
            members={m["id"]: Member.from_api(m) for m in members},
            labels=[Label.from_api(label) for label in labels],
        )

    async def card(self, card_id: str) -> Card:
        # One request: the nested list says whether it is archived, which the card itself doesn't.
        data = await self._request("GET", f"/cards/{card_id}", fields=CARD_FIELDS, list="true", list_fields="closed")
        return Card.from_api(data)

    async def card_preview(self, card_id: str) -> CardPreview:
        """A card, its list, board and members, for showing it without loading its board. Archived cards are
        returned, marked."""
        card = await self._request(
            "GET", f"/cards/{card_id}", fields=CARD_FIELDS, list="true", list_fields="name,closed",
            board="true", board_fields="name,closed", members="true", member_fields="fullName,username")
        card_list, board, members = card["list"], card["board"], card["members"]
        archived = next((what for what, data in (("card", card), ("list", card_list), ("board", board))
                         if data.get("closed")), "")
        return CardPreview(Card.from_api(card), f"{board['name']} › {card_list['name']}",
                           {m["id"]: Member.from_api(m) for m in members}, archived)

    async def board(self, board_id: str) -> Board:
        return Board.from_api(await self._request("GET", f"/boards/{board_id}", fields="name,url,starred"))

    async def my_work(self) -> WorkSnapshot:
        me, cards, boards = await asyncio.gather(
            self._request("GET", "/members/me", fields="fullName,username"),
            self._request("GET", "/members/me/cards", filter="open", fields=CARD_FIELDS),
            self._request("GET", "/members/me/boards", filter="open", fields="name,url,starred", lists="open",
                          list_fields="name,idBoard,pos"),
        )
        lists = {lst["id"]: CardList.from_api(lst) for b in boards for lst in b.get("lists") or ()}
        return WorkSnapshot(
            me=Member.from_api(me),
            cards=[Card.from_api(c) for c in cards if c["idList"] in lists],  # not in archived lists or closed boards
            boards={b["id"]: Board.from_api(b) for b in boards},
            lists=lists,
        )

    async def comments(self, card_id: str) -> list[Comment]:
        # reactions=true isn't in Trello's API reference, but it puts each comment's reactions in, as trello.com
        # asks for them; without it they'd take a request per comment.
        data = await self._request("GET", f"/cards/{card_id}/actions", filter="commentCard", reactions="true")
        return [Comment.from_api(c) for c in data]  # Trello returns newest first

    async def move_card(self, card: Card, list_id: str, pos: str = "top") -> Card:
        data = await self._request("PUT", f"/cards/{card.id}", idList=list_id, pos=pos, fields=CARD_FIELDS)
        return Card.from_api(data)

    async def move_card_to_board(self, card: Card, board_id: str, list_id: str, pos: str = "top") -> Card:
        data = await self._request("PUT", f"/cards/{card.id}", idBoard=board_id, idList=list_id, pos=pos,
                                   fields=CARD_FIELDS)
        return Card.from_api(data)

    async def copy_card(self, card: Card, list_id: str, name: str, pos: str = "top") -> Card:
        body = {"idCardSource": card.id, "idList": list_id, "name": name, "pos": pos, "keepFromSource": COPY_KEEPS}
        return Card.from_api(await self._request("POST", "/cards", body=body, fields=CARD_FIELDS))

    async def create_card(self, list_id: str, name: str, desc: str = "", *, pos: str = "bottom") -> Card:
        body = {"idList": list_id, "name": name, "pos": pos, **({"desc": desc} if desc else {})}
        return Card.from_api(await self._request("POST", "/cards", body=body, fields=CARD_FIELDS))

    async def archive_card(self, card: Card) -> Card:
        data = await self._request("PUT", f"/cards/{card.id}", closed="true", fields=CARD_FIELDS)
        return Card.from_api(data)

    async def delete_card(self, card_id: str) -> None:
        await self._request("DELETE", f"/cards/{card_id}")

    async def lists(self, board_id: str) -> list[CardList]:
        data = await self._request("GET", f"/boards/{board_id}/lists", filter="open", fields="name,idBoard,pos")
        return sorted((CardList.from_api(lst) for lst in data), key=lambda lst: lst.pos)

    async def create_list(self, board_id: str, name: str, pos: str = "bottom") -> CardList:
        body = {"name": name, "idBoard": board_id, "pos": pos}
        return CardList.from_api(await self._request("POST", "/lists", body=body))

    async def rename_list(self, card_list: CardList, name: str) -> CardList:
        return CardList.from_api(await self._request("PUT", f"/lists/{card_list.id}", body={"name": name}))

    async def archive_list(self, card_list: CardList) -> CardList:
        return CardList.from_api(await self._request("PUT", f"/lists/{card_list.id}", closed="true"))

    async def move_list(self, card_list: CardList, pos: str) -> CardList:
        return CardList.from_api(await self._request("PUT", f"/lists/{card_list.id}", pos=pos))

    async def create_board(self, name: str) -> Board:
        return Board.from_api(await self._request("POST", "/boards", body={"name": name}))

    async def close_board(self, board_id: str) -> None:
        await self._request("PUT", f"/boards/{board_id}", closed="true")

    async def set_starred(self, board: Board, starred: bool) -> Board:
        stars = await self._request("GET", "/members/me/boardStars")
        star = next((s for s in stars if s.get("idBoard") == board.id), None)
        if starred and not star:
            await self._request("POST", "/members/me/boardStars", idBoard=board.id, pos="bottom")
        elif not starred and star:
            await self._request("DELETE", f"/members/me/boardStars/{star['id']}")
        return replace(board, starred=starred)

    async def add_comment(self, card_id: str, text: str) -> Comment:
        return Comment.from_api(await self._request("POST", f"/cards/{card_id}/actions/comments", text=text))

    async def edit_comment(self, card_id: str, comment_id: str, text: str) -> None:
        # In the body, like a description: a long comment wouldn't fit in a URL.
        await self._request("PUT", f"/cards/{card_id}/actions/{comment_id}/comments", body={"text": text})

    async def delete_comment(self, card_id: str, comment_id: str) -> None:
        await self._request("DELETE", f"/cards/{card_id}/actions/{comment_id}/comments")

    async def search_cards(self, query: str) -> list[CardPreview]:
        """Cards matching `query` on every board, open ones first, then archived ones. Two requests, since whether
        Trello's search includes archived cards unasked isn't documented: the query as typed, and with `is:archived`.
        The results are merged by card id; if one request fails the other's results do, unless both fail."""
        found = await asyncio.gather(*(
            self._request("GET", "/search", query=q, modelTypes="cards", partial="true", cards_limit=SEARCH_LIMIT,
                          card_fields=CARD_FIELDS, card_board="true", card_list="true")
            for q in (query, f"{query} is:archived")), return_exceptions=True)
        if all(isinstance(result, BaseException) for result in found):
            raise found[0]
        hits: dict[str, CardPreview] = {}
        for result in found:
            if isinstance(result, BaseException):
                continue
            for data in result.get("cards") or ():
                if data["id"] not in hits:
                    hits[data["id"]] = self._search_hit(data)
        return sorted(hits.values(), key=lambda hit: bool(hit.archived))

    @staticmethod
    def _search_hit(data: dict[str, Any]) -> CardPreview:
        """A search result's card, with where it is and what of that is archived (as `card_preview` says it)."""
        card_list, board = data.get("list") or {}, data.get("board") or {}
        archived = next((what for what, part in (("card", data), ("list", card_list), ("board", board))
                         if part.get("closed")), "")
        return CardPreview(Card.from_api(data), f"{board.get('name', '?')} › {card_list.get('name', '?')}", {},
                           archived)

    async def set_description(self, card: Card, desc: str) -> Card:
        data = await self._request("PUT", f"/cards/{card.id}", body={"desc": desc}, fields=CARD_FIELDS)
        return Card.from_api(data)

    async def add_reaction(self, comment_id: str, short_name: str) -> Reaction:
        data = await self._request("POST", f"/actions/{comment_id}/reactions", body={"shortName": short_name})
        return Reaction.from_api(data)

    async def remove_reaction(self, comment_id: str, reaction_id: str) -> None:
        await self._request("DELETE", f"/actions/{comment_id}/reactions/{reaction_id}")

    async def labels(self, board_id: str) -> list[Label]:
        data = await self._request("GET", f"/boards/{board_id}/labels", fields="name,color")
        return [Label.from_api(label) for label in data]

    async def members(self, board_id: str) -> list[Member]:
        data = await self._request("GET", f"/boards/{board_id}/members", fields="fullName,username")
        return [Member.from_api(member) for member in data]

    async def add_label(self, card: Card, label: Label) -> Card:
        await self._request("POST", f"/cards/{card.id}/idLabels", value=label.id)
        return replace(card, labels=(*card.labels, label))

    async def remove_label(self, card: Card, label: Label) -> Card:
        await self._request("DELETE", f"/cards/{card.id}/idLabels/{label.id}")
        return replace(card, labels=tuple(lb for lb in card.labels if lb.id != label.id))

    async def add_member(self, card: Card, member_id: str) -> Card:
        await self._request("POST", f"/cards/{card.id}/idMembers", value=member_id)
        try:
            return await self.card(card.id)  # the reply's shape is undocumented, and Trello may change `subscribed` too
        except BackendError:  # the change is made; don't report it failed
            return replace(card, member_ids=(*card.member_ids, member_id))

    async def remove_member(self, card: Card, member_id: str) -> Card:
        await self._request("DELETE", f"/cards/{card.id}/idMembers/{member_id}")
        try:
            return await self.card(card.id)
        except BackendError:
            return replace(card, member_ids=tuple(m for m in card.member_ids if m != member_id))

    async def set_watching(self, card: Card, watching: bool) -> Card:
        data = await self._request("PUT", f"/cards/{card.id}", subscribed="true" if watching else "false",
                                   fields=CARD_FIELDS)
        return Card.from_api(data)

    async def set_due(self, card: Card, due: datetime | None) -> Card:
        # In the body, so that None goes as a JSON null, which clears the date.
        data = await self._request("PUT", f"/cards/{card.id}", body={"due": when.to_api(due)}, fields=CARD_FIELDS)
        return Card.from_api(data)

    async def set_start(self, card: Card, start: datetime | None) -> Card:
        data = await self._request("PUT", f"/cards/{card.id}", body={"start": when.to_api(start)}, fields=CARD_FIELDS)
        return Card.from_api(data)

    async def set_due_complete(self, card: Card, complete: bool) -> Card:
        data = await self._request("PUT", f"/cards/{card.id}", dueComplete="true" if complete else "false",
                                   fields=CARD_FIELDS)
        return Card.from_api(data)

    async def rename_card(self, card: Card, name: str) -> Card:
        data = await self._request("PUT", f"/cards/{card.id}", body={"name": name}, fields=CARD_FIELDS)
        return Card.from_api(data)

    async def archived_cards(self, board_id: str) -> list[Card]:
        data = await self._request("GET", f"/boards/{board_id}/cards/closed", fields=CARD_FIELDS)
        cards = [Card.from_api(c) for c in data]
        return sorted(cards, key=lambda c: c.last_activity or datetime.min.replace(tzinfo=UTC), reverse=True)

    async def restore_card(self, card: Card) -> Card:
        data = await self._request("PUT", f"/cards/{card.id}", closed="false", fields=CARD_FIELDS)
        return Card.from_api(data)

    async def create_label(self, board_id: str, name: str, color: str | None) -> Label:
        params = {"name": name, "idBoard": board_id}
        if color:
            params["color"] = color
        return Label.from_api(await self._request("POST", "/labels", **params))

    async def checklists(self, card_id: str) -> list[Checklist]:
        data = await self._request("GET", f"/cards/{card_id}/checklists", fields="name,pos",
                                   checkItem_fields=CHECK_ITEM_FIELDS)
        return sorted((Checklist.from_api(c) for c in data), key=lambda c: c.pos)

    async def set_check_item(self, card_id: str, item: CheckItem, checked: bool) -> CheckItem:
        data = await self._request("PUT", f"/cards/{card_id}/checkItem/{item.id}",
                                   state="complete" if checked else "incomplete")
        return CheckItem.from_api(data)

    async def add_check_item(self, checklist_id: str, name: str) -> CheckItem:
        data = await self._request("POST", f"/checklists/{checklist_id}/checkItems", name=name, pos="bottom")
        return CheckItem.from_api(data)

    async def create_checklist(self, card_id: str, name: str) -> Checklist:
        return Checklist.from_api(await self._request("POST", f"/cards/{card_id}/checklists", name=name))

    async def attachments(self, card_id: str) -> list[Attachment]:
        data = await self._request("GET", f"/cards/{card_id}/attachments", fields=ATTACHMENT_FIELDS)
        return [Attachment.from_api(a) for a in data]

    async def attach_file(self, card_id: str, path: Path) -> Attachment:
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise BackendError(f"Could not read {path}: {exc.strerror}") from exc
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        data = await self._request("POST", f"/cards/{card_id}/attachments", files={"file": (path.name, content, mime)},
                                   name=path.name, mimeType=mime)
        return Attachment.from_api(data)

    async def attach_link(self, card_id: str, url: str, name: str = "") -> Attachment:
        params = {"url": url, **({"name": name} if name else {})}
        return Attachment.from_api(await self._request("POST", f"/cards/{card_id}/attachments", **params))

    async def notifications(self) -> list[Notification]:
        # reactions: on a reactionAdded notification, the emoji given. Unlike data, it only comes if named here.
        data = await self._request("GET", "/members/me/notifications", limit=50,
                                   fields="type,unread,date,data,idMemberCreator,reactions",
                                   memberCreator_fields="fullName,username")
        return [Notification.from_api(n) for n in data]  # newest first

    async def mark_notifications_read(self, ids: list[str]) -> None:
        await asyncio.gather(*(self._request("PUT", f"/notifications/{id_}", unread="false") for id_ in ids))

    async def mark_all_notifications_read(self) -> None:
        await self._request("POST", "/notifications/all/read")  # all of them, not only the 50 the app fetched

    async def aclose(self) -> None:
        await self._http.aclose()
