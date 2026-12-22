"""Language choice, catalog completeness and editor data independence."""
import ast
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from string import Formatter
from unittest.mock import patch

import i18n
import web_server
from translations import KOREAN

ROOT = Path(__file__).resolve().parents[1]


class Language(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        setting = Path(folder.name) / "data/language.txt"
        self.enterContext(patch.object(i18n, "PREFERENCE", setting))
        self.enterContext(patch.object(i18n, "LANGUAGE", "en"))

    def test_display_language_and_fallback(self):
        with patch.object(i18n.ctypes, "windll", create=True) as windows:
            get_lang = windows.kernel32.GetUserDefaultUILanguage
            for lang_id, expected in [(0x0412, "ko"), (0x0812, "ko"), (0x0409, "en"),
                                      (0x0411, "en"), (0x0407, "en"), (0, "en")]:
                get_lang.return_value = lang_id
                self.assertEqual(i18n.resolve(i18n.preference()), expected)
            get_lang.side_effect = OSError
            self.assertEqual(i18n.resolve("system"), "en")

    def test_override_and_restore(self):
        with patch.object(i18n, "windows_language", return_value="ko"):
            self.assertEqual(i18n.preference(), "system")
            self.assertFalse(i18n.PREFERENCE.exists())
            for choice, language in [("ko", "ko"), ("en", "en"), ("system", "ko")]:
                i18n.save_preference(choice)
                self.assertEqual(i18n.resolve(i18n.preference()), language)
            for bad in (b"de", b"\xff"):
                i18n.PREFERENCE.write_bytes(bad)
                self.assertEqual(i18n.preference(), "system")
            with self.assertRaises(ValueError):
                i18n.save_preference("invalid")

    def test_translated_placeholders_and_ui_coverage(self):
        def placeholders(message):
            return Counter((name, fmt, conversion)
                           for _, name, fmt, conversion in Formatter().parse(message)
                           if name is not None)
        for english, korean in KOREAN.items():
            self.assertTrue(english.strip() and korean.strip())
            self.assertEqual(placeholders(english), placeholders(korean), english)
        for file in ("panel.pyw", "web_server.py", "editor.py", "approval.py", "configuration.py", "local_ports.py"):
            for node in ast.walk(ast.parse((ROOT/file).read_text("utf-8"))):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id == "tr" and isinstance(node.args[0], ast.Constant)):
                    self.assertTrue(node.args[0].value in KOREAN, (file, node.lineno, node.args[0].value))

    def test_translated_ui_does_not_interpret_user_values(self):
        cfg = {"command": "Connect agents", "env": {"A": "Connect agents"}, "env_from": {"B": "A"}}
        for language, caption in (("en", "Connect agents"), ("ko", "에이전트 연결")):
            with patch.object(i18n, "LANGUAGE", language):
                self.assertEqual(i18n.tr("Connect agents"), caption)
                self.assertEqual(web_server.configuration_for("stdio", cfg), cfg)
                self.assertEqual(i18n.tr("Connect {0}").format("한글 {0}"),
                                 "한글 {0} 연결" if language == "ko" else "Connect 한글 {0}")

    def test_language_change_preserves_running_panel(self):
        import local_ports
        with patch.object(local_ports, "LABELS"), patch("subprocess.Popen") as launch, \
                patch.object(i18n, "windows_language", return_value="ko"):
            for choice, expected in (("ko", "ko"), ("en", "en"), ("system", "ko")):
                result = web_server.api(None, "PUT", "/api/settings/language", {}, {"choice": choice})
                self.assertEqual(result, {"language": expected, "languagePreference": choice})
                self.assertEqual(i18n.LANGUAGE, expected)
                self.assertEqual(i18n.preference(), choice)
                self.assertIn(i18n.tr("Open"), local_ports.LABELS.values())
            launch.assert_not_called()
