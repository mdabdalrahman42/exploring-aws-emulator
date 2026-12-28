"""The `emulator` fixture runs a test once per emulator that is running and skips the others."""
import socket

import pytest

from emulator_config import EMULATORS

_PORTS = {"floci": 4566, "aws-emulator": 9297}


def _is_up(emulator: str) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", _PORTS[emulator]), timeout=1):
            return True
    except OSError:
        return False


@pytest.fixture(params=EMULATORS)
def emulator(request):
    if not _is_up(request.param):
        pytest.skip(f"{request.param} is not running")
    return request.param
