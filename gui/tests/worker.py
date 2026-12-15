"""Exercise reconnects, errors and client death on one unprivileged test channel."""
import contextlib
import socket
import threading
from unittest.mock import patch

from gui.src import helper


def check_channel():
    active = []
    cleaned = []
    errors = []

    def connect(raw, stopped):
        assert not active
        if raw == b'{}\n':
            raise ValueError("bad profile")
        active.append(raw)
        print("@LCO_READY@", flush=True)
        assert stopped.wait(4)
        cleaned.append(active.pop())

    ui, server = socket.socketpair()
    with ui, server, ui.makefile("rb") as replies, \
            server.makefile("rb", buffering=0) as requests, server.makefile("w") as output, \
            contextlib.redirect_stdout(output), patch.object(helper, "connect_once", connect):
        ui.settimeout(5)

        def run():
            try:
                helper.serve_ui(requests)
            except Exception as exc:
                errors.append(exc)

        worker = threading.Thread(target=run)
        worker.start()
        ui.sendall(b'{}\n')
        assert replies.readline() == b'@LCO_ERROR@ bad profile\n'
        assert replies.readline() == b'@LCO_FAILED@\n'
        for n in range(3):
            ui.sendall(b'{"test":true}\n')
            assert replies.readline() == b'@LCO_READY@\n'
            if n == 2:
                ui.shutdown(socket.SHUT_WR)
            else:
                ui.sendall(b'stop\n')
            assert replies.readline() == b'@LCO_STOPPED@\n'
            assert not active and len(cleaned) == n + 1
        worker.join(timeout=5)
        assert not worker.is_alive() and not errors, errors


check_channel()
print("One private worker handled a failed attempt, reconnects and GUI exit")
