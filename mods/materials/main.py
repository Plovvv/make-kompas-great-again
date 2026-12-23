"""Мод «Свои материалы»: библиотека материалов, материал детали и деталям сборки, обмен файлом."""


def run(ctx):
    from mkga_materials.ui import run_app

    run_app(ctx)


def build_tab(ctx, parent):
    """Тот же мод вкладкой хаба: окно строится внутри рамки вкладки, mainloop не нужен."""
    from mkga_materials.ui import MaterialsWindow

    return MaterialsWindow(ctx, parent=parent)
