# CLAUDE.md: контекст проекта MKGA

Файл для Claude Code. Описывает, что это за проект, что сделано и что делать дальше.

## Что за проект

«MAKE KOMPAS GREAT AGAIN» (MKGA): открытый набор модов для КОМПАС-3D и маленький хаб, который находит, ставит и запускает моды (по образцу Addon Manager в FreeCAD и реестра плагинов Obsidian). Проект неофициальный, с АСКОН не связан.

Язык: документация и интерфейс на русском, имена в коде на английском.

Состояние на 23.12.2026: последний выпуск 0.4.0 Beta (11.12.2026). В main накоплена следующая версия (не выпущена):
каталог 0.21.18, GitCAD 0.4.1, «ИИ-агент» 0.20.2, «Ведомость и раскрой» 0.4.0, «Мои автоматизации» 0.1.0,
«Свои материалы» 0.1.0. Что изменилось: `CHANGELOG.md`. Статусы: `docs/ROADMAP.md`, задачи: `docs/tasks/README.md`.

## Устройство репозитория

- `mkga/manifest.py`: манифест мода `mkga-mod.json` и его проверка.
- `mkga/registry.py`: реестр `registry/registry.json` (id, repo, tag, sha256), поиск.
- `mkga/installer.py`: установка из zip с проверкой хеша, защитой от zip-slip, заменой старой версии.
- `mkga/runner.py`: `run_mod()` и `ModContext` (ленивое `ctx.kompas()`).
- `mkga/core/kompas.py`: подключение к запущенному КОМПАСу через COM (API5 + API7), `Kompas.version`. Подключение и версия проверены на v23.0.3.0, v24 и v25.
- `mkga/core/safe_io.py`: безопасная запись с откатом (`ctx.session(...)`, `track`, `delete` в корзину, `dry_run`), журнал `python -m mkga history`, откат `undo`. Моды НЕ пишут файлы пользователя напрямую: это проверяет `mkga/guard.py` (`python -m mkga check mods`, в CI). Документы КОМПАСа сохраняются через `Kompas.save_as(session, doc, path)`.
- `mkga/core/constants.py`: константы КОМПАСа, нужные модам (218, СГЕНЕРИРОВАНО `python tools/gen_constants.py`, вручную не править; новые добавлять в группы генератора). Использование: `from mkga.core import constants as C; C.ksDocumentPart`. `mkga/core/typelib.py`: чтение констант из библиотеки типов (только для разработки). `connect()` работает без `gencache`: позднее связывание принудительное (`force_late_binding`, не зависит от кэша gen_py на машине); выходные параметры API5: `out_ints`; `Kompas.new_document/close_document` (закрыть без сохранения можно только созданный нами документ). `Kompas.is_study/is_home/is_spds`: редакция.
- `tools/build_exe.py`, `tools/mkga.spec`: сборка exe (PyInstaller в изолированном `build/venv`), подробно `docs/DISTRIBUTION.md`. В сборку включены вся стандартная библиотека и все модули `mkga` (моды грузятся из папки пользователя), иначе мод падает на импорте. `mkga/ui/icon.py`: иконка (рисуется сама).
- `AGENTS.md`: вход для ИИ-агентов (ведёт сюда). Шаблоны issue/PR и метки: `.github/`. Проверка на других версиях КОМПАС: `docs/VERIFICATION.md`, матрица `docs/COMPATIBILITY.md`; результаты вносить в матрицу только после живых тестов.
- `mkga/release.py`, `mkga/verify.py`: выпуск и проверка модов (`mkga pack`, `mkga verify-registry`), см. `docs/WRITING_MODS.md`. Релиз воспроизводим; тег `v<версия манифеста>`; архив называется `<id>-<тег>.zip`.
- `mkga/core/model3d.py`: построение 3D-деталей (эскиз, выдавливание, вырез, вращение, свойства, `verify_volume`), только проверенное на живом КОМПАСе; подробно `docs/MODEL3D.md`. Справочник по API: `python tools/inspect_api.py find|show`. Новая операция без живого теста с расчётом объёма в слой не попадает.
- `mkga/core/versions.py`: правило версий (проверено / предупреждение / отказ) и таблица возможностей `FEATURES` (подтверждённые различия API). `mkga/core/fake.py`: фейковый КОМПАС (`--fake-kompas`). `mkga/core/settings.py`: `ctx.settings`.
- `mkga/ui/`: единый стиль «Графит» (`docs/UI_STYLE.md`): `design.py` (кнопки, рамки, шрифт Golos Text), `vector.py` и `lucide.py` (значки), `theme.py` (своя тема ttk, палитры LIGHT/DARK, DPI, `theme.px`, `theme.card`), `raster.py` (рисование скруглений на чистом Python), `window.py` (`ModWindow`: каркас окна мода с предпросмотром, журналом, действиями в рабочем потоке), `demo.py` (`python -m mkga ui-demo [--dark]`). Окна мод делает на `ModWindow`, размеры только через `theme.px`, внутри карточек стили `Card.*`. Особенности ttk (плитки 9-slice, фон виджета, потоки) описаны в UI_STYLE.md: читать перед правкой темы.
- `mkga/ui/split.py`: `Split` (подвижные границы блоков, минимумы не меньше содержимого, положение в `ctx.settings` ключом `split.<окно>.<имя>`, `set_visible` для узкой/широкой раскладки); `mkga/ui/scroll.py`: `ScrollFrame` (прокрутка блока, полосы только при нехватке места, колесо над областью). Новые окна делать на них (T16).
- `mkga/ui/mod_icon.py`: значок мода (T09): поле `icon` манифеста, значок по умолчанию (цвет из id и буква), установка значка окну и всем `Toplevel` при `<Map>` (до показа окна Tk в Windows ставит значок не тому окну), WM_SETICON в Windows; `mkga/png.py` чтение и уменьшение PNG без Pillow; значки модов в поставке рисует `tools/gen_mod_icons.py`.
- `mkga/ui/hub.py`: окно хаба (`python -m mkga gui`): каталог, установленные, история с откатом, тема; на `ui/base.py` (общая основа окон). Логика без интерфейса: `mkga/hub_model.py` (строки каталога, состояния, история), моды открываются вкладками в процессе хаба (по умолчанию с 0.4.0), а без вкладки или с `"process": "separate"` отдельным процессом: `mkga/launcher.py`. `mkga/gui.py` тонкая обёртка. Адрес реестра: `mkga/config.py` (реестр в репозитории проекта).
- Главная хаба (`ui/home.py`, карточки и страница мода): логика в `mkga/home_model.py`, тексты модов в `mods/<мод>/about.md`
  (`mkga/mod_info.py`), «что нового» и дата модов поставки из `CHANGELOG.md` и git (`mkga/changelog.py`, при сборке).
  Изменения мода описывать в CHANGELOG абзацем «**Название мода X.Y.Z: …**», иначе они не попадут в «что нового».
- `mkga/overlay.py`, `ui/overlay.py`: мод с `"window": true` по умолчанию открывается своим окном поверх КОМПАС, а после
  «Вернуть в хаб» вкладкой (выбор в `open-as.json`; `window.json` в папке данных мода: второе окно не открывается). Пока включено только у `materials`.
- `mkga/console.py`: UTF-8 для перенаправленного вывода (без него русский текст падает на Windows в CI и в запуске модов из хаба).
- `mods/_template`: шаблон мода. `mods/components`: **мод «Каталог комплектующих»** (каталог DIN/ISO и покупных изделий, свои имена, чертёж, создание детали с нужным именем): `mkga_components/` (`shapes.py` формы и точные объёмы, `catalog.py` таблицы и имена, `builder.py` создание, `drawing.py` чертёж, `ui.py` и `custom.py` окно), данные `data/standards/*.json` (один файл на стандарт, источник размеров в файле), `docs/ADDING_PARTS.md` (как добавить свою деталь). Новая форма детали только вместе с живым тестом (`tests/test_live_components.py` или `tests/test_live_shape_<имя>.py`). Новые формы (с 0.14.0) лежат в отдельных модулях `mkga_components/shape_<имя>.py` (контракт `shape_contract.md`, у фитингов `fittings_contract.md`), их подключает `shapes.EXTRA_MODULES`; `shapes.py` и `drawing.py` для новой формы не правятся. Свои значения отдельных размеров (C05): `builder.Request.overrides`, блок «Размеры» в окне. Тесты, открывающие окно мода, не запускают `run()` настоящего мода (mainloop).
- `mods/automations` «Мои автоматизации» (`docs/AUTOMATIONS.md`) и `mods/materials` «Свои материалы» (`docs/MATERIALS.md`): 0.1.0, в поставке.
- `mods/bom` «Ведомость и раскрой»: `mods/bom/README.md`.
- `mods/visibility` «Показать только выбранное» (M07): ядро `mkga/core/visibility.py`, окно поверх КОМПАС; проверен на живом v25 24.12.2026 (`tools/probe_visibility.py`, `tests/test_live_visibility.py`).
- `mods/export` «Экспорт сборки» (0.1.0, проверен на v25): `mkga/core/export.py`, `export_com.py`, `docs/EXPORT.md`.
- `mods/explorer` «Обозреватель проекта» (0.1.0): свойства документов из самого файла, `mkga/core/docinfo.py`, `docs/EXPLORER.md`.
- `mods/oldversion` «Для старой версии» (M06): `mkga/core/oldversion.py`, `oldversion_com.py`, `docs/OLD_VERSION.md`; копия всегда в одну папку (ссылки).
- `mkga/bundled.py`: моды в поставке (`bundled/` рядом с exe, индекс с хешами), ставятся без сети (`mkga install`, кнопка в хабе); `tools/build_exe.py` кладёт туда моды `components`, `versions`, `agent`, `bom`, `automations`, `materials`, `visibility`, `export`, `explorer` и `oldversion` (`BUNDLED_MODS`). Выпуск: `docs/RELEASING.md`, пользователям `docs/INSTALL.md`, `CHANGELOG.md`, `THIRD_PARTY_NOTICES.md`, workflow `.github/workflows/release.yml` (черновик релиза по тегу).
- `docs/AI_AND_VERSIONS.md`: план ИИ-агента (MCP-сервер, чат) и контроля версий («деталь как код», git-репозиторий проекта, окно как Source Control); этапы в `docs/ROADMAP.md`, раздел 6. Решения приняты, исследование API выполнено (`tools/probe_ai_api.py`: дерево построения, картинка без окна, габариты, переменные читаются; подписка на события из Python не получилась), рецепты и чтение детали реализованы в `mkga/core/recipe.py` и `mkga/core/inspect3d.py`. A02-A05 проверены на живом КОМПАС v25 (01.12.2026); настоящий клиент (Claude Code в Claude Desktop) подключён кнопкой и читает КОМПАС (04.12.2026), создание детали через клиент не проверено.
- `mkga/mcp/`: **MCP-сервер для внешнего ИИ-агента** (Claude Code, Claude Desktop, VS Code, Codex, Cursor), `python -m mkga mcp` / `mkga-cli.exe mcp`, подробно `docs/MCP.md`. `tools.py` общий реестр (контракт `Tool`/`ToolEnv`/`call_tool`, журнал `actions.jsonl`), `server.py` JSON-RPC по stdio (stdout только протокол), `worker.py` один COM-поток, `read_tools.py` чтение (открытый в КОМПАС файл читается по сохранённой копии), `create_tools.py` `recipe_preview`/`recipe_create`/`part_create_from_standard` (запись только после окна `confirm.py` + `ui/confirm_window.py` и только через сессию), `components.py` загрузка каталога мода, `client_config.py` команда `mcp-config` (готовые настройки клиентов, `--install` для Claude Desktop через сессию; Claude Desktop из Microsoft Store хранит настройки в `%LOCALAPPDATA%\Claude-Data\claude_<пакет>`), `client_install.py` подключение и отключение одной кнопкой для Claude Desktop, Claude Code (`~/.claude.json`) и Codex (`~/.codex/config.toml`) через сессию (окно `mods/agent/mkga_agent/clients_ui.py`, открывается из «Подключить ИИ», там же «рядом с КОМПАС» для окон Claude Desktop и VS Code через `dock.Win32.find_app_window`). Тесты не открывают окон: окно подтверждения без дисплея = отказ.
- `mkga/vcs/`: версии деталей на обычном git (A06): `git.py` (поиск git, MinGit по согласию с проверкой SHA-256 из `git_pin.json`), `repo.py` (`Repo`: init/status/commit/log/show/restore через сессию, `snapshot_before`), `cli.py` (`mkga vcs ...`), `diff.py` (различия сводок и рецептов, картинки версий из копий). MCP-инструменты `vcs_*` в `mkga/mcp/vcs_tools.py`. Окно «Версии» (A07) это **отдельный мод** `mods/versions` (решение владельца 02.12.2026: контроль версий не встраивать в хаб), окно `mkga_versions/ui.py`, логика без интерфейса в ядре `mkga/vcs/view.py`; мод в поставке (`BUNDLED_MODS`). git запускается без окна консоли (`CREATE_NO_WINDOW`), иначе из MKGA.exe без консоли git обрывался кодом 0xC000013A. Сервер и ветки (A11, мод `versions` 0.2.0): `sync.py` (`Sync`: remote, fetch, push без `--force`, pull, clone, ветки, конфликты mine/theirs/both, отмена слияния; всё, что меняет рабочую папку, через `_guarded`: track затрагиваемых файлов, git, commit сессии, при ошибке откат), `remote.py` (`GitHubProvider`, `GitLabProvider`: Device Flow, вход токеном, репозитории, PR/MR; Client ID в `remote_apps.json`: GitHub зарегистрирован 03.12.2026 (`Ov23lia5V5oQmD1CUAFP`, вход по коду проверен на настоящем GitHub до выдачи кода), GitLab.com ещё нет, там вход токеном), `credentials.py` (токен только в Диспетчере учётных данных Windows, в тестах файл по `MKGA_TEST_CREDENTIALS_FILE`); git получает токен от помощника `mkga-cli.exe vcs credential get` (`-c credential.helper=` отключает системные), сетевые команды через `run_git_stream` (прогресс, «Отмена»). Окна сервера мода: `mods/versions/mkga_versions/remote_ui.py`. Подставные серверы для тестов: `tests/fake_servers.py`. `docs/VCS.md`. Замер точности ИИ (A10): `tools/bench_recipes.py`, `docs/benchmarks/`.
- `mkga/ai/`: **ИИ-агент в окне** (A08, A09, мод `mods/agent` «ИИ-агент», в поставке), `docs/CHAT.md`. `config.py` провайдеры (`providers.json`, пресеты `presets.json`, согласие), `credentials.py` ключи только в Диспетчере учётных данных (`MKGA/<имя>`), `providers.py` клиенты Anthropic и OpenAI-совместимый на `urllib` (SSE, лимиты из заголовков, баланс DeepSeek/OpenRouter), `chat.py` цикл агента (инструменты из `mkga.mcp.tools`, системная подсказка с форматом рецепта из `recipe_format.md`: копия раздела 4.1, тест сверяет), `history.py` диалоги, `acp.py` клиент ACP: Claude Code и Codex человека прямо в окне мода (адаптеры `@agentclientprotocol/claude-agent-acp` и `codex-acp` ставит сам человек, вход по подписке в самом агенте, инструменты MKGA агенту MCP-сервером; окно `mods/agent/mkga_agent/acp_ui.py`, тестовый агент `tests/fake_acp_agent.py`). `mkga/ui/dock.py`: «Рядом с КОМПАС» (делит экран, физические пиксели, окно DPI-aware). Окно `mods/agent/mkga_agent/` (`ui.py`, `render.py` разметка, `providers_ui.py`), раскладка широкая/узкая без пересоздания виджетов.
- `mkga/kompas_menu.py`: пункты MKGA в меню КОМПАС («Приложения → Утилиты») правкой `KOMPAS.kit.config` при закрытом КОМПАС, с откатом (`python -m mkga kompas-menu`, кнопка в хабе), `docs/KOMPAS_MENU.md`.
- `mkga/updater.py`: автообновление хаба (проверка релизов GitHub раз в сутки и по кнопке, скачивание с проверкой `SHA256SUMS.txt`, замена папки программы скриптом PowerShell после выхода хаба, `MKGA.old` как откат); интерфейс в `ui/hub.py` (баннер «Доступна версия», предложение обновить моды); пользовательские данные только в `%APPDATA%\MKGA`, не в папке мода/программы; тесты `tests/test_updater.py` (включая настоящий скрипт замены). Запуск из исходников только сообщает о версии. Тихие замеры: `MKGA_NO_UPDATE_CHECK=1`.
- `mkga/core/com_iface.py`: вызовы интерфейсов, которых нет в основном IDispatch (грани, менеджер свойств): QueryInterface + memid из библиотеки типов. В `model3d.py` теперь есть дуга, грани, `thread()` (условное изображение резьбы), `set_title`, `set_object_type`, `set_spec_section` (раздел 25 или 30: объект спецификации в детали), `verify_planar_area`; факты и ловушки: `docs/MODEL3D.md` п. 10-17.
- `docs/ARCHITECTURE.md`: формат манифеста, реестра, модель безопасности.
- `README.md`: витрина для пользователей, первым разделом «Как установить»; снимки окон `docs/images/` (светлые и тёмные, на демонстрационных данных) обновлять при заметной правке окон.

## Команды

```
python -m unittest discover -s tests -t .      # все тесты, КОМПАС не нужен (тесты окон пропускаются без дисплея)
python tools/validate_registry.py
python -m mkga validate mods/_template
python -m mkga pack mods/_template --repo owner/name   # собрать релиз мода, хеш и запись для реестра
python -m mkga check mods                      # страж: нет записи файлов в обход ctx.session
python -m mkga run-dev mods/_template --fake-kompas   # без КОМПАСа
MKGA_LIVE_KOMPAS=1 python -m unittest tests.test_live_kompas tests.test_live_model3d tests.test_live_components -v   # живая проверка, нужен запущенный КОМПАС
python -m mkga ui-demo --fake-kompas [--dark]  # демо окна мода (пишет только во временную папку)
python -m mkga run-dev mods/_template          # мод из папки; нужен Windows, ЗАПУЩЕННЫЙ КОМПАС, pywin32
```

- `tools/render_iso.py`: общий вид (изометрия) деталей каталога `mods/components/data/iso/` из операций построения, своя у каждого типоразмера (`sizes.json`; нужны numpy и Pillow); простой крепёж в `PLAIN`, свежесть проверяет `tests/test_general_views.py`.
- `tools/profile_fit.py` (+ `tools/profile_series.json`): подгонка таблицы сечения профиля (форма `tslot_profile`, `mkga_components/profile_section.py`) по файлу STEP производителя, который скачивает сам разработчик (файлы в проект не входят); команды `dump` (размеры паза) и `fit` (строка таблицы и сверка площади и моментов инерции). Полости, пересекающие контур, КОМПАС строит неверно, поэтому `profile_section.check` их отклоняет.
- `docs/tasks/`: подробные задачи для людей и ИИ-агентов (T01-T17 хаб, окна и выпуск, T11-T16 приоритет владельца 12.12.2026, C01-C09 каталог комплектующих (C09 ревизия, приоритет 12.12.2026), A01-A38 ИИ-агент и контроль версий (A24-A38: догнать MecAgent, разбор `docs/MECAGENT_COMPARISON.md`), M01-M10 новые моды из `docs/MOD_IDEAS.md`; дизайн хаба как браузера с вкладками `docs/HUB_UI_IDEAS.md`, выбор владельца 07.12.2026, сделано в 0.4.0), в `README.md` список, зависимости и общие правила исполнителя. `docs/TESTING_UI.md` и `tools/bench_resize.py`: замер скорости и снимки окон при изменении размера (и для собранного exe; меню КОМПАС запускает собранный exe, поэтому правку окон нужно пересобрать). `tools/dump_series.py`: ряды длин стандартов.

## Принципы и маршрут

Базовые правила проекта («Не убий», стабильность, открытость, проверяемость, версии КОМПАСа):
`docs/PRINCIPLES.md`. Маршрут и статусы: `docs/ROADMAP.md`. Перед любой правкой сверяться с ними.
Коротко: файлы пользователя не ломаются (изменения в памяти, запись на диск только с откатом и
предпросмотром, удаление только в корзину), мод не показывает блокирующих окон КОМПАСа, моды
независимы, всё честно помечается «проверено / не проверено».

## Правила работы

- **Документация идёт вместе с кодом (19.12.2026).** Каждый PR, который меняет возможности или окно мода, в том же PR обновляет:
  `mods/<мод>/README.md`, раздел мода в корневом `README.md` (и строку «Готовится следующая версия»), запись в `CHANGELOG.md`,
  а при изменении окна ещё и снимки в `docs/images/` (светлые и тёмные, на демонстрационных данных; как их снять под
  Xvfb: `tools/shoot_docs_images.py`). Не готовы снимки, скажите об этом в описании PR, а не оставляйте старые молча. Это же в
  `AGENTS.md` и `CONTRIBUTING.md`.

- Версия мода (`mkga-mod.json`): новый стандарт или таблица, исправление размеров, мелкие правки это третья цифра (0.4.0 → 0.4.1). Вторая цифра только для заметной новой возможности (новый режим, новая функция окна). Версию не менять при каждом добавлении одного винта.

- Файлы КОМПАС пользователя меняются только через `ctx.session` (снимок, откат, предпросмотр, корзина), см. `docs/PRINCIPLES.md`. Для экспериментов лучше работать с копиями или новыми папками.
- Результат проверять самому: журналы, PNG-превью модели, сверка массы и объёма с расчётом. Не просить пользователя присылать скриншоты, если можно проверить скриптом.
- Данные стандартов брать из первоисточников и указывать источник. Базы и модели АСКОН не копировать. Неподтверждённые значения не добавлять.
- Не использовать слово «КОМПАС» так, будто проект официальный: в README есть дисклеймер, сохранять его.

## Экономия лимитов и делегирование

Claude: план, нарезка задач, контракты, ревью, интеграция, живая проверка на КОМПАС.
Объёмную работу отдавать модели DeepSeek Flash (свежая версия) на Ollama Cloud через Pi (скил `.claude/skills/ollama-subagents`, провайдер
`ollama-cloud`, переменная `MODEL`).

- **Код, который вызывает API КОМПАС (COM), пишет Claude** (sonnet; трудная отладка COM: opus), сверяясь с
  `docs/MODEL3D.md` и `python tools/inspect_api.py find|show`. Внешние модели плохо знают API КОМПАС и выдумывают имена.
- **Агенты DeepSeek:** инструменты MCP поверх готового слоя, рецепты и их проверка, таблицы стандартов по указанным
  первоисточникам, UI по `docs/UI_STYLE.md`, CLI, тесты, документация. В задании: свои файлы агента, точные
  имена функций слоя КОМПАС, нужные документы из AGENTS.md, команда проверки.
- **Тесты агентов только на фейковом КОМПАС** (`mkga.core.fake`), КОМПАС и окна не запускать. Живую проверку на
  КОМПАС делает Claude сам (`docs/VERIFICATION.md`).
- **Агентам запрещено:** писать файлы пользователя в обход `ctx.session`, добавлять зависимости и сетевые вызовы,
  копировать данные АСКОН, менять версию мода, править общие файлы (`CHANGELOG.md`, `registry/`, `mkga-mod.json`,
  общая документация): их правит Claude после раунда.
- **Субагенты Claude:** всегда с явной моделью. `haiku` + effort `low` для поиска по коду и документации;
  `sonnet` + `medium` для ревью и правок, где нужно понимать код; `opus` только для архитектуры и трудных багов.
- **Проверка результата агента:** отчёт в конце лога, `git diff`, затем `python -m unittest discover -s tests -t .`
  и `python -m mkga check mods`. Мелкое чинить самому, крупное отдать повторным раундом с конкретными замечаниями.
- Не больше 5 агентов одновременно, каждый на своих файлах.
- Ключи (`.pi/agent/auth.json`, `~/.pi/agent/auth.json`) не выводить в чат, логи и задания. Папка `.pi/` в `.gitignore`.
- Облачные сессии Claude: адрес `ollama.com` закрыт сетью по умолчанию, агенты там работают только в окружении,
  где этот адрес разрешён и есть ключ Ollama (раздел «В облачной сессии» в SKILL.md скила).

## Статус (23.12.2026)

Что сделано и чем проверено, по датам, записано в `CHANGELOG.md` и `docs/ROADMAP.md`, здесь это не повторяется.
Версии КОМПАС: `docs/COMPATIBILITY.md` (ядро и каталог: v23, v24, v25; GitCAD и ИИ-агент только v25; учебная редакция
не проверялась). Факты об API: `docs/MODEL3D.md`. Каталог модов (`registry/registry.json`) пока пуст. Для запуска из меню
КОМПАС моды ставятся только собранным `mkga-cli.exe`/`MKGA.exe`, не Python из Microsoft Store (он подменяет новые файлы
в `%APPDATA%`). CI на раннере GitHub: TEMP в короткой форме 8.3 (`RUNNER~1`), пути в тестах сравнивать через `resolve()`.

## Ближайшие шаги

Подробно и со статусами: `docs/ROADMAP.md` и `docs/tasks/README.md`. Коротко:

- Отложено владельцем (23.12.2026): всё про чертежи агента (черновики PR 95-98, 101).
- Мод «Переименование» (M01, PR 104) ждёт живой пробы.
- ИИ-агент и версии: живые проверки на аккаунтах (A11, A12, A15) и на Windows то, что проверено только под Xvfb;
  приложение MKGA на GitLab.com (`docs/VCS.md`, Client ID в `mkga/vcs/remote_apps.json`).
- Каталог: сверка таблиц с оригиналами стандартов (C03, `verified` ставит человек), ряды длин (C01), остальное C07.
- Релиз следующей версии (тег `v<версия>`, `docs/RELEASING.md`; публикует человек), реестр модов (T02).
