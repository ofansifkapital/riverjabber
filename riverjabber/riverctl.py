"""Running riverctl."""

import asyncio
import json
import shlex
from subprocess import PIPE

from .settings import CONFIG_DIR, RIVERCTL_PATH


class RiverError(Exception):
    """riverctl failed. The text holds the command, to run it by hand."""


def command(*arguments):
    return [RIVERCTL_PATH, "--config-dir", CONFIG_DIR, "--format", "json", *arguments]


async def riverctl(*arguments):
    """Run one riverctl command and return its answer."""
    line = command(*arguments)
    process = await asyncio.create_subprocess_exec(*line, stdout=PIPE, stderr=PIPE)
    try:
        output, errors = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
    if process.returncode:
        raise RiverError(f"{errors.decode().strip()}\nThe command was:\n{shlex.join(line)}")
    return json.loads(output)
