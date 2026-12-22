import pytest

from .stand_in import known_bug, wait_for


@pytest.fixture
def cake(room, river):
    """A message from bob, as alice sees it."""
    river.write(river.owner, "I made cake")
    return room.message("I made cake")


def in_river(river, text="I made cake"):
    """The emojis on a message in River, with the nicknames of who reacted."""
    state = river.state()
    message = next(m for m in state.messages.values() if m["content"] == text)
    return {emoji: {state.members[key]["nickname"] for key in keys}
            for emoji, keys in message["reactors"].items()}


def carol_reacts(river, message, emoji):
    river.do("react", message_id=message["id"], author=river.carol["key"], emoji=emoji)


@known_bug
def test_reactions_are_credited_to_the_people_who_reacted(room, river, cake):
    carol_reacts(river, cake, "👍")
    room.settle()
    assert room.reactions("I made cake") == {f"carol.{river.carol['id']}": {"👍"}}


@known_bug
def test_your_own_reaction_counts_once(room, river, cake):
    room.react(cake, "👍")
    assert wait_for(lambda: in_river(river))
    room.settle()
    assert room.reactions("I made cake") == {room.nick: {"👍"}}


def test_your_reaction_reaches_river(room, river, cake):
    room.react(cake, "👍")
    assert wait_for(lambda: in_river(river) == {"👍": {"alice"}})


@known_bug
def test_removing_one_of_your_emojis_keeps_the_others(room, river, cake):
    room.react(cake, "👍", "😂")
    assert wait_for(lambda: len(in_river(river)) == 2)
    room.react(cake, "😂")
    assert wait_for(lambda: in_river(river) == {"😂": {"alice"}}, 1)


def test_removing_all_your_emojis_works(room, river, cake):
    room.react(cake, "👍", "😂")
    assert wait_for(lambda: len(in_river(river)) == 2)
    room.react(cake)
    assert wait_for(lambda: in_river(river) == {})


@known_bug
def test_removing_all_your_emojis_works_after_a_gateway_restart(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    river.write(river.owner, "I made cake")
    cake = room.message("I made cake")
    room.react(cake, "👍")
    assert wait_for(lambda: in_river(river))
    own_gateway.restart()
    room.enter()
    room.react(cake)
    assert wait_for(lambda: in_river(river) == {}, 1)


@known_bug
def test_reactions_from_before_the_gateway_started_have_the_right_names(alice, river):
    number = river.write(river.owner, "I made cake")
    carol_reacts(river, {"id": number}, "👍")
    room = alice.join(river)
    room.settle()
    assert wait_for(lambda: room.reactions("I made cake"))
    assert room.reactions("I made cake") == {f"carol.{river.carol['id']}": {"👍"}}


@known_bug
def test_your_heart_joins_other_peoples_hearts(room, river, cake):
    carol_reacts(river, cake, "❤️")
    room.settle()
    room.react(cake, "❤️")
    assert wait_for(lambda: sum(map(len, in_river(river).values())) == 2)
    assert in_river(river) == {"❤️": {"carol", "alice"}}
