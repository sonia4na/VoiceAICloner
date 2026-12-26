import sys

import pytest

from voiceaicloner import cli


def test_flags_without_command_default_to_serve(monkeypatch):
    seen = {}
    monkeypatch.setattr(cli, "cmd_serve", lambda args: seen.setdefault("args", args) and 0)
    cli.main(["--fake", "--port", "7999"])
    args = seen["args"]
    assert args.cmd == "serve" and args.fake and args.port == 7999


def test_doctor_command_is_still_recognised(monkeypatch):
    called = []
    monkeypatch.setattr(cli, "cmd_doctor", lambda args: called.append(args.cmd) or 0)
    cli.main(["doctor"])
    assert called == ["doctor"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Proactor event loop only")
def test_reset_connection_is_still_detached_from_server(monkeypatch):
    from asyncio import proactor_events as pe

    transport_cls = pe._ProactorBasePipeTransport
    monkeypatch.setattr(transport_cls, "_call_connection_lost", transport_cls._call_connection_lost)
    cli.patch_windows_connection_reset()
    events = []

    class Sock:
        def fileno(self):
            return 5

        def shutdown(self, how):
            raise ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")

        def close(self):
            events.append("closed")

    class Server:
        def _detach(self):
            events.append("detached")

    class Protocol:
        def connection_lost(self, exc):
            events.append("lost")

    transport = object.__new__(transport_cls)
    transport._called_connection_lost = False
    transport._protocol, transport._sock, transport._server = Protocol(), Sock(), Server()
    transport._call_connection_lost(None)
    assert events == ["lost", "closed", "detached"]
