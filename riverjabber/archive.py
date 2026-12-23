"""Slidge's message archive, read in the order in which messages arrived."""

from datetime import UTC, timedelta

from slidge.db.models import ArchivedMessage
from slidge.room.archive import MessageArchive
from slidge.util.util import remove_emoji_variation_selector_16 as bare
from slixmpp import Message
from slixmpp.exceptions import XMPPError
from sqlalchemy import func, or_, select

from .settings import SEND_TIMEOUT


class Archive(MessageArchive):
    """River can deliver a message long after it was written.

    Slidge gives a client what was written after the last message it knows, which
    leaves out such a message. This gives it what arrived after that message.
    """

    def __init__(self, room, store):
        super().__init__(room, store)
        self.new_session = store.session

    def get_all(self, start_date=None, end_date=None, before_id=None, after_id=None,
                ids=(), last_page_n=None, author_resource=None, flip=False):
        message = ArchivedMessage
        query = select(message).where(message.room_id == self.room.id)
        with self.new_session() as orm:
            def position(stanza_id):
                found = orm.scalar(select(message.id).where(
                    message.room_id == self.room.id, message.stanza_id == stanza_id))
                if found is None:
                    raise XMPPError("item-not-found", f"Message {stanza_id} not found")
                return found

            if start_date is not None:
                query = query.where(message.timestamp >= start_date)
            if end_date is not None:
                query = query.where(message.timestamp <= end_date)
            if before_id is not None:
                query = query.where(message.id < position(before_id))
            if after_id is not None:
                query = query.where(message.id > position(after_id))
            if ids:
                query = query.where(message.id.in_([position(i) for i in ids]))
            if author_resource is not None:
                query = query.where(message.author_resource == author_resource)
            if last_page_n is not None:
                query = query.order_by(message.id.desc()).limit(last_page_n)
                messages = list(orm.scalars(query))
                yield from messages if flip else reversed(messages)
            else:
                yield from orm.scalars(
                    query.order_by(message.id.desc() if flip else message.id))

    def versions(self, message_id):
        """A River message and then its edits, as XMPP. Empty if we do not have it."""
        message = ArchivedMessage
        here = select(message).where(message.room_id == self.room.id)
        with self.new_session() as orm:
            original = orm.scalar(here.where(message.legacy_id == message_id))
            if original is None:
                return []
            # Slidge names an edit after either id of the message.
            names = [f"--{i}" for i in (original.legacy_id, original.origin_id) if i]
            edits = orm.scalars(
                here.where(message.stanza_id.startswith("--slidge--correct--"),
                           or_(*(message.stanza_id.endswith(n, autoescape=True) for n in names)))
                .order_by(message.id))
            # Slidge adds the parts as bare XML. Read again, or "fallbacks" stays empty.
            return [Message(xml=m.stanza().xml) for m in (original, *edits)]

    def newest_text(self, message_id):
        """What a message says now, without the quote of a reply. None if unknown."""
        versions = self.versions(message_id)
        if not versions:
            return None
        message = versions[-1]
        return message["reply"].strip_fallback_content() if "reply" in message \
            else message["body"]

    def newest_position(self):
        """The place of the newest message in the order of arrival."""
        with self.new_session() as orm:
            return orm.scalar(select(func.max(ArchivedMessage.id)).where(
                ArchivedMessage.room_id == self.room.id)) or 0

    def gone(self, listed, authors):
        """Messages that should be listed, but are not.

        `authors` is {occupant id: time of their oldest listed message}. Something older
        by the author must be listed, or River dropped them for age, and something newer
        by anyone, or the list may be older than they are. Both the claimed times and the
        order of arrival must agree: a clock can be wrong, and messages can arrive late.
        The archive gives a message from the future its time of arrival, but River drops
        by the claimed time. Returns [(message id, occupant id, position)].
        """
        message = ArchivedMessage
        here = message.room_id == self.room.id
        with self.new_session() as orm:
            known = orm.execute(select(message.id, message.timestamp, message.occupant_id)
                                .where(here, message.legacy_id.in_(listed))).all()
            if not known:
                return []
            recent = here, message.timestamp > min(when for _, when, _ in known)
            found = []
            for m in orm.scalars(select(message).where(
                    *recent, message.legacy_id.is_not(None), message.occupant_id.in_(authors))):
                if m.legacy_id in listed:
                    continue
                # What the user sent from here has the time when sending it was done.
                written = m.timestamp - timedelta(seconds=SEND_TIMEOUT if m.origin_id else 0)
                older = authors[m.occupant_id] < written.replace(tzinfo=UTC) and any(
                    position < m.id and when < written and author == m.occupant_id
                    for position, when, author in known)
                newer = any(position > m.id and when > m.timestamp
                            for position, when, _ in known)
                if older and newer:
                    found.append((m.legacy_id, m.occupant_id, m.id))
            deletions = found and list(orm.scalars(select(message.payload).where(
                *recent, message.payload.contains("urn:xmpp:message-retract:1"))))
            return [f for f in found if not any(f'"{f[0]}"' in d for d in deletions)]

    def is_deleted(self, message_id):
        message = ArchivedMessage
        with self.new_session() as orm:
            return orm.scalar(select(message.id).where(
                message.room_id == self.room.id,
                message.payload.contains("urn:xmpp:message-retract:1"),
                message.payload.contains(f'"{message_id}"')).limit(1)) is not None

    def reactions(self, message_ids=None, occupant_id=None):
        """The reactions we last sent, as {message id: {occupant id: emojis}}."""
        message = ArchivedMessage
        query = select(message.reaction_id, message.occupant_id, message.reaction_emojis).where(
            message.room_id == self.room.id, message.reaction_id.is_not(None))
        if message_ids is not None:
            query = query.where(message.reaction_id.in_(message_ids))
        if occupant_id is not None:
            query = query.where(message.occupant_id == occupant_id)
        sent = {}
        with self.new_session() as orm:
            for message_id, occupant, emojis in orm.execute(query.order_by(message.id)):
                sent.setdefault(message_id, {})[occupant] = {bare(e) for e in emojis or ()}
        return sent
