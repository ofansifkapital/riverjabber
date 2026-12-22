"""Running riverctl."""

import asyncio
import json
import os
import shlex
from subprocess import PIPE

from .settings import DATA_DIR, RIVERCTL_PATH


class RiverError(Exception):
    """riverctl failed. The text holds the command, to run it by hand."""


def command(account, *arguments):
    folder = os.path.join(DATA_DIR, account)
    return [RIVERCTL_PATH, "--config-dir", folder, "--format", "json", *arguments]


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
        raise RiverError(f"{errors.decode().strip()}\nThe command was:\n{shlex.join(line)}")
    return json.loads(output)
