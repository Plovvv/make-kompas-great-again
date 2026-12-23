"""Имя и значок мода в уведомлениях (mkga/ui/app_identity.py): реестр подменён, настоящий не меняется."""

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from mkga.ui import app_identity, mod_icon


class _Key:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_winreg(store):
    def create(_root, path):
        store.setdefault(path, {})
        return _Key(path)

    def delete(_root, path):
        if path not in store:
            raise FileNotFoundError(path)
        del store[path]

    return types.SimpleNamespace(
        HKEY_CURRENT_USER=1, REG_SZ=1,
        CreateKey=create,
        SetValueEx=lambda key, name, _r, _t, value: store[key.path].__setitem__(name, value),
        DeleteKey=delete,
    )


class AppIdentityTest(unittest.TestCase):
    def test_register_and_unregister(self):
        store: dict = {}
        with tempfile.TemporaryDirectory() as tmp:
            identity = app_identity.AppIdentity("MKGA.agent", "ИИ-агент",
                                                mod_icon.IconChoice(mod_icon.BADGE, "agent"), Path(tmp))
            path = app_identity.REGISTRY_ROOT + "\\MKGA.agent"
            real_path = type(Path(tmp))                    # до подмены os.name
            with mock.patch.object(app_identity.os, "name", "nt"), \
                    mock.patch.object(app_identity, "Path", real_path), \
                    mock.patch.dict(sys.modules, {"winreg": _fake_winreg(store)}):
                self.assertEqual(app_identity.register(identity), "")
                self.assertEqual(store[path]["DisplayName"], "ИИ-агент")
                icon = Path(store[path]["IconUri"])
                self.assertEqual(icon.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
                app_identity.unregister("MKGA.agent")
                app_identity.unregister("MKGA.agent")          # повторно: записи нет, ошибки тоже
        self.assertEqual(store, {})

    @unittest.skipIf(sys.platform == "win32", "проверка поведения не на Windows")
    def test_does_nothing_outside_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            identity = app_identity.AppIdentity("MKGA.x", "X", mod_icon.IconChoice(mod_icon.BADGE, "x"), Path(tmp))
            self.assertEqual(app_identity.register(identity), "")
            self.assertEqual(app_identity.set_window_app_id(1, "MKGA.x"), "")
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
