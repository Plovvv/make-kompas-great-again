"""Главная хаба без интерфейса: карточки модов, сортировка, тексты, избранное и счётчик открытий."""

import json
import unittest

from mkga.home_model import (ModCard, arrange, checked_text, format_date, pin, summary, touch_recent, unpin)
from mkga.hub_model import AVAILABLE, INSTALLED, UPDATE


def card(mod_id, name, **kw):
    return ModCard(mod_id=mod_id, name=name, **kw)


class ArrangeTests(unittest.TestCase):
    def setUp(self):
        self.cards = [
            card("a", "Альфа", opens=1, last_opened=10.0, updated="2026-12-01", description="Винты и гайки"),
            card("b", "Бета", state=UPDATE, version="1.0.0", new_version="1.1.0", opens=5, last_opened=5.0),
            card("c", "Гамма", updated="2026-12-20", author="Мастер"),
        ]

    def ids(self, *args, **kwargs):
        return [c.mod_id for c in arrange(self.cards, *args, **kwargs)]

    def test_sorts(self):
        self.assertEqual(self.ids("name"), ["a", "b", "c"])
        self.assertEqual(self.ids("updates"), ["b", "a", "c"])
        self.assertEqual(self.ids("usage"), ["b", "a", "c"])
        self.assertEqual(self.ids("recent"), ["a", "b", "c"])
        self.assertEqual(self.ids("date"), ["c", "a", "b"])

    def test_favorites_first_and_only(self):
        self.cards[2] = card("c", "Гамма", favorite=True)
        self.assertEqual(self.ids("name"), ["c", "a", "b"])
        self.assertEqual(self.ids("name", favorites_only=True), ["c"])

    def test_search_in_name_description_author(self):
        self.assertEqual(self.ids(query="ВИНТЫ"), ["a"])
        self.assertEqual(self.ids(query="мастер"), ["c"])
        self.assertEqual(self.ids(query="нет такого"), [])


class TextTests(unittest.TestCase):
    def test_summary_is_first_phrase(self):
        self.assertEqual(summary("Чат с агентом (DIN 1.2: тест): инструменты."), "Чат с агентом (DIN 1.2: тест)")
        self.assertEqual(summary("GitCAD: контроль версий. Ещё.", "GitCAD"), "Контроль версий")
        self.assertEqual(summary("Без точки"), "Без точки")
        self.assertEqual(card("a", "А", description="Длинно. Да.", short="Коротко.").summary, "Коротко.")

    def test_versions_and_changes(self):
        c = card("a", "А", state=UPDATE, version="1.0.0", new_version="1.2.0",
                 changes=(("1.2.0", "два"), ("1.1.0", "один"), ("1.0.0", "ноль")))
        self.assertEqual(c.version_text, "1.0.0 → 1.2.0")
        self.assertEqual([v for v, _t in c.new_changes()], ["1.2.0", "1.1.0"])
        self.assertEqual(card("a", "А", version="1.0.0", state=INSTALLED).version_text, "1.0.0")
        self.assertFalse(card("a", "А", state=AVAILABLE, new_version="0.1.0").installed)

    def test_date_and_check_time(self):
        self.assertEqual(format_date("2026-12-24"), "24 дек. 2026")
        self.assertEqual(format_date(""), "")
        self.assertEqual(format_date("2026-13-01"), "")
        self.assertEqual(checked_text(None), "")
        self.assertEqual(checked_text(1000.0, now=1030.0), "Обновления проверены только что")
        self.assertEqual(checked_text(1000.0, now=1125.0), "Обновления проверены 2 минуты назад")
        self.assertEqual(checked_text(1000.0, now=1000.0 + 5 * 3600), "Обновления проверены 5 часов назад")
        self.assertEqual(checked_text(1000.0, now=1000.0 + 86400), "Обновления проверены 1 день назад")


class HomeStateTests(unittest.TestCase):
    def test_pin_unpin_and_touch_keep_json_state(self):
        state = {"other": 1}
        self.assertIs(pin(state, "a"), state)
        pin(state, "b")
        pin(state, "a")
        self.assertEqual(state["pinned"], ["a", "b"])
        unpin(state, "a")
        unpin(state, "нет")
        self.assertEqual(state["pinned"], ["b"])
        touch_recent(state, "b", 123.5)
        self.assertEqual(state["recent"], {"b": 123.5})
        touch_recent(state, "a", timestamp=5)
        self.assertEqual(state["recent"]["a"], 5)
        json.dumps(state)                                   # всё сериализуется
        self.assertEqual(state["other"], 1)                 # чужие ключи не затираются

    def test_touch_uses_current_time_by_default(self):
        state = {}
        touch_recent(state, "a")
        self.assertIsInstance(state["recent"]["a"], float)
        self.assertGreater(state["recent"]["a"], 0)

    def test_opens_are_counted(self):
        state = {}
        touch_recent(state, "a", 1.0)
        touch_recent(state, "a", 2.0)
        self.assertEqual(state["opens"], {"a": 2})


from mkga import home_model


class DetailTextTests(unittest.TestCase):
    def test_split_about(self):
        pictures, intro, sections = home_model.split_about("![Окно](media/w.png)\n\nВступление\n\n## Как\n\n1. Раз.")
        self.assertEqual((pictures, intro, sections), ([("Окно", "media/w.png")], "Вступление", [("Как", "1. Раз.")]))

    def test_brief_changes(self):
        changes = (("1.2.0", "Темы: Альфа 1.2.0, Бета 0.4.3. Для всех."), ("1.2.0", "**Альфа 1.2.0:** стало быстрее. Два. Три."),
                   ("1.1.0", "Значки: Альфа 1.1.0, Бета 0.4.2. Новые."))
        self.assertEqual(home_model.brief_changes(changes, "Альфа"),
                         [("1.2.0", "Стало быстрее. Два."), ("1.1.0", "Значки. Новые.")])


if __name__ == "__main__":
    unittest.main()
