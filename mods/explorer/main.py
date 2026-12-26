"""Мод «Обозреватель проекта»: все документы папки одной таблицей со свойствами."""


def run(ctx):
    from mkga_explorer.ui import run_app

    run_app(ctx)


def build_tab(ctx, parent):
    """Тот же мод вкладкой хаба: окно строится внутри рамки вкладки, mainloop не нужен."""
    from mkga_explorer.ui import ExplorerWindow

    return ExplorerWindow(ctx, parent=parent)
