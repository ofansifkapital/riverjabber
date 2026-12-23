import time

import pytest

from .stand_in import NS, wait_for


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


def carol_reacts(river, message, emoji, change="react"):
    river.do(change, message_id=message["id"], author=river.carol["key"], emoji=emoji)


def updates(room, nick):
    """Every update of someone's reactions that reached the client, in order."""
    return [{r.text for r in reactions.findall("react:reaction", NS)}
            for e in room.client.inbox if e.get("from") == f"{room.address}/{nick}"
            for reactions in e.findall("react:reactions", NS)]


def test_reactions_are_credited_to_the_people_who_reacted(room, river, cake):
    carol_reacts(river, cake, "👍")
    room.settle()
    assert room.reactions("I made cake") == {f"carol.{river.carol['id']}": {"👍"}}


def test_your_own_reaction_counts_once(room, river, cake):
    room.react(cake, "👍")
    assert wait_for(lambda: in_river(river))
    room.settle()
    assert room.reactions("I made cake") == {room.nick: {"👍"}}


def test_your_reaction_reaches_river(room, river, cake):
    room.react(cake, "👍")
    assert wait_for(lambda: in_river(river) == {"👍": {"alice"}})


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


def test_reactions_from_before_the_gateway_started_have_the_right_names(alice, river):
    number = river.write(river.owner, "I made cake")
    carol_reacts(river, {"id": number}, "👍")
    room = alice.join(river)
    room.settle()
    assert wait_for(lambda: room.reactions("I made cake"))
    assert room.reactions("I made cake") == {f"carol.{river.carol['id']}": {"👍"}}


def test_your_heart_joins_other_peoples_hearts(room, river, cake):
    carol_reacts(river, cake, "❤️")
    room.settle()
    room.react(cake, "❤️")
    assert wait_for(lambda: sum(map(len, in_river(river).values())) == 2)
    assert in_river(river) == {"❤️": {"carol", "alice"}}


def test_your_client_counts_everyones_hearts_together(room, river, cake):
    carol_reacts(river, cake, "❤️")
    room.react(cake, "❤️")
    carol = f"carol.{river.carol['id']}"
    assert wait_for(lambda: len(room.reactions("I made cake")) == 2)
    assert room.reactions("I made cake") == {carol: {"❤️"}, room.nick: {"❤️"}}


def test_your_own_heart_is_spelled_as_in_rivers_picker(room, river, cake):
    room.react(cake, "❤️", "👍", "🇬🇧", "🐻‍❄️")
    assert wait_for(lambda: len(in_river(river)) == 4)
    assert set(in_river(river)) == {"❤️", "👍", "🇬🇧", "🐻‍❄️"}


def test_someone_who_takes_a_reaction_back_keeps_their_others(room, river, cake):
    carol = f"carol.{river.carol['id']}"
    carol_reacts(river, cake, "👍")
    carol_reacts(river, cake, "😂")
    room.settle()
    assert room.reactions("I made cake") == {carol: {"👍", "😂"}}
    carol_reacts(river, cake, "👍", "unreact")
    room.settle()
    assert room.reactions("I made cake") == {carol: {"😂"}}
    carol_reacts(river, cake, "😂", "unreact")
    room.settle()
    assert room.reactions("I made cake") == {}


@pytest.mark.parametrize("why", ["refused", "gone"])
def test_a_reaction_river_refuses_is_not_shown_as_done(room, river, cake, why):
    room.react(cake, "👍")
    assert wait_for(lambda: room.reactions("I made cake") == {room.nick: {"👍"}})
    if why == "refused":
        river.make_trouble(react="refuse")
    else:  # riverctl reports success, but nothing changes
        river.do("prune", message_id=cake["id"])
    before = len(room.client.inbox)
    cake["reactions"][room.nick] = {"👍", "😂"}  # jabber.el stores it at once
    room.react(cake, "👍", "😂")
    assert wait_for(lambda: [e for e in room.client.inbox[before:] if e.get("type") == "error"])
    room.settle()
    assert room.reactions("I made cake") == {room.nick: {"👍"}}


def test_your_quick_reactions_do_not_come_back(room, river, cake):
    river.make_trouble(late_echo=1)
    room.react(cake, "👍")
    room.react(cake, "😂")
    room.react(cake, "😂", "🎉")
    assert wait_for(lambda: set(in_river(river)) == {"😂", "🎉"})
    time.sleep(4)  # the gateway also looks for missed changes
    room.settle()
    assert updates(room, room.nick) == [{"👍"}, {"😂"}, {"😂", "🎉"}]


def test_your_reaction_from_another_river_client_shows(room, river, cake):
    river.do("react", message_id=cake["id"], author=room.me["key"], emoji="👍")
    assert wait_for(lambda: room.reactions("I made cake"), 5) == {room.nick: {"👍"}}


def test_a_reaction_that_the_stream_missed_still_shows(room, river, cake):
    time.sleep(4)  # until the gateway has looked for what its new stream missed
    river.make_trouble(stuck_after_next=True)
    river.write(river.owner, "Anyone?")
    room.message("Anyone?")
    carol_reacts(river, cake, "👍")
    assert wait_for(lambda: room.reactions("I made cake"), 5) \
        == {f"carol.{river.carol['id']}": {"👍"}}


def test_a_reaction_is_sent_once_also_after_a_gateway_restart(own_gateway):
    river = own_gateway.new_river_room()
    room = own_gateway.client("alice").join(river)
    river.write(river.owner, "I made cake")
    cake = room.message("I made cake")
    bob = f"bob.{river.owner['id']}"
    river.do("react", message_id=cake["id"], author=river.owner["key"], emoji="❤️")
    room.react(cake, "❤️")
    assert wait_for(lambda: len(room.reactions("I made cake")) == 2, 5)
    own_gateway.restart()
    room.enter()
    time.sleep(3)  # the gateway looks for missed changes
    room.settle()
    assert len(updates(room, bob)) == len(updates(room, room.nick)) == 1


def test_reactions_from_while_you_were_away_arrive(room, river, cake):
    room.leave()
    carol_reacts(river, cake, "👍")
    room.while_away(river.owner, "It is gone")
    room.enter()
    assert room.reactions("I made cake") == {f"carol.{river.carol['id']}": {"👍"}}
