"""Running riverctl."""

import asyncio
import json
import os
import shlex
from subprocess import PIPE

from slidge.util import strip_illegal_chars

from .settings import DATA_DIR, RIVERCTL_PATH


class RiverError(Exception):
    """riverctl failed. The text holds the command, to run it by hand."""

    def __init__(self, reason, line):
        super().__init__(f"{reason}\nThe command was:\n{shlex.join(line)}")
        self.reason = reason


def command(account, *arguments):
    folder = os.path.join(DATA_DIR, account)
    return [RIVERCTL_PATH, "--config-dir", folder, "--format", "json", *arguments]


def parse(line):
    """Read riverctl's JSON, without the characters that XMPP forbids.

    Anyone in River can use them, and one in a nickname would stop the gateway.
    """
    def clean(value):
        if isinstance(value, str):
            return strip_illegal_chars(value)
        if isinstance(value, list):
            return [clean(v) for v in value]
        if isinstance(value, dict):
            # Emojis are keys: a cleaned one could take the place of someone else's.
            return {k: clean(v) for k, v in value.items() if clean(k) == k}
        return value

    return clean(json.loads(line))


async def riverctl(account, *arguments):
    """Run one riverctl command for an XMPP account and return its answer."""
    line = command(account, *arguments)
    process = await asyncio.create_subprocess_exec(*line, stdout=PIPE, stderr=PIPE)
    try:
        output, errors = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
    if process.returncode:
        # riverctl prints some errors twice.
        reasons = dict.fromkeys(errors.decode().strip().splitlines())
        raise RiverError("\n".join(reasons).removeprefix("Error: "), line)
    return parse(output)
