"""Мод «Мои автоматизации»: сохранённые скрипты агента, запуск без ИИ."""


def run(ctx):
    from mkga_automations.ui import run_app

    run_app(ctx)


def build_tab(ctx, parent):
    from mkga_automations.ui import AutomationsWindow

    return AutomationsWindow(ctx, parent=parent)
