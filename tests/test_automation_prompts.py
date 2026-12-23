import unittest

from mkga import automations as A
from mkga.ai import automation_prompts as P

CODE = "def run(ctx, params):\n    return 1\n"


class PromptTests(unittest.TestCase):
    def setUp(self):
        self.a = A.build("Первая", CODE, description="d")
        self.b = A.build("Вторая", CODE + "# b\n")

    def test_make_mentions_save_tool_and_session_rule(self):
        text = P.make_prompt()
        self.assertIn("automation_save", text)
        self.assertIn("ctx.session", text)

    def test_refine_has_code_and_replace(self):
        text = P.refine_prompt(self.a)
        self.assertIn("replace=true", text)
        self.assertIn(CODE.strip(), text)
        self.assertIn(self.a.id, text)

    def test_merge_has_both_codes_and_no_replace(self):
        text = P.merge_prompt(self.a, self.b)
        self.assertIn("# b", text)
        self.assertIn("Первая", text)
        self.assertNotIn("replace=true", text)

    def test_long_code_is_cut(self):
        long = A.build("Длинная", CODE + "# x\n" * 4000)
        self.assertIn("обрезан", P.refine_prompt(long))


if __name__ == "__main__":
    unittest.main()
