"""Offline fixture for the restricted Happ label language installer."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest


def digest(b):
    return hashlib.sha256(b).hexdigest()


class LabelLanguage(unittest.TestCase):
    def test_roundtrip_keeps_other_settings_and_updates_rollback_pin(self):
        installer = Path(__file__).with_name("install-managed-label-language.sh").read_text()
        source = installer.split("<<'NEW_ROOT'\n", 1)[1].split("\nNEW_ROOT\n", 1)[0]
        scope = {"__name__": "fixture"}
        exec(compile(source, "label-root", "exec"), scope)
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            app, cli, backup = home/"app.py", home/"evermore-nodes", home/"previous"
            ru = (scope["LABELS"]["ru"] + b"\n" +
                  "def profile(ip, client):\n    cfg = dict(v='2', ps='🇸🇪 Швеция резерв', add=ip, port='80', id=client, aid='0', tls='')\n    return cfg\n".encode())
            app.write_bytes(ru)
            (home/"server.py").write_bytes(ru)
            controller = ("NEW = 0\nNEW='" + digest(ru) + "'\nPREVIOUS={\n}\n").encode()
            cli.write_bytes(controller)
            (home/"role").write_text("main")
            (home/"lock").touch()
            def staged(path):
                updated = Path(path).read_bytes()
                def upgrade(changed):
                    self.assertIn(f"NEW='{digest(changed)}'".encode(), updated)
                    self.assertEqual(updated.count(f"'{digest(app.read_bytes())}':'{digest(cli.read_bytes())}'".encode()), 1)
                    backup.write_bytes(app.read_bytes())
                    app.write_bytes(changed)
                    (home/"server.py").write_bytes(changed)
                    cli.write_bytes(updated)
                return {"upgrade_feed": upgrade}
            scope.update(HOME=home, APP=app, CLI=cli, active=lambda: None,
                         os=SimpleNamespace(umask=lambda _: None, geteuid=lambda: 0),
                         runpy=SimpleNamespace(run_path=staged))
            out = StringIO()
            with redirect_stdout(out):
                scope["main"]("verify-labels")
                scope["main"]("en")
            self.assertEqual(out.getvalue().splitlines(), ["HAPP_LABELS_RU", "HAPP_LABELS_EN"])
            en = app.read_bytes()
            self.assertEqual(en, ru.replace(scope["LABELS"]["ru"], scope["LABELS"]["en"])
                                   .replace(scope["DESIRED"], scope["ENGLISH"]))
            self.assertEqual(backup.read_bytes(), ru)
            with redirect_stdout(StringIO()):
                scope["main"]("ru")
                scope["main"]("en")
                scope["main"]("en")
            self.assertEqual(app.read_bytes(), en)
            self.assertEqual(backup.read_bytes(), ru)
            invalid = en.replace(b"Germany", b"Unexpected")
            app.write_bytes(invalid)
            (home/"server.py").write_bytes(invalid)
            cli.write_bytes(cli.read_bytes().replace(digest(en).encode(), digest(invalid).encode()))
            with self.assertRaisesRegex(ValueError, "unknown or mixed"):
                scope["main"]("ru")
            self.assertEqual(app.read_bytes(), invalid)


if __name__ == "__main__":
    unittest.main()
