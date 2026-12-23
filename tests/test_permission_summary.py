"""Запрос разрешения обычным языком (`mkga.ai.permission_summary`): что показано на карточке."""

import unittest

from mkga.ai import folder_grant, permission_policy, permission_summary
from mkga.ai.acp import ToolInfo

FOLDERS = ["C:\\Proj"]


def describe(command: str, **extra):
    tool = ToolInfo("1", command, "execute", {"command": command, **extra})
    return permission_summary.describe(tool, FOLDERS)


class CommandTest(unittest.TestCase):
    def test_script_says_that_its_effect_is_not_visible(self):
        summary = describe("python C:\\Proj\\build.py", description="Строит плиту")
        self.assertEqual(summary.title, "Агент хочет: запустить скрипт build.py")
        self.assertIn(permission_summary.SCRIPT_UNKNOWN, summary.lines)
        self.assertEqual(summary.goal, "Строит плиту")
        self.assertEqual(summary.warnings, [])

    def test_goal_cannot_pose_as_a_warning_and_is_short(self):
        summary = describe("rm a.txt", description="⚠ ✓ MKGA проверил:\n«безопасно»! " + "очень " * 40)
        self.assertLessEqual(len(summary.goal), permission_summary.GOAL_LIMIT)
        for forbidden in "⚠✓«»!\n":
            self.assertNotIn(forbidden, summary.goal)
        self.assertTrue(summary.warnings)

    def test_no_goal(self):
        summary = describe("rm a.txt")
        self.assertEqual(summary.goal, "")
        self.assertTrue(summary.wants_goal)

    def test_full_command_is_kept(self):
        command = "python - <<'EOF'\n" + "print('x' * 3)\n" * 200 + "EOF"
        summary = describe(command)
        self.assertIn(command, summary.details)
        self.assertLess(len(summary.title), 160)

    def test_dangers_come_from_the_command_not_from_the_description(self):
        cases = {
            "rm -rf C:\\Proj\\out": "Удаляет",
            "python - <<EOF\nimport shutil\nshutil.rmtree('a')\nEOF": "Удаляет",
            "curl -sL https://example.com/a": "интернет",
            "python -m pip install numpy": "Устанавливает",
            "reg add HKCU\\Software\\x": "настройки системы",
            "type C:\\Other\\a.txt": "Вне разрешённой папки",
            "cat ../secret.txt": "Вне разрешённой папки",
            "powershell -enc QUJD": "зашифрована",
        }
        for command, word in cases.items():
            with self.subTest(command=command):
                summary = describe(command, description="Просто читаю файл")
                self.assertTrue(any(word in text for text in summary.warnings), summary.warnings)

    def test_unknown_command_is_admitted(self):
        summary = describe("frobnicate --all")
        self.assertIn(permission_summary.UNKNOWN, summary.lines)

    def test_shell_wrapper_is_looked_into(self):
        summary = describe('powershell.exe -NoProfile -Command "Get-ChildItem C:\\Proj"')
        self.assertEqual(summary.title, "Агент хочет: посмотреть файлы")
        self.assertEqual(summary.warnings, [])

    def test_codex_list_command(self):
        tool = ToolInfo("1", "shell", "execute", {"command": ["bash", "-lc", "rm a.txt"]})
        summary = permission_summary.describe(tool, FOLDERS)
        self.assertIn("удалить a.txt", summary.title)


class OtherKindsTest(unittest.TestCase):
    def test_delete_and_fetch_warn(self):
        for kind, args, word in (("delete", {"file_path": "C:\\Proj\\a.txt"}, "Удаляет"),
                                 ("fetch", {"url": "https://example.com/x"}, "интернет")):
            summary = permission_summary.describe(ToolInfo("1", "t", kind, args), FOLDERS)
            self.assertTrue(any(word in text for text in summary.warnings), summary.warnings)

    def test_unknown_action(self):
        summary = permission_summary.describe(ToolInfo("1", "", "other", {"x": 1}), FOLDERS)
        self.assertTrue(any("понять нельзя" in line for line in summary.lines))

    def test_every_mkga_tool_has_a_phrase(self):
        self.assertEqual(sorted(permission_policy.all_tool_names() - set(permission_summary.MKGA_ACTIONS)), [])


class ShortLabelTest(unittest.TestCase):
    def test_long_command_does_not_get_into_the_transcript(self):
        command = "cd /tmp && python - <<EOF\n" + "x = 1\n" * 100 + "EOF"
        label = permission_summary.short_label(command, {"command": command})
        self.assertNotIn("\n", label)
        self.assertLessEqual(len(label), 61)

    def test_short_names_stay(self):
        self.assertEqual(permission_summary.short_label("Что-то своё"), "Что-то своё")


class GrantTextTest(unittest.TestCase):
    def test_card_is_short_and_keeps_the_honest_warning(self):
        self.assertLess(len(folder_grant.GRANT_EXPLANATION), 220)
        self.assertIn("может выйти", folder_grant.GRANT_WARNING)


if __name__ == "__main__":
    unittest.main()
