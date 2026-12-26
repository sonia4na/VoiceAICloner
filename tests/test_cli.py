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
