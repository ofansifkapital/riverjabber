#!/usr/bin/env python3
"""Press real keys and click in a program on a virtual screen.

    DISPLAY=:77 python3 lab/screen.py ACTION...

    key C-x              press a key; C- M- S- are Control, Alt and Shift
    type "some text"     write
    click X Y [BUTTON]   click there; 3 is the right button
    move X Y             move the pointer there
    wait SECONDS
"""

import ctypes
import sys
import time

MODIFIERS = {"C": "Control_L", "M": "Alt_L", "S": "Shift_L"}
KEYS = {"RET": "Return", "TAB": "Tab", "ESC": "Escape", "SPC": "space", "BS": "BackSpace"}
RETURN = 0xFF0D

pointer, number, whole = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int
x11, xtst = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6")
x11.XOpenDisplay.restype = pointer
x11.XStringToKeysym.restype = x11.XkbKeycodeToKeysym.restype = number
x11.XKeysymToKeycode.restype = ctypes.c_ubyte
x11.XKeysymToKeycode.argtypes = [pointer, number]
x11.XkbKeycodeToKeysym.argtypes = [pointer, ctypes.c_ubyte, whole, whole]
x11.XSync.argtypes = [pointer, whole]
xtst.XTestFakeKeyEvent.argtypes = [pointer, ctypes.c_uint, whole, number]
xtst.XTestFakeButtonEvent.argtypes = [pointer, ctypes.c_uint, whole, number]
xtst.XTestFakeMotionEvent.argtypes = [pointer, whole, whole, whole, number]


def symbol(name):
    return x11.XStringToKeysym(name.encode())


def press(display, key, modifiers=()):
    code = x11.XKeysymToKeycode(display, key)
    if not code:
        sys.exit(f"This keyboard has no key for {chr(key)!r}")
    if x11.XkbKeycodeToKeysym(display, code, 0, 0) != key and "S" not in modifiers:
        modifiers = (*modifiers, "S")
    held = [x11.XKeysymToKeycode(display, symbol(MODIFIERS[m])) for m in modifiers]
    for one in (*held, code):
        xtst.XTestFakeKeyEvent(display, one, 1, 0)
    for one in (code, *reversed(held)):
        xtst.XTestFakeKeyEvent(display, one, 0, 0)
    x11.XSync(display, 0)
    time.sleep(0.03)


def main(words):
    display = x11.XOpenDisplay(None)
    if not display:
        sys.exit("No screen. Start Xvfb, and set DISPLAY.")
    if not words:
        sys.exit(__doc__)
    while words:
        action = words.pop(0)
        if action == "key":
            *modifiers, name = words.pop(0).split("-")
            press(display, symbol(KEYS.get(name, name)) or ord(name), tuple(modifiers))
        elif action == "type":
            for letter in words.pop(0):
                press(display, RETURN if letter == "\n" else ord(letter))
        elif action in ("click", "move"):
            xtst.XTestFakeMotionEvent(display, -1, int(words.pop(0)), int(words.pop(0)), 0)
            x11.XSync(display, 0)
            time.sleep(0.2)
            if action == "click":
                button = int(words.pop(0)) if words and words[0].isdigit() else 1
                xtst.XTestFakeButtonEvent(display, button, 1, 0)
                xtst.XTestFakeButtonEvent(display, button, 0, 0)
                x11.XSync(display, 0)
        elif action == "wait":
            time.sleep(float(words.pop(0)))
        else:
            sys.exit(f"Unknown action: {action}")
        time.sleep(0.05)


if __name__ == "__main__":
    main(sys.argv[1:])
