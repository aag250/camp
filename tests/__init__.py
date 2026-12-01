"""Test package. Importing it blocks non-local network access and redirects the cooldown state file."""
import socket

_real_create_connection = socket.create_connection


def _local_only(address, *args, **kwargs):
    host = address[0]
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise AssertionError(f"test tried to reach the network: {address}")
    return _real_create_connection(address, *args, **kwargs)


socket.create_connection = _local_only

# Never touch the real run-cooldown state from tests.
import atexit  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

from campinfo import cli  # noqa: E402

_COOLDOWN_DIR = tempfile.TemporaryDirectory()
atexit.register(_COOLDOWN_DIR.cleanup)
cli.COOLDOWN_FILE = Path(_COOLDOWN_DIR.name) / "cooldown.json"
