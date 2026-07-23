"""Tests for pure parsing functions extracted from the gateway."""

from riverjabber import (
    _parse_room_list_output,
    _parse_room_list_json,
    _apply_reply_to,
    _parse_stream_event,
    _parse_owner_key_from_invite_output,
)


# ---------------------------------------------------------------------------
# _parse_room_list_output
# ---------------------------------------------------------------------------

def test_parse_single_room():
    output = """\
Room: Freenet
  Owner key: 4uNUKFzZQCnzo4K2ecZ16cMsYEEfoaRS35z6exEsbvm4
"""
    result = _parse_room_list_output(output)
    assert result == [
        ("4uNUKFzZQCnzo4K2ecZ16cMsYEEfoaRS35z6exEsbvm4", "Freenet"),
    ]


def test_parse_multiple_rooms():
    output = """\
Room: Freenet
  Owner key: 4uNUKFzZQCnzo4K2ecZ16cMsYEEfoaRS35z6exEsbvm4
Room: Off Topic
  Owner key: DBn1JuVWAsJwXjmnNgDwsTS5sjkhW5jWAxGTnJ1WXJ5
"""
    result = _parse_room_list_output(output)
    assert len(result) == 2
    assert result[0][1] == "Freenet"
    assert result[1][1] == "Off Topic"


def test_parse_room_list_empty():
    assert _parse_room_list_output("") == []


def test_parse_room_list_no_rooms():
    assert _parse_room_list_output("No rooms found.") == []


def test_parse_room_with_contract_key():
    """Contract key lines are ignored; only owner key matters."""
    output = """\
Room: Freenet
  Owner key: 4uNUKFzZQCnzo4K2ecZ16cMsYEEfoaRS35z6exEsbvm4
  Contract key: 7Z8Nf1Fx5WsGRfc1AzH23bQBXDhmQFt8FgAKGw9poWXN
"""
    result = _parse_room_list_output(output)
    assert len(result) == 1
    assert result[0] == (
        "4uNUKFzZQCnzo4K2ecZ16cMsYEEfoaRS35z6exEsbvm4", "Freenet"
    )


def test_parse_room_list_owner_key_case_variations():
    """'Owner key:', 'Room owner key:', 'room owner key:' should all work."""
    output = """\
Room: Test
  Room owner key: AbCdEf12345
"""
    result = _parse_room_list_output(output)
    assert result == [("AbCdEf12345", "Test")]


# ---------------------------------------------------------------------------
# _parse_room_list_json (ADR-022)
# ---------------------------------------------------------------------------

def test_parse_room_list_json_single_room():
    """Parse a single room with self_member_id (ADR-022)."""
    output = '[{"name": "Freenet", "owner_key": "4uNUKFzZQCnzo4K2ecZ16cMsYEEfoaRS35z6exEsbvm4", "contract_key": "7Z8Nf1Fx5WsGRfc1AzH23bQBXDhmQFt8FgAKGw9poWXN", "self_member_id": "XZH7MX7Wabcdef", "signing_key_source": "stored"}]'
    result = _parse_room_list_json(output)
    assert len(result) == 1
    assert result[0] == (
        "4uNUKFzZQCnzo4K2ecZ16cMsYEEfoaRS35z6exEsbvm4",
        "Freenet",
        "XZH7MX7Wabcdef",
    )


def test_parse_room_list_json_multiple_rooms():
    """Parse multiple rooms, each with its own self_member_id."""
    output = '''[
        {"name": "Freenet", "owner_key": "KeyAAA", "contract_key": "CK1", "self_member_id": "MemAAA", "signing_key_source": "stored"},
        {"name": "Off Topic", "owner_key": "KeyBBB", "contract_key": "CK2", "self_member_id": "MemBBB", "signing_key_source": "stored"}
    ]'''
    result = _parse_room_list_json(output)
    assert len(result) == 2
    assert result[0][1] == "Freenet"
    assert result[0][2] == "MemAAA"
    assert result[1][1] == "Off Topic"
    assert result[1][2] == "MemBBB"


def test_parse_room_list_json_empty():
    """Empty room list (no rooms joined)."""
    assert _parse_room_list_json("[]") == []


def test_parse_room_list_json_missing_self_member_id():
    """Older riverctl without self_member_id — field is None."""
    output = '[{"name": "Test", "owner_key": "Key123", "contract_key": "CK"}]'
    result = _parse_room_list_json(output)
    assert len(result) == 1
    assert result[0] == ("Key123", "Test", None)


def test_parse_room_list_json_null_self_member_id():
    """Explicit null self_member_id (e.g. not a member of the room)."""
    output = '[{"name": "Test", "owner_key": "Key123", "contract_key": "CK", "self_member_id": null, "signing_key_source": "stored"}]'
    result = _parse_room_list_json(output)
    assert len(result) == 1
    assert result[0][2] is None


# ---------------------------------------------------------------------------
# _apply_reply_to
# ---------------------------------------------------------------------------

def test_reply_to_adds_prefix():
    content = "Hello back"
    reply_to = {"preview": "Original message"}
    result = _apply_reply_to(content, reply_to)
    assert result == "> Original message\n\nHello back"


def test_reply_to_no_reply():
    content = "Just a message"
    result = _apply_reply_to(content, None)
    assert result == "Just a message"


def test_reply_to_empty_preview():
    content = "Hello"
    reply_to = {"preview": ""}
    result = _apply_reply_to(content, reply_to)
    assert result == "Hello"


def test_reply_to_no_preview_key():
    content = "Hello"
    reply_to = {"something_else": "value"}
    result = _apply_reply_to(content, reply_to)
    assert result == "Hello"


# ---------------------------------------------------------------------------
# _parse_owner_key_from_invite_output
# ---------------------------------------------------------------------------

def test_parse_owner_key():
    output = "Invite accepted.\nOwner key: MyOwnerKey123\n"
    assert _parse_owner_key_from_invite_output(output) == "MyOwnerKey123"


def test_parse_room_owner_key():
    output = "Invite accepted.\nRoom owner key: AnotherKey456\n"
    assert _parse_owner_key_from_invite_output(output) == "AnotherKey456"


def test_parse_owner_key_not_found():
    output = "Invite accepted.\nWelcome to the room!\n"
    assert _parse_owner_key_from_invite_output(output) is None


def test_parse_owner_key_empty_output():
    assert _parse_owner_key_from_invite_output("") is None


# ---------------------------------------------------------------------------
# _parse_stream_event
# ---------------------------------------------------------------------------

def test_parse_stream_event_basic_message():
    """A normal type:"message" event with all fields present."""
    data = {
        "type": "message",
        "message_id": "1571083066883263764",
        "author": "XZH7MX7W",
        "nickname": "alice",
        "content": "Hello world",
        "edited": False,
        "reactions": {},
        "reply_to": None,
    }
    event_type, msg_id, content, author, nick, reactions = _parse_stream_event(data)
    assert event_type == "message"
    assert msg_id == "1571083066883263764"
    assert content == "Hello world"
    assert author == "XZH7MX7W"
    assert nick == "alice"
    assert reactions == {}


def test_parse_stream_event_negative_message_id():
    """River message_ids are signed i64 — roughly half are negative."""
    data = {
        "type": "message",
        "message_id": "-42",
        "author": "ABC123",
        "nickname": "bob",
        "content": "Negative id",
    }
    _, msg_id, _, _, _, _ = _parse_stream_event(data)
    assert msg_id == "-42"


def test_parse_stream_event_no_type_defaults_to_message():
    """Events without a type field default to "message"."""
    data = {"message_id": "123", "author": "KEY", "content": "hi"}
    event_type, _, _, _, _, _ = _parse_stream_event(data)
    assert event_type == "message"


def test_parse_stream_event_no_message_id():
    """Events without message_id get None (e.g. system events)."""
    data = {"type": "message", "author": "KEY", "content": "joined the room"}
    _, msg_id, _, _, _, _ = _parse_stream_event(data)
    assert msg_id is None


def test_parse_stream_event_reply_to():
    """Reply events get the quoted preview prepended."""
    data = {
        "type": "message",
        "message_id": "999",
        "author": "KEY",
        "nickname": "carol",
        "content": "I agree",
        "reply_to": {"author": "BOB", "preview": "Original point"},
    }
    _, _, content, _, _, _ = _parse_stream_event(data)
    assert content == "> Original point\n\nI agree"


def test_parse_stream_event_edit_type():
    """type:"edit" events are parsed and returned (ADR-023 handles them)."""
    data = {
        "type": "edit",
        "message_id": "777",
        "author": "KEY",
        "nickname": "dave",
        "content": "Edited content",
        "edited": True,
    }
    event_type, msg_id, content, author, nick, _ = _parse_stream_event(data)
    assert event_type == "edit"
    assert msg_id == "777"
    assert content == "Edited content"
    assert author == "KEY"
    assert nick == "dave"


def test_parse_stream_event_delete_type():
    """type:"delete" events are parsed and returned (future work)."""
    data = {
        "type": "delete",
        "message_id": "777",
        "author": "KEY",
        "timestamp": "2026-07-21T12:00:00Z",
    }
    event_type, msg_id, content, _, _, _ = _parse_stream_event(data)
    assert event_type == "delete"
    assert msg_id == "777"
    assert content == ""  # delete events have no content


def test_parse_stream_event_unknown_type():
    """Unknown future types are returned as-is for forward compatibility."""
    data = {
        "type": "future_event",
        "message_id": "555",
        "author": "KEY",
        "content": "",
    }
    event_type, _, _, _, _, _ = _parse_stream_event(data)
    assert event_type == "future_event"


def test_parse_stream_event_reaction_type():
    """type:"reaction" events are parsed with reactions dict (ADR-024)."""
    data = {
        "type": "reaction",
        "message_id": "-2311647350182800868",
        "author": "MAOKOLK5",
        "nickname": "mynickname",
        "reactions": {"👍": 1},
        "room": "JCAh8UePoF7xWtEtDG2Q4kPx4G8n1qdzao6qdsxbEXhL",
        "timestamp": "2026-07-23T10:02:25.731+00:00",
    }
    event_type, msg_id, content, author, nick, reactions = _parse_stream_event(data)
    assert event_type == "reaction"
    assert msg_id == "-2311647350182800868"
    assert content == ""  # reaction events have no content
    assert author == "MAOKOLK5"
    assert nick == "mynickname"
    assert list(reactions.keys()) == ["👍"]


def test_parse_stream_event_reaction_empty():
    """type:"reaction" with empty reactions (last reaction removed)."""
    data = {
        "type": "reaction",
        "message_id": "123",
        "author": "KEY",
        "reactions": {},
    }
    _, _, _, _, _, reactions = _parse_stream_event(data)
    assert reactions == {}


def test_parse_stream_event_message_with_reactions():
    """type:"message" events carry initial reactions snapshot (ADR-024 §1b)."""
    data = {
        "type": "message",
        "message_id": "999",
        "author": "KEY",
        "nickname": "alice",
        "content": "Hello",
        "reactions": {"👍": 2, "❤️": 1},
    }
    _, _, _, _, _, reactions = _parse_stream_event(data)
    assert set(reactions.keys()) == {"👍", "❤️"}
    assert reactions["👍"] == 2
    assert reactions["❤️"] == 1


def test_parse_stream_event_missing_author():
    """Missing author defaults to 'Unknown'."""
    data = {"type": "message", "message_id": "1", "content": "hi"}
    _, _, _, author, _, _ = _parse_stream_event(data)
    assert author == "Unknown"


def test_parse_stream_event_missing_nickname():
    """Missing nickname defaults to empty string."""
    data = {"type": "message", "message_id": "1", "author": "KEY", "content": "hi"}
    _, _, _, _, nick, _ = _parse_stream_event(data)
    assert nick == ""
