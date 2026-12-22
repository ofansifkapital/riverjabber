"""Slidge's message archive, read in the order in which messages arrived."""

from slidge.db.models import ArchivedMessage
from slidge.room.archive import MessageArchive
from slixmpp.exceptions import XMPPError
from sqlalchemy import or_, select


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

    def newest_text(self, message_id):
        """What a River message says after its last edit, or None if we do not have it."""
        message = ArchivedMessage
        edits = f"--slidge--correct--%--{message_id}"  # how Slidge names them
        with self.new_session() as orm:
            return orm.scalar(
                select(message.body)
                .where(message.room_id == self.room.id,
                       or_(message.legacy_id == message_id, message.stanza_id.like(edits)))
                .order_by(message.id.desc()).limit(1))
