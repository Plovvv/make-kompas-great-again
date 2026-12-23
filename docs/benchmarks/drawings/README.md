# Чертежи для замера «модель по чертежу» (A30)

Десять чертежей деталей и одна ловушка (чертёж без диаметра отверстий). Чертежи свои, нарисованы
`tools/gen_drawing_set.py` (только Pillow); размеры отличаются от образцов в `mkga/ai/recipes`, эталон каждой детали это образец с новыми размерами.
Ожидаемые объём, габарит и масса лежат в `drawings.json` (по формуле `expect` образца).

```
python tools/bench_recipes.py drawing-prompt 3 --guide      # текст запроса к модели (картинку приложить)
python tools/bench_recipes.py score ПАПКА --from-drawing    # NN-<модель>.mkga.json или NN-<модель>.question.txt
python tools/bench_recipes.py table отчёт.json --from-drawing
```

Статусы: `ok`; `volume_mismatch`, `build_error`, `recipe_error` как в A10; `asked` (на чертеже 11 модель спросила
размер, это успех); `should_ask` (на неполном чертеже построила); `needless_ask` (все размеры есть, а модель спросила).
Масса считается по плотности стали 7,85 г/см³ и сверяется с эталоном.

Результаты: [`../ai-recipes.md`](../ai-recipes.md), раздел «Модель по чертежу».
