"""Test package. Importing it installs a guard so no test can reach a non-local host."""
import socket

_real_create_connection = socket.create_connection


def _local_only(address, *args, **kwargs):
    host = address[0]
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise AssertionError(f"test tried to reach the network: {address}")
    return _real_create_connection(address, *args, **kwargs)


socket.create_connection = _local_only
