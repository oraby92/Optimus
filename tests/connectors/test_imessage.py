"""Tests for IMessageConnector — local macOS Messages database connector.

All tests use a temporary SQLite database that mimics the real chat.db schema.
No actual macOS Messages database is required.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import List

import pytest

from ultron.connectors._stubs import Document
from ultron.core.registry import ConnectorRegistry

# ---------------------------------------------------------------------------
# Helper: create a fake chat.db
# ---------------------------------------------------------------------------


def _create_fake_chat_db(db_path: Path) -> None:
    """Populate a SQLite file with the iMessage chat.db schema and sample rows."""
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        "CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT NOT NULL);"
        "CREATE TABLE chat ("
        "  ROWID INTEGER PRIMARY KEY,"
        "  chat_identifier TEXT NOT NULL,"
        "  display_name TEXT"
        ");"
        "CREATE TABLE message ("
        "  ROWID INTEGER PRIMARY KEY,"
        "  text TEXT,"
        "  handle_id INTEGER,"
        "  date INTEGER,"
        "  is_from_me INTEGER DEFAULT 0,"
        "  cache_roomnames TEXT"
        ");"
        "CREATE TABLE chat_message_join ("
        "  chat_id INTEGER,"
        "  message_id INTEGER"
        ");"
        "INSERT INTO handle VALUES (1, '+15550100');"
        "INSERT INTO handle VALUES (2, 'alice@icloud.com');"
        "INSERT INTO chat VALUES (1, '+15550100', 'Alice');"
        "INSERT INTO chat VALUES (2, 'chat123', 'Team Group');"
        "INSERT INTO message VALUES ("
        "  1, 'Hey, are we meeting tomorrow?',"
        "  1, 700000000000000000, 0, NULL"
        ");"
        "INSERT INTO message VALUES ("
        "  2, 'Yes at 3pm!', 1, 700000060000000000, 1, NULL"
        ");"
        "INSERT INTO message VALUES ("
        "  3, 'Group message about project',"
        "  2, 700000120000000000, 0, 'chat123'"
        ");"
        "INSERT INTO chat_message_join VALUES (1, 1);"
        "INSERT INTO chat_message_join VALUES (1, 2);"
        "INSERT INTO chat_message_join VALUES (2, 3);"
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def fake_db(tmp_path: Path) -> Path:
    """Return path to a populated fake chat.db."""
    db_path = tmp_path / "chat.db"
    _create_fake_chat_db(db_path)
    return db_path


@pytest.fixture()
def connector(fake_db: Path):
    """IMessageConnector pointing at the fake DB."""
    from ultron.connectors.imessage import IMessageConnector  # noqa: PLC0415

    return IMessageConnector(db_path=str(fake_db))


# ---------------------------------------------------------------------------
# Test 1 — is_connected returns True when db_path exists
# ---------------------------------------------------------------------------


def test_is_connected(connector) -> None:
    """is_connected() returns True when chat.db exists at the configured path."""
    assert connector.is_connected() is True


# ---------------------------------------------------------------------------
# Test 2 — is_connected returns False for a missing file
# ---------------------------------------------------------------------------


def test_not_connected_missing_db() -> None:
    """is_connected() returns False when the database file does not exist."""
    from ultron.connectors.imessage import IMessageConnector  # noqa: PLC0415

    conn = IMessageConnector(db_path="/nonexistent/path/chat.db")
    assert conn.is_connected() is False


# ---------------------------------------------------------------------------
# Test 3 — sync yields all 3 messages with correct source and doc_type
# ---------------------------------------------------------------------------


def test_sync_yields_messages(connector) -> None:
    """sync() yields one Document per non-NULL message (3 total)."""
    docs: List[Document] = list(connector.sync())
    assert len(docs) == 3
    for doc in docs:
        assert doc.source == "imessage"
        assert doc.doc_type == "message"


# ---------------------------------------------------------------------------
# Test 4 — sync_message_content checks specific text is present
# ---------------------------------------------------------------------------


def test_sync_message_content(connector) -> None:
    """sync() surfaces the exact message text in each Document's content."""
    docs: List[Document] = list(connector.sync())
    contents = {d.content for d in docs}
    assert "Hey, are we meeting tomorrow?" in contents
    assert "Yes at 3pm!" in contents
    assert "Group message about project" in contents


# ---------------------------------------------------------------------------
# Test 5 — sync sets author to handle identifier for received messages
# ---------------------------------------------------------------------------


def test_sync_sets_author(connector) -> None:
    """Received messages use the handle identifier; sent messages use 'me'."""
    docs: List[Document] = list(connector.sync())

    # Message 1 is received from handle +15550100
    msg1 = next(d for d in docs if d.doc_id == "imessage:1")
    assert msg1.author == "+15550100"

    # Message 2 is sent by me
    msg2 = next(d for d in docs if d.doc_id == "imessage:2")
    assert msg2.author == "me"

    # Message 3 is received from handle alice@icloud.com
    msg3 = next(d for d in docs if d.doc_id == "imessage:3")
    assert msg3.author == "alice@icloud.com"


# ---------------------------------------------------------------------------
# Test 6 — disconnect sets connected flag to False
# ---------------------------------------------------------------------------


def test_disconnect(connector) -> None:
    """disconnect() marks the connector as disconnected."""
    # Initially the DB file exists, so is_connected is True
    assert connector.is_connected() is True
    connector.disconnect()
    # _connected flag is cleared; is_connected still checks file existence
    assert connector._connected is False


# ---------------------------------------------------------------------------
# Test 7 — mcp_tools returns exactly 2 tool specs
# ---------------------------------------------------------------------------


def test_mcp_tools(connector) -> None:
    """mcp_tools() returns exactly 2 tools with the expected names."""
    tools = connector.mcp_tools()
    names = {t.name for t in tools}
    assert len(tools) == 2
    assert "imessage_search_messages" in names
    assert "imessage_get_conversation" in names


# ---------------------------------------------------------------------------
# Test 8 — ConnectorRegistry contains "imessage" after import
# ---------------------------------------------------------------------------


def test_registry() -> None:
    """IMessageConnector is registered and retrievable via ConnectorRegistry."""
    from ultron.connectors.imessage import IMessageConnector  # noqa: PLC0415

    ConnectorRegistry.register_value("imessage", IMessageConnector)
    assert ConnectorRegistry.contains("imessage")
    cls = ConnectorRegistry.get("imessage")
    assert cls.connector_id == "imessage"


# ---------------------------------------------------------------------------
# Test 9 — text that is only in attributedBody (macOS Ventura and later)
# ---------------------------------------------------------------------------

_BODY_HEAD = (
    b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString"
    b"\x00\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84"
)
_BODY_TAIL = (
    b"\x86\x84\x02iI\x01\x05\x92\x84\x84\x84\x0cNSDictionary\x00\x94\x84\x01i\x01"
)


def _attributed_body(text: str, *, mutable: bool = False) -> bytes:
    """Build an attributedBody blob the way Messages writes it."""
    raw = text.encode("utf-8")
    if len(raw) < 0x80:
        length = bytes([len(raw)])
    elif len(raw) < 0x8000:
        length = b"\x81" + len(raw).to_bytes(2, "little")
    else:
        length = b"\x82" + len(raw).to_bytes(4, "little")
    name = b"\x08NSString\x01\x94"
    if mutable:
        name = b"\x0fNSMutableString\x01\x84\x84\x08NSString\x01\x95"
    return _BODY_HEAD + name + b"\x84\x01+" + length + raw + _BODY_TAIL


@pytest.mark.parametrize("mutable", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "See you at 8",
        "Schöne Grüße 🎉",
        "+1",
        "a" * 127,
        "é" * 64,
        "b" * 300,
        "c" * 40000,
    ],
)
def test_sync_reads_attributed_body(fake_db: Path, text: str, mutable: bool) -> None:
    """A message with NULL text gets its text from attributedBody."""
    from ultron.connectors.imessage import IMessageConnector  # noqa: PLC0415

    body = _attributed_body(text, mutable=mutable)
    with sqlite3.connect(str(fake_db)) as conn:
        conn.execute("ALTER TABLE message ADD COLUMN attributedBody BLOB")
        conn.execute("UPDATE message SET text = NULL, attributedBody = ?", (body,))
        # The text column wins when both are set
        conn.execute("UPDATE message SET text = 'plain' WHERE ROWID = 1")
    conn.close()

    docs = list(IMessageConnector(db_path=str(fake_db)).sync())

    assert [d.content for d in docs] == ["plain", text, text]


@pytest.mark.parametrize(
    "body",
    [
        None,
        b"",
        b"not a typedstream",
        _attributed_body("\ufffc"),
        _attributed_body("cut off")[: len(_BODY_HEAD) + 18],
    ],
)
def test_sync_skips_messages_without_text(fake_db: Path, body) -> None:
    """Attachments without a caption and unreadable bodies yield nothing."""
    from ultron.connectors.imessage import IMessageConnector  # noqa: PLC0415

    with sqlite3.connect(str(fake_db)) as conn:
        conn.execute("ALTER TABLE message ADD COLUMN attributedBody BLOB")
        conn.execute("UPDATE message SET text = NULL, attributedBody = ?", (body,))
    conn.close()

    assert list(IMessageConnector(db_path=str(fake_db)).sync()) == []
