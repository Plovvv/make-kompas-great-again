"""Тесты виджета главной страницы. Нужен дисплей, без него пропускаются."""

import gc
import unittest

from tests.test_ui import display_available


@unittest.skipUnless(display_available(), "нет дисплея для tkinter")
class HomePageTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from mkga.home_model import ModCard
        from mkga.hub_model import AVAILABLE, UPDATE
        from mkga.ui.home import HomePage, HubBanner
        from mkga.ui.theme import LIGHT, apply_theme

        self.ModCard, self.HubBanner = ModCard, HubBanner
        self.root = tk.Tk()
        self.root.geometry("1200x800")
        self.calls = []
        record = lambda name: lambda *args: self.calls.append((name, *args))
        self.page = HomePage(
            self.root, apply_theme(self.root, LIGHT),
            **{name: record(name) for name in (
                "on_open_mod", "on_install", "on_update_mod", "on_update_all", "on_uninstall_mod", "on_favorite",
                "on_open_service", "on_update_hub", "on_skip_hub", "on_check", "on_open_url", "on_open_folder",
                "on_view")},
            on_readme=lambda mod_id: ("## Пример по шагам\n\n1. Нажмите **кнопку**.", "# Документация"),
        )
        self.page.grid(sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        self.cards = [
            ModCard("alpha", "Альфа", "Винты и гайки. Подробно.", "Автор", "1.0.0", size=2048,
                    updated="2026-12-24", url="https://github.com/o/r"),
            ModCard("beta", "Бета", "Чертёж детали", version="1.0.0", new_version="1.1.0", state=UPDATE,
                    changes=(("1.1.0", "Стало быстрее."),)),
            ModCard("gamma", "Гамма", "Работа с КОМПАС", new_version="0.1.0", state=AVAILABLE),
        ]

    def tearDown(self):
        self.root.destroy()
        for name in ("page", "root", "cards"):   # отпустить объекты Tk в главном потоке
            self.__dict__.pop(name, None)
        gc.collect()

    def show(self, **kwargs):
        self.page.refresh(self.cards, **kwargs)
        self.root.update()

    def tile(self, mod_id):
        return next(w for w in self.page.card_widgets if w.card.mod_id == mod_id)

    def texts(self, widget):
        out = []
        for child in widget.winfo_children():
            try:
                out.append(str(child.cget("text")))
            except Exception:  # noqa: BLE001 - у рамок нет текста
                pass
            out.extend(self.texts(child))
        return out

    def test_cards_show_real_data_only(self):
        self.show(checked="Обновления проверены только что")
        self.assertEqual([w.card.mod_id for w in self.page.card_widgets], ["alpha", "beta", "gamma"])
        alpha = " | ".join(self.texts(self.tile("alpha")))
        for part in ("Винты и гайки", "от Автор", "Размер: 2,0 КБ", "Обновлён: 24 дек. 2026", "GitHub ↗"):
            self.assertIn(part, alpha)
        beta = " | ".join(self.texts(self.tile("beta")))
        self.assertIn("1.0.0 → 1.1.0", beta)
        self.assertIn("Доступно обновление", beta)
        self.assertNotIn("Размер", beta)
        self.assertNotIn("GitHub", beta)
        self.assertEqual(self.page.check_tip.text, "Проверить обновления\nОбновления проверены только что")

    def test_card_buttons(self):
        self.show()
        self.tile("alpha").buttons["Открыть"].invoke()
        self.tile("beta").buttons["Обновить"].invoke()
        self.tile("gamma").buttons["Установить"].invoke()
        self.tile("alpha").buttons["☆"].invoke()
        self.page.update_all_button.invoke()
        self.assertEqual(self.calls, [("on_open_mod", "alpha"), ("on_update_mod", "beta"), ("on_install", "gamma"),
                                      ("on_favorite", "alpha", True), ("on_update_all",)])
        self.assertNotIn("Обновить", self.tile("alpha").buttons)

    def test_sort_search_favorites_and_view(self):
        self.show()
        self.page.sort_box.set("Сначала обновления")
        self.page._on_sort()
        self.assertEqual(self.page.card_widgets[0].card.mod_id, "beta")
        self.page.search_var.set("КОМПАС")
        self.assertEqual([w.card.mod_id for w in self.page.card_widgets], ["gamma"])
        self.page.search_var.set("")
        self.page.favorites_button.invoke()
        self.assertEqual(self.page.card_widgets, [])
        self.assertIn("избранном", self.page.empty_label.cget("text"))
        self.page.all_button.invoke()
        self.page.list_button.invoke()
        self.root.update()
        self.assertEqual(self.page.columns, 1)
        self.assertEqual(len(self.page.card_widgets), 3)
        self.assertEqual(self.calls[-1], ("on_view", "updates", "list"))
        self.tile("beta").buttons["Обновить"].invoke()
        self.assertEqual(self.calls[-1], ("on_update_mod", "beta"))

    def test_columns_follow_width(self):
        self.show()
        self.assertEqual(self.page._columns_for_width(100), 1)
        self.assertGreater(self.page._columns_for_width(2400), self.page._columns_for_width(700))

    def test_click_opens_detail_and_back(self):
        self.show()
        self.tile("beta").event_generate("<Button-1>", x=5, y=5)
        self.root.update()
        self.assertEqual(self.page.selected, "beta")
        self.assertTrue(self.page.detail_view.winfo_manager())
        text = self.page.detail_text.get("1.0", "end")
        for part in ("Пример по шагам", "Нажмите кнопку", "Что нового", "Стало быстрее", "Документация"):
            self.assertIn(part, text)
        self.assertNotIn("**", text)
        self.assertEqual(list(self.page.detail_buttons), ["Открыть", "Обновить", "☆ В избранное", "Удалить…"])
        self.page.detail_buttons["Удалить…"].invoke()
        self.assertEqual(self.calls[-1], ("on_uninstall_mod", "beta"))
        self.page.refresh([self.cards[0]])                 # мод пропал: возвращаемся к списку
        self.assertIsNone(self.page.selected)
        self.assertTrue(self.page.list_view.winfo_manager())

    def test_sections_fold_and_pictures_show(self):
        from pathlib import Path
        png = (Path(__file__).resolve().parent.parent / "mods" / "agent" / "media" / "window.png").read_bytes()
        self.page.on_readme = lambda _id: ("![Окно](media/a.png)\n\n## Как пользоваться\n\n1. Раз.", "Длинная инструкция")
        self.page.on_media = lambda mod_id, name: png if name == "media/a.png" else b""
        self.page.on_section = lambda *args: self.calls.append(("on_section", *args))
        self.show()
        self.page.show_mod("beta")
        text = self.page.detail_text
        hidden = lambda key: str(text.tag_cget(f"body:{key}", "elide")) in ("1", "true")
        self.assertEqual([hidden(k) for k in ("Как пользоваться", "news", "readme")], [False, True, True])
        self.assertEqual(len(text.window_names()), 1)
        self.assertNotIn("![", text.get("1.0", "end"))
        self.page.toggle_section("news")
        self.page.toggle_section("Как пользоваться")
        self.assertIn("▾  Что нового", text.get("1.0", "end"))
        self.assertEqual(self.calls[-2:], [("on_section", "news", True), ("on_section", "Как пользоваться", False)])
        self.page.show_list()
        self.page.show_mod("beta")                           # выбор запомнен
        self.assertEqual([hidden(k) for k in ("Как пользоваться", "news")], [True, False])

    def test_banner_and_notices(self):
        self.show(banner=self.HubBanner("9.9.9", "## Новое\n\n- пункт", "https://github.com/o/r/releases"))
        self.assertTrue(self.page.banner_card.winfo_manager())
        self.assertIn("Уведомления · 2", self.page.bell_button.cget("text"))
        menu = self.page._notice_menu()
        self.assertEqual(len(menu.items), 2)
        menu.invoke(1)
        self.assertEqual(self.page.selected, "beta")
        menu.invoke(0)
        self.assertIn("пункт", self.page.detail_text.get("1.0", "end"))
        self.page.detail_buttons["Обновить и перезапустить"].invoke()
        self.page.banner_close.invoke()
        self.assertEqual([c[0] for c in self.calls], ["on_update_hub", "on_skip_hub"])
        self.show()
        self.assertFalse(self.page.banner_card.winfo_manager())
        self.assertTrue(self.page.list_view.winfo_manager())

    def test_card_menu_and_service_links(self):
        self.show()
        menu = self.page.card_menu("alpha")
        self.assertEqual([i.label for i in menu.items if i.label],
                         ["Подробнее", "Открыть", "В избранное", "Открыть на GitHub", "Папка мода", "Удалить…"])
        menu.close()
        for title in ("Каталог модов", "История изменений", "Журнал"):
            self.page.links[title].invoke()
        self.page.settings_button.invoke()
        self.assertEqual([c[1] for c in self.calls],
                         ["Каталог модов", "История изменений", "Журнал", "Настройки"])
        menu = self.page.more_menu()        # в узком окне те же страницы в меню «Ещё»
        self.assertEqual([i.label for i in menu.items], ["Каталог модов", "История изменений", "Журнал"])
        menu.close()


class MarkdownTests(unittest.TestCase):
    def test_blocks(self):
        from mkga.ui.markdown import blocks

        text = "# Имя\n\n> цитата\n> дальше\n\n![кадр](a.png)\n\n- [ссылка](x.md) раз\n  два\n1. шаг\n\n|a|b|\n|---|---|\n"
        self.assertEqual(blocks(text), [("h1", "Имя"), ("quote", "цитата дальше"), ("li", "• ссылка раз два"),
                                        ("li", "1. шаг"), ("row", "a  ·  b")])


if __name__ == "__main__":
    unittest.main()
