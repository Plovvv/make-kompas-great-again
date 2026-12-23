"""Мод «Переименование»: смена имени детали или сборки с заменой ссылок в сборках проекта."""


def run(ctx):
    from mkga_rename.ui import run_app

    run_app(ctx)


def build_tab(ctx, parent):
    """Тот же мод вкладкой хаба."""
    from mkga_rename.ui import RenameWindow

    return RenameWindow(ctx, parent=parent)
