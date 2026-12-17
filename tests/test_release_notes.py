import unittest

from tools import release_notes as rn

CHANGELOG = """# Изменения

## 9.9.9 Beta (12.12.2026)

**Первая новость** (12.12.2026): {long}

**Вторая новость:** коротко.

## 9.9.8 Beta

**Старое**: текст.
"""


class ReleaseNotesTest(unittest.TestCase):
    def test_download_link_is_first_line(self):
        text = rn.build("9.9.8", CHANGELOG.format(long="x"))
        first = text.splitlines()[0]
        self.assertIn("releases/download/v9.9.8/MKGA-9.9.8-windows.zip", first)
        self.assertIn("**Старое**: текст.", text)

    def test_long_section_is_shortened_to_titles(self):
        text = rn.build("9.9.9", CHANGELOG.format(long="слово " * 1000))
        self.assertIn("- Первая новость\n- Вторая новость", text)
        self.assertIn("blob/v9.9.9/CHANGELOG.md", text)
        self.assertNotIn("слово слово", text)
        self.assertLess(len(text), 3000)

    def test_full_keeps_everything(self):
        text = rn.build("9.9.9", CHANGELOG.format(long="слово " * 1000), full=True)
        self.assertIn("слово слово", text)


if __name__ == "__main__":
    unittest.main()
