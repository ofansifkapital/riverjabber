"""Gajim as a scripted test client. Runs in Gajim's Flatpak sandbox, see lab.py.

Each request on the socket LAB_SOCKET is a JSON list: a function here and its arguments.
"""

import json
import os
import socket
import sys
import threading
import traceback

from gi.repository import GLib, Gtk


def everything_in(widget):
    yield widget
    child = widget.get_first_child()
    while child:
        yield from everything_in(child)
        child = child.get_next_sibling()


def texts(widget):
    """All texts that WIDGET shows."""
    found = []
    for part in everything_in(widget):
        if part.get_mapped() and isinstance(part, Gtk.Label):
            found.append(part.get_text())
        elif part.get_mapped() and isinstance(part, Gtk.TextView):
            text = part.get_buffer()
            found.append(text.get_text(*text.get_bounds(), False))
    return [text for text in found if text]


def rows():
    from gajim.gtk.conversation.rows.message import MessageRow
    view = app().window.get_chat_stack().get_chat_control().get_conversation_view()
    return [part for part in everything_in(view) if isinstance(part, MessageRow)]


def app():
    from gajim.common import app
    return app


def room_module():
    return app().get_client("lab").get_module("MUC")


def ready():
    return app().window is not None and bool(app().window.get_chat_stack())


def connect(name, port):
    from nbxmpp.protocol import JID
    from nbxmpp.const import ConnectionProtocol, ConnectionType
    for window in Gtk.Window.list_toplevels():
        if window is not app().window:
            window.close()  # the welcome window, which would hide the chat
    app().window.set_default_size(1090, 790)
    app().settings.set_app_setting("use_keyring", False)
    app().settings.set_app_setting("check_for_update", False)
    app().app.create_account(
        "lab", JID.from_string(f"{name}@localhost"), "lab", None,
        (f"127.0.0.1:{port}", ConnectionProtocol.TCP, ConnectionType.PLAIN))
    app().settings.set_account_setting("lab", "confirm_unencrypted_connection", False)
    app().app.enable_account("lab")


def connected():
    return app().account_is_available("lab")


def join(room):
    from nbxmpp.protocol import JID
    room_module().join(JID.from_string(room), nick="me")
    app().window.add_group_chat("lab", JID.from_string(room), select=True)


def chat(address):
    from nbxmpp.protocol import JID
    app().window.add_chat("lab", JID.from_string(address), "contact", select=True)


def show_room(room):
    from nbxmpp.protocol import JID
    app().window.add_group_chat("lab", JID.from_string(room), select=True)


def shown():
    """The texts of each message on screen, the sender and time included."""
    return [texts(row) for row in rows()]


def send(text):
    app().window.get_chat_stack().get_message_input().insert_text(text)
    app().window.activate_action("win.send-message", None)


def message(text):
    """The message on screen that says TEXT, from Gajim's archive."""
    [row] = [row for row in rows() if texts(row)[-1] == text]
    return app().storage.archive.get_message_with_pk(row.pk)


def reply(text, answer):
    app().window.activate_action("win.reply", GLib.Variant("u", message(text).pk))
    send(answer)


def edit(text, new_text):
    app().window.activate_action("win.edit-message", GLib.Variant("u", message(text).pk))
    app().window.get_chat_stack().get_message_input().get_buffer().set_text("")
    send(new_text)


def delete(text):
    """Choose "Retract…" in the menu of a message. Then `confirm` it."""
    from gajim.gtk import menus
    contact = app().window.get_chat_stack().get_chat_control().contact
    menu = menus._get_retract_param(contact, message(text))
    app().window.activate_action("win.retract-message", menu.to_variant())


def confirm():
    """Press "Retract" in the window that asks. False if it is not there yet."""
    for window in Gtk.Window.list_toplevels():
        for part in everything_in(window):
            if isinstance(part, Gtk.Button) and texts(part) == ["Retract"]:
                part.emit("clicked")
                return True
    return False


def picture(path):
    window = app().window
    snapshot = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(window).snapshot(
        snapshot, window.get_width(), window.get_height())
    window.get_renderer().render_texture(snapshot.to_node(), None).save_to_png(path)


def answer(request):
    try:
        function, *arguments = json.loads(request)
        return {"result": globals()[function](*arguments)}
    except Exception:
        return {"error": traceback.format_exc()}


def serve():
    server = socket.socket(socket.AF_UNIX)
    server.bind(os.environ["LAB_SOCKET"])
    server.listen()
    while True:
        connection = server.accept()[0]
        with connection:
            request, done, reply = connection.makefile().read(), threading.Event(), {}

            def on_main_thread():
                reply.update(answer(request))
                done.set()

            GLib.idle_add(on_main_thread)
            done.wait()
            connection.sendall(json.dumps(reply).encode())


if __name__ == "__main__":  # Gajim's helper processes load this file again
    threading.Thread(target=serve, daemon=True).start()
    from gajim.main import run
    sys.argv = ["gajim", "--user-profile", "lab"]
    run()
