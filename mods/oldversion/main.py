"""Мод «Для старой версии»: копия сборки с деталями и чертежами в формате старшего КОМПАС."""


def run(ctx):
    from mkga_oldversion.ui import run_app

    run_app(ctx)


def build_tab(ctx, parent):
    """Тот же мод вкладкой хаба: окно строится внутри рамки вкладки, mainloop не нужен."""
    from mkga_oldversion.ui import OldVersionWindow

    return OldVersionWindow(ctx, parent=parent)
