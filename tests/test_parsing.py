"""Tests for pure parsing functions extracted from the gateway."""

from riverjabber import (
    _parse_room_list_output,
    _apply_reply_to,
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
