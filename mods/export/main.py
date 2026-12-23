"""Мод «Экспорт сборки»: STEP и STL деталей, DXF развёрток, PDF готовых чертежей одной пачкой."""


def run(ctx):
    from mkga_export.ui import run_app

    run_app(ctx)


def build_tab(ctx, parent):
    """Тот же мод вкладкой хаба: окно строится внутри рамки вкладки, mainloop не нужен."""
    from mkga_export.ui import ExportWindow

    return ExportWindow(ctx, parent=parent)
