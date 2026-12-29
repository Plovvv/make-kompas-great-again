# Ревизия каталога (C09)

Создано `python tools/catalog_audit.py`. Колонки «Решение» и «Замечание» правятся руками.
Галереи сняты с деталей, построенных в КОМПАС-3D v25 (по одному типоразмеру на файл).
Живая проверка 22.12.2026: падение КОМПАС на `festo-qsy-union-y` не повторилось (все Y-тройники и полный тест каталога прошли); объём шкивов GT2 расходится на величину до 1,2e-4 из-за расчёта массы в КОМПАС, модель верна.
Решения: оставить, переименовано, форма исправлена, исправить форму, спорно (решает владелец).

Новые детали 0.21.29 (КОМПАС v25, 28.12.2026): [сухари и заглушки](catalog_audit/c07-0.21.29-1.jpg).

Новые детали 0.21.25 (КОМПАС v25, 27.12.2026): [плоские сухари](catalog_audit/c07-0.21.25-1.jpg), [алюминиевые заглушки](catalog_audit/c07-0.21.25-2.jpg).

Новые детали 0.21.27 (КОМПАС v25, 27.12.2026): [угловые и радиусные заглушки](catalog_audit/c07-0.21.26-1.jpg).

Новые детали 0.21.23 (КОМПАС v25, 27.12.2026): [заглушки сверху](catalog_audit/c07-0.21.23-1.jpg), [опоры](catalog_audit/c07-0.21.23-2.jpg); заглушки со стороны штырьков (рисунок из операций построения, не КОМПАС): [лист](catalog_audit/c07-0.21.23-3.jpg).

Новые детали 0.21.22, построенные в КОМПАС v25 26.12.2026: [лист 1](catalog_audit/c07-0.21.22-1.jpg), [лист 2](catalog_audit/c07-0.21.22-2.jpg).

**Итог на 23.12.2026 (каталог 0.21.17):** у всех файлов есть решение; «исправить форму» и «убрать» не осталось, ни одна деталь не удалена,
поэтому миграция избранного и своих имён не нужна. PR №46 и №47 (уголок Р.С.И. 2029, уши KFL) слиты в main. Порядок в дереве: сначала СОБЕРИЗАВОД, потом остальные
(`catalog.py`, сортировка по `vendor`); в 0.21.15 подкатегория «Уголки» разложена по исполнению (профиль L, крепёжные, литые и кубы, внутренние).
Листы-галереи сняты до 0.21.7; детали, добавленные позже (пневматика SMC KJ/KK130/KM, изделия СОБЕРИЗАВОД из PR №75 и №83), в них отсутствуют: нужны снимки из КОМПАС.

**Спорное для владельца:**
1. Купол гаек DIN 986 и DIN 1587 и размеры вставок и Т-гаек типовые, не из стандарта; `verified` везде «нет» до сверки с оригиналами (C03, нужны PDF стандартов).
2. Не получены источники: PISCO HVFF (PDF пустой), Festo QSM (403); эти детали не добавлены.
3. На чертеже `bracket-sheet-50` (A606) паз не указан, в названии паза нет.


## inserts

Галерея: [inserts.png](catalog_audit/inserts.png)

| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |
|---|---|---|---|---|---|---|---|---|
| `insert-heatset` | insert_knurled | Вставка под вплавление |  | Наружный диаметр | 9f34dd0 | нет | переименовано |  |
| `soberizavod-spacer` | sleeve | Втулка дистанционная | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `soberizavod-thread-bushing` | thread_bushing | Втулка резьбовая | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |

## nuts

Галерея: [nuts.png](catalog_audit/nuts.png)

| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |
|---|---|---|---|---|---|---|---|---|
| `din-6923` | nut_hex_flange | DIN 6923 · Гайка |  | fasten.it/Norms/Norm/DIN_6923 | fc1968b | нет | оставить |  |
| `din-439` | nut_hex | DIN 439 · Гайка |  | boltport.com/standards/din-439 | cd64ec4 | нет | оставить |  |
| `din-934` | nut_hex | DIN 934 · Гайка |  | boltport.com/standards/din-934 | 0cd3130 | нет | оставить |  |
| `din-1587` | nut_cap | DIN 1587 · Гайка |  | boltport.com/standards/din-1587 | 9f34dd0 | нет | форма исправлена | Купол и глухое отверстие вместо цилиндра (размеры купола условные). |
| `din-985` | nut_nyloc | DIN 985 · Гайка |  | boltport.com/standards/din-985 | cd64ec4 | нет | оставить |  |
| `din-986` | nut_cap | DIN 986 · Гайка |  | boltport.com/standards/din-986 | 9f34dd0 | нет | форма исправлена | Купол и глухое отверстие вместо цилиндра (размеры купола условные). |
| `din-557` | nut_square | DIN 557 · Гайка |  | boltport.com/standards/din-557 | 9f34dd0 | нет | оставить |  |
| `din-315` | wing_nut | DIN 315 · Гайка |  | fasten.it/Norms/Norm/DIN_315 | fc1968b | нет | оставить |  |

## other

Галерея: [other.png](catalog_audit/other.png)

| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |
|---|---|---|---|---|---|---|---|---|
| `standoff-hex-ff` | standoff_hex | Стойка гайка-гайка |  | Würth Elektronik WA-SSTIE | 9f34dd0 | нет | переименовано |  |
| `standoff-hex-mf` | standoff_hex | Стойка болт-гайка |  | Würth Elektronik WA-SSTIE | 9f34dd0 | нет | переименовано |  |

## pins

Галерея: [pins.png](catalog_audit/pins.png)

| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |
|---|---|---|---|---|---|---|---|---|
| `din-1481` | pin_spring | DIN 1481 · Штифт |  | ISO 8752 | fc1968b | нет | оставить |  |
| `iso-2338` | pin_dowel | ISO 2338 · Штифт |  | boltport.com/standards/iso-2338 | 00052f2 | нет | оставить |  |
| `iso-2339` | pin_taper | ISO 2339 · Штифт |  | ISO 2339 | fc1968b | нет | оставить |  |
| `iso-8734` | pin_dowel | ISO 8734 · Штифт |  | boltport.com/standards/iso-8734 | 9f34dd0 | нет | оставить |  |
| `din-471` | circlip_ext | DIN 471 · Кольцо |  | boltport.com/standards/din-471 | 9f34dd0 | нет | форма исправлена | добавлены проушины с отверстиями |
| `din-472` | circlip_int | DIN 472 · Кольцо |  | boltport.com/standards/din-472 | 9f34dd0 | нет | форма исправлена | добавлены проушины с отверстиями |

## pneumatics

Галерея: [pneumatics.png](catalog_audit/pneumatics.png)

| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |
|---|---|---|---|---|---|---|---|---|
| `camozzi-6590-bulkhead` | fit_bulkhead | Camozzi 6590 · Соединитель | Camozzi | [ссылка](https://docs.rs-online.com/5ce5/A700000013456676.pdf) | fc1968b | нет | переименовано |  |
| `cn-pneumaticspro-pm-bulkhead` | fit_bulkhead | Pneumatics-Pro PM · Соединитель | Pneumatics-Pro | [ссылка](https://ik.imagekit.io/pneumaticspro/Pneumatics-pro/PDF/Push%20to%20connect%20(Push-in)%20Fittings.pdf) | fc1968b | нет | переименовано |  |
| `festo-qss-bulkhead` | fit_bulkhead | Festo QSS · Соединитель | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fc1968b | нет | переименовано |  |
| `smc-kq2e-bulkhead-female` | fit_bulkhead_female | SMC KQ2E · Соединитель | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fa1f404 | нет | переименовано |  |
| `smc-kq2e-bulkhead-union` | fit_bulkhead | SMC KQ2E · Соединитель | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fc1968b | нет | переименовано |  |
| `festo-qsc-cap` | fit_cap | Festo QSC · Колпачок | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2006/EN/QS_EN.PDF) | 6c897d2 | нет | переименовано |  |
| `pisco-ppf-cap` | fit_cap | PISCO PPF · Колпачок | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 4c745c2 | нет | переименовано |  |
| `smc-kk130-plug-female` | coupler_plug_female | SMC KK130P · Штекер | SMC | [ссылка](https://static.smc.eu/pdf/KK130-B_EU.pdf) | cb71208 | нет | оставить |  |
| `smc-kk130-plug-male` | coupler_plug_male | SMC KK130P · Штекер | SMC | [ссылка](https://static.smc.eu/pdf/KK130-B_EU.pdf) | cb71208 | нет | оставить |  |
| `smc-kk130-socket-female` | coupler_socket_female | SMC KK130S · Розетка | SMC | [ссылка](https://static.smc.eu/pdf/KK130-B_EU.pdf) | cb71208 | нет | оставить |  |
| `smc-kk130-socket-male` | coupler_socket_male | SMC KK130S · Розетка | SMC | [ссылка](https://static.smc.eu/pdf/KK130-B_EU.pdf) | cb71208 | нет | оставить |  |
| `camozzi-6600-cross` | fit_cross | Camozzi 6600 · Крестовина | Camozzi | [ссылка](https://docs.rs-online.com/5ce5/A700000013456676.pdf) | fc1968b | нет | переименовано |  |
| `cn-pneumaticspro-pza-cross` | fit_cross | Pneumatics-Pro PZA · Крестовина | Pneumatics-Pro | [ссылка](https://ik.imagekit.io/pneumaticspro/Pneumatics-pro/PDF/Push%20to%20connect%20(Push-in)%20Fittings.pdf) | fc1968b | нет | переименовано |  |
| `festo-qsx-cross` | fit_cross | Festo QSX · Крестовина | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fc1968b | нет | переименовано |  |
| `pisco-pza-cross` | fit_cross | PISCO PZA · Крестовина | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 5004654 | нет | переименовано |  |
| `smc-kq2tw-cross` | fit_cross | SMC KQ2TW · Крестовина | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fc1968b | нет | переименовано |  |
| `camozzi-6000-male-elbow` | fit_elbow_male | Camozzi S6520, C6520 · Угольник | Camozzi | [ссылка](https://docs.rs-online.com/5ce5/A700000013456676.pdf) | fc1968b | нет | переименовано |  |
| `camozzi-6550-union-elbow` | fit_elbow_union | Camozzi 6550 · Угольник | Camozzi | [ссылка](https://docs.rs-online.com/5ce5/A700000013456676.pdf) | fc1968b | нет | переименовано |  |
| `cn-pneumaticspro-pl-male-elbow` | fit_elbow_male | Pneumatics-Pro PL · Угольник | Pneumatics-Pro | [ссылка](https://ik.imagekit.io/pneumaticspro/Pneumatics-pro/PDF/Push%20to%20connect%20(Push-in)%20Fittings.pdf) | fc1968b | нет | переименовано |  |
| `cn-pneumaticspro-pv-union-elbow` | fit_elbow_union | Pneumatics-Pro PV · Угольник | Pneumatics-Pro | [ссылка](https://ik.imagekit.io/pneumaticspro/Pneumatics-pro/PDF/Push%20to%20connect%20(Push-in)%20Fittings.pdf) | fc1968b | нет | переименовано |  |
| `festo-qsl-male-elbow` | fit_elbow_male | Festo QSL · Угольник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fc1968b | нет | переименовано |  |
| `festo-qsl-union-elbow` | fit_elbow_union | Festo QSL · Угольник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fc1968b | нет | переименовано |  |
| `festo-qsml-male-elbow` | fit_elbow_male | Festo QSML · Угольник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/QSM_EN.PDF) | d6ac4c1 | нет | оставить |  |
| `festo-qsml-union-elbow` | fit_elbow_union | Festo QSML · Угольник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/QSM_EN.PDF) | d6ac4c1 | нет | оставить |  |
| `pisco-plf-female-elbow` | fit_elbow_female | PISCO PLF · Угольник | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 5004654 | нет | переименовано |  |
| `pisco-pv-union-elbow` | fit_elbow_union | PISCO PV · Угольник | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 5004654 | нет | переименовано |  |
| `smc-kj-male-elbow` | fit_elbow_male | SMC KJL · Угольник | SMC | [ссылка](https://static.smc.eu/pdf/KJ.pdf) | cb71208 | нет | оставить |  |
| `smc-kj-union-elbow` | fit_elbow_union | SMC KJL · Угольник | SMC | [ссылка](https://static.smc.eu/pdf/KJ.pdf) | cb71208 | нет | оставить |  |
| `smc-kq2l-male-elbow` | fit_elbow_male | SMC KQ2L · Угольник | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fc1968b | нет | переименовано |  |
| `smc-kq2l-union-elbow` | fit_elbow_union | SMC KQ2L · Угольник | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fc1968b | нет | переименовано |  |
| `pisco-pkd-manifold` | fit_manifold_male | PISCO PKD · Гребёнка | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | b820528 | нет | оставить |  |
| `pisco-pkg-manifold` | fit_manifold_union | PISCO PKG · Гребёнка | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 5004654 | нет | переименовано |  |
| `pisco-pkj-manifold` | fit_manifold_plug | PISCO PKJ · Гребёнка | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | b820528 | нет | оставить |  |
| `smc-km13-manifold` | fit_manifold_union | SMC KM13 · Соединитель | SMC | [ссылка](https://static.smc.eu/pdf/KM_EU.pdf) | cb71208 | нет | оставить |  |
| `smc-km16-manifold` | fit_manifold_union | SMC KM16 · Соединитель | SMC | [ссылка](https://static.smc.eu/pdf/KM_EU.pdf) | cb71208 | нет | оставить |  |
| `pisco-pp-plug` | pneumatic_plug | PISCO PP · Штекер | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf#page=53) | d0097d6 | нет | переименовано |  |
| `smc-kq2p-plug` | plug_shoulder | SMC KQ2P · Штекер | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf#page=32) | 7d1367b | нет | переименовано |  |
| `smc-as-inline` | fit_speed_inline | SMC AS · Дроссель | SMC | [ссылка](https://static.smc.eu/pdf/AS2F_A.pdf) | b820528 | нет | оставить |  |
| `wolun-sl-speed-elbow` | fit_speed_elbow | Wolun SL · Дроссель | Wolun | [ссылка](https://www.woluntech.com/product/sc-control-out-throttle-valve/) | 05e9e9e | нет | переименовано |  |
| `camozzi-6000-male` | fit_male_straight | Camozzi 6512, S6510, C6510 · Штуцер | Camozzi | [ссылка](https://docs.rs-online.com/5ce5/A700000013456676.pdf) | fc1968b | нет | переименовано |  |
| `cn-pneumaticspro-pc-male` | fit_male_straight | Pneumatics-Pro PC · Штуцер | Pneumatics-Pro | [ссылка](https://ik.imagekit.io/pneumaticspro/Pneumatics-pro/PDF/Push%20to%20connect%20(Push-in)%20Fittings.pdf) | fc1968b | нет | переименовано |  |
| `festo-qs-male` | fit_male_straight | Festo QS · Штуцер | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fc1968b | нет | переименовано |  |
| `festo-qsf-female` | fit_female_straight | Festo QSF · Штуцер | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2006/EN/QS_EN.PDF) | 5004654 | нет | переименовано |  |
| `festo-qsm-male` | fit_male_straight | Festo QSM · Штуцер | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/QSM_EN.PDF) | d6ac4c1 | нет | оставить |  |
| `pisco-pcf-female` | fit_female_straight | PISCO PCF · Штуцер | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 5004654 | нет | переименовано |  |
| `smc-kj-female` | fit_female_straight | SMC KJF · Штуцер | SMC | [ссылка](https://static.smc.eu/pdf/KJ.pdf) | cb71208 | нет | оставить |  |
| `smc-kj-male` | fit_male_straight | SMC KJH · Штуцер | SMC | [ссылка](https://static.smc.eu/pdf/KJ.pdf) | cb71208 | нет | оставить |  |
| `smc-kq2h-male` | fit_male_straight | SMC KQ2H · Штуцер | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fc1968b | нет | переименовано |  |
| `camozzi-6000-male-branch-tee` | fit_tee_male | Camozzi S6430, C6430 · Тройник | Camozzi | [ссылка](https://docs.rs-online.com/5ce5/A700000013456676.pdf) | fc1968b | нет | переименовано |  |
| `camozzi-6540-union-tee` | fit_tee_union | Camozzi 6540 · Тройник | Camozzi | [ссылка](https://docs.rs-online.com/5ce5/A700000013456676.pdf) | fc1968b | нет | переименовано |  |
| `cn-pneumaticspro-pb-male-branch-tee` | fit_tee_male | Pneumatics-Pro PB · Тройник | Pneumatics-Pro | [ссылка](https://ik.imagekit.io/pneumaticspro/Pneumatics-pro/PDF/Push%20to%20connect%20(Push-in)%20Fittings.pdf) | fc1968b | нет | переименовано |  |
| `cn-pneumaticspro-pe-union-tee` | fit_tee_union | Pneumatics-Pro PE · Тройник | Pneumatics-Pro | [ссылка](https://ik.imagekit.io/pneumaticspro/Pneumatics-pro/PDF/Push%20to%20connect%20(Push-in)%20Fittings.pdf) | fc1968b | нет | переименовано |  |
| `festo-qsmt-male-branch-tee` | fit_tee_male | Festo QSMT · Тройник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/QSM_EN.PDF) | d6ac4c1 | нет | оставить |  |
| `festo-qsmt-union-tee` | fit_tee_union | Festo QSMT · Тройник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/QSM_EN.PDF) | d6ac4c1 | нет | оставить |  |
| `festo-qst-male-branch-tee` | fit_tee_male | Festo QST · Тройник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fc1968b | нет | переименовано |  |
| `festo-qst-union-tee` | fit_tee_union | Festo QST · Тройник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fc1968b | нет | переименовано |  |
| `pisco-pe-union-tee` | fit_tee_union | PISCO PE · Тройник | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 5004654 | нет | переименовано |  |
| `smc-kj-male-branch-tee` | fit_tee_male | SMC KJT · Тройник | SMC | [ссылка](https://static.smc.eu/pdf/KJ.pdf) | cb71208 | нет | оставить |  |
| `smc-kj-union-tee` | fit_tee_union | SMC KJT · Тройник | SMC | [ссылка](https://static.smc.eu/pdf/KJ.pdf) | cb71208 | нет | оставить |  |
| `smc-kq2t-male-branch-tee` | fit_tee_male | SMC KQ2T · Тройник | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fc1968b | нет | переименовано |  |
| `smc-kq2t-union-tee` | fit_tee_union | SMC KQ2T · Тройник | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fc1968b | нет | переименовано |  |
| `camozzi-6580-union` | fit_union_straight | Camozzi 6580 · Соединитель | Camozzi | [ссылка](https://docs.rs-online.com/5ce5/A700000013456676.pdf) | fc1968b | нет | переименовано |  |
| `cn-pneumaticspro-pu-union` | fit_union_straight | Pneumatics-Pro PU · Соединитель | Pneumatics-Pro | [ссылка](https://ik.imagekit.io/pneumaticspro/Pneumatics-pro/PDF/Push%20to%20connect%20(Push-in)%20Fittings.pdf) | fc1968b | нет | переименовано |  |
| `festo-qs-union` | fit_union_straight | Festo QS · Соединитель | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fc1968b | нет | переименовано |  |
| `festo-qsm-union` | fit_union_straight | Festo QSM · Соединитель | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/QSM_EN.PDF) | d6ac4c1 | нет | оставить |  |
| `pisco-pu-union` | fit_union_straight | PISCO PU · Соединитель | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 5004654 | нет | переименовано |  |
| `smc-kj-union` | fit_union_straight | SMC KJH · Соединитель | SMC | [ссылка](https://static.smc.eu/pdf/KJ.pdf) | cb71208 | нет | оставить |  |
| `smc-kq2h-union` | fit_union_straight | SMC KQ2H · Соединитель | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fc1968b | нет | переименовано |  |
| `smc-vhk-valve` | fit_hand_valve | SMC VHK · Кран | SMC | [ссылка](https://static.smc.eu/pdf/VHK-A_EU.pdf) | b820528 | нет | оставить |  |
| `camozzi-6560-union-y` | fit_y_union | Camozzi 6560 · Тройник | Camozzi | [ссылка](https://docs.rs-online.com/5ce5/A700000013456676.pdf) | fc1968b | нет | переименовано |  |
| `cn-pneumaticspro-py-union-y` | fit_y_union | Pneumatics-Pro PY · Тройник | Pneumatics-Pro | [ссылка](https://ik.imagekit.io/pneumaticspro/Pneumatics-pro/PDF/Push%20to%20connect%20(Push-in)%20Fittings.pdf) | fc1968b | нет | переименовано |  |
| `festo-qsmy-union-y` | fit_y_union | Festo QSMY · Тройник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2022/EN/QSM_EN.PDF) | d6ac4c1 | нет | оставить |  |
| `festo-qsy-male-y` | fit_y_male | Festo QSY · Тройник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fa1f404 | нет | переименовано |  |
| `festo-qsy-union-y` | fit_y_union | Festo QSY · Тройник | Festo | [ссылка](https://ftp.festo.com/public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/QS_EN.PDF) | fc1968b | нет | переименовано |  |
| `pisco-px-male-y` | fit_y_male | PISCO PX · Тройник | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 5004654 | нет | переименовано |  |
| `pisco-py-union-y` | fit_y_union | PISCO PY · Тройник | PISCO | [ссылка](https://cdn.shopify.com/s/files/1/2609/9222/files/Pisco_Standard_Series_Push_In_Fittings.pdf) | 5004654 | нет | переименовано |  |
| `smc-kj-union-y` | fit_y_union | SMC KJU · Тройник | SMC | [ссылка](https://static.smc.eu/pdf/KJ.pdf) | cb71208 | нет | оставить |  |
| `smc-kq2u-union-y` | fit_y_union | SMC KQ2U · Тройник | SMC | [ссылка](https://static.smc.eu/pdf/KQ2-C_EU.pdf) | fc1968b | нет | переименовано |  |

## profiles

Галерея: [profiles.png](catalog_audit/profiles.png)

| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |
|---|---|---|---|---|---|---|---|---|
| `angle-alu` | angle_profile | Уголок алюминиевый (L) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | a24a9fb | нет | оставить | владелец: оставить в «Уголках» |
| `bracket-sheet-20` | angle_bracket | Уголок для профиля 20, паз 6 | СОБЕРИЗАВОД | СОБЕРИЗАВОД | a24a9fb | нет | форма исправлена | углы полок скруглены по чертежу |
| `bracket-sheet-30` | angle_bracket | Уголок для профиля 30, паз 8 | СОБЕРИЗАВОД | [ссылка](https://soberizavod.ru/catalog/uglovye_soediniteli_seriya_30/ugolok_30kh30l_e13/) | fa1f404 | нет | форма исправлена | углы полок скруглены по чертежу |
| `bracket-sheet-40` | angle_bracket | Уголок для профиля 40, паз 10 | СОБЕРИЗАВОД | [ссылка](https://soberizavod.ru/catalog/uglovye_soediniteli_seriya_40/ugolok_40kh40l_e18/) | fa1f404 | нет | форма исправлена | углы полок скруглены по чертежу |
| `bracket-sheet-50` | angle_bracket | Уголок для профиля 50 | СОБЕРИЗАВОД | [ссылка](https://soberizavod.ru/catalog/uglovye_soediniteli_seriya_50/ugolok_50kh50l_a606/) | #75 | нет | оставить |  |
| `bracket-sheet-60` | angle_bracket | Уголок для профиля 60, паз 10 | СОБЕРИЗАВОД | [ссылка](https://soberizavod.ru/catalog/uglovye_soediniteli_seriya_60/ugolok_60kh60l_paz_10_c24/) | fa1f404 | нет | форма исправлена | углы полок скруглены по чертежу |
| `purelogic-cast-angle` | angle_cast | Уголок литой 20-45 · PURELOGIC | PURELOGIC | [ссылка](https://spb.purelogic.ru/docs/mekhanika/uglovye_soediniteli_la_lat_e20_e30_e40_e45_e50_dke_manual.pdf) | 10f0f32 | нет | переименовано |  |
| `rsi-1017-cast-angle` | angle_cast | Уголок литой, паз 8 · РСИ 1017 | Р.С.И. | [ссылка](https://www.rsi-llc.ru/catalog/corner/1017.pdf) | 10f0f32 | нет | переименовано |  |
| `sob-corner-cast` | corner_gusset | Уголок литой 20-60 · СОБЕРИЗАВОД | СОБЕРИЗАВОД | [ссылка](https://soberizavod.ru/catalog/uglovye_soediniteli/) | #75 | нет | оставить |  |
| `sob-corner-cube` | corner_cube | Куб 3-сторонний 40, паз 10 | СОБЕРИЗАВОД | [ссылка](https://soberizavod.ru/catalog/3_kh_storonnie_soediniteli_seriya_40/3_kh_storonniy_kubicheskiy_soedinitel_40kh40_paz_10_e47/) | #75 | нет | оставить |  |
| `profile-inner-slot-angles` | angle_inner_slot | Уголок внутр., паз 6 и 8 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/upload/iblock/736/3kkrixvlgyjidcjxq6f1ym9aqxmm67tz/A104-Vnutrenniy-uglovoy-soedinitel_-paz-6.pdf) | 6767335 | нет | форма исправлена | Р.С.И. 2029 уточнён по STEP (PR 46) |
| `rsi-2033-slot-angle` | angle_rsi_slot | Уголок внутр., паз 10 · РСИ 2033 | Р.С.И. | [ссылка](https://www.rsi-llc.ru/catalog/corner/2033.pdf) | fa57673 | нет | переименовано |  |
| `rsi-inner-flat-angle` | angle_rsi_flat | Уголок плоский, паз 8 · РСИ | Р.С.И. | [ссылка](https://www.rsi-llc.ru/catalog/vnutrennie-uglovye-soediniteli/325.1200A.01.pdf) | 6767335 | нет | переименовано |  |
| `sob-corner-inner` | inner_threaded | Уголок внутр. · СОБЕРИЗАВОД | СОБЕРИЗАВОД | [ссылка](https://soberizavod.ru/catalog/vnutrennie_uglovye_soediniteli/) | #75 | нет | оставить |  |
| `sz-end-cap` | end_cap | Заглушка торцевая 20-60 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/zaglushki_tortsevye_seriya_20/zaglushka_tortsevaya_20_kh_20_h17/) | a0d4bf7 | нет | оставить |  |
| `sz-end-cap-alu` | cap_plate | Заглушка торцевая алюминиевая | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/zaglushki_tortsevye_seriya_20/alyuminievaya_tortsevaya_zaglushka_20kh20_chernaya_b510/) | 4a0dd97 | нет | оставить |  |
| `sz-end-cap-bend` | end_cap_bend | Заглушка торцевая угловая R90 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/zaglushki_tortsevye_seriya_40/zaglushka_tortsevaya_80_kh_80_22_r90_a800/) | f5032bf | нет | оставить |  |
| `sz-end-cap-corner` | end_cap_l | Заглушка торцевая угловая | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/zaglushki_tortsevye_seriya_30/zaglushka_tortsevaya_60_kh_60_22_c22/) | 4df2e1e | нет | оставить |  |
| `sz-end-cap-round` | end_cap_quarter | Заглушка торцевая радиусная | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/zaglushki_tortsevye_seriya_20/zaglushka_tortsevaya_20_kh_20r_f36/) | 4df2e1e | нет | оставить |  |
| `sz-end-cap-sector` | end_cap_sector | Заглушка торцевая секторная | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/zaglushki_tortsevye_seriya_30/zaglushka_tortsevaya_30_kh_30r45_a797/) | f5032bf | нет | оставить |  |
| `sz-end-cap-triangle` | end_cap_triangle | Заглушка торцевая треугольная | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/zaglushki_tortsevye_seriya_40/zaglushka_tortsevaya_40_kh_40t_a799/) | f5032bf | нет | оставить |  |
| `sz-end-cap-wide` | end_cap_grid | Заглушка торцевая широкая | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/zaglushki_tortsevye_seriya_20/zaglushka_tortsevaya_20_kh_60_h27/) | 5bd7d32 | нет | оставить |  |
| `sz-slot-cover` | slot_cap | Заглушка в паз 6-10 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/zaglushki_dlya_paza/zaglushka_dlya_paza_6_mm_chernaya_z15/) | a0d4bf7 | нет | оставить |  |
| `ldo-gt2-toothed-idler` | pulley_gt2 | Ролик натяжной GT2 · LDO | LDO | [ссылка](https://ooznest.co.uk/wp-content/uploads/2020/02/2GT-Toothed-Idler-20-Tooth-5mm-Bore-6mm-Belt-Drawing.pdf) | 10e4c12 | нет | переименовано |  |
| `lead-screw` | lead_screw | Винт ходовой Tr | СОБЕРИЗАВОД | СОБЕРИЗАВОД | 0775060 | нет | переименовано |  |
| `pulley-gt2` | pulley_gt2 | Шкив GT2 (шаг 2 мм) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | 0775060 | нет | переименовано |  |
| `soberizavod-idler` | pulley | Ролик натяжной для ремня | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `profile-15` | tslot_profile | Профиль серии 15 (паз 3) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | ac52ac1 | нет | переименовано |  |
| `profile-20` | tslot_profile | Профиль серии 20 (паз 6) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | ac52ac1 | нет | переименовано |  |
| `profile-20v` | tslot_profile | Профиль 20 V-паз (паз 6) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | ac52ac1 | нет | переименовано |  |
| `profile-30` | tslot_profile | Профиль серии 30 (паз 8) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | ac52ac1 | нет | переименовано |  |
| `profile-40` | tslot_profile | Профиль серии 40 (паз 10) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | ac52ac1 | нет | переименовано |  |
| `profile-45` | tslot_profile | Профиль серии 45 (паз 10) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | ac52ac1 | нет | переименовано |  |
| `profile-50` | tslot_profile | Профиль серии 50 (паз 10) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | ac52ac1 | нет | переименовано |  |
| `profile-60` | tslot_profile | Профиль серии 60 (паз 10) | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `leveling-foot` | leveling_foot | Опора регулируемая | СОБЕРИЗАВОД | СОБЕРИЗАВОД | a24a9fb | нет | переименовано |  |
| `soberizavod-base-bracket` | base_bracket | Площадка опорная под профиль | СОБЕРИЗАВОД | СОБЕРИЗАВОД | f3399b5 | нет | оставить |  |
| `soberizavod-base-cross` | base_cross | Площадка опорная с рёбрами | СОБЕРИЗАВОД | СОБЕРИЗАВОД | f3399b5 | нет | оставить |  |
| `soberizavod-rubber-foot` | rubber_foot | Резиновая ножка | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `soberizavod-swivel-foot` | swivel_foot | Опора шарнирная резьбовая | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `soberizavod-swivel-foot-hex` | swivel_hex | Опора шарнирная, шестигранник | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/opory_reguliruemye/opora_rezbovaya_sharnirnaya_f25_m10kh30_a952/) | 5bd7d32 | нет | оставить |  |
| `soberizavod-swivel-foot-ribbed` | swivel_ribbed | Опора шарнирная, купол с рёбрами | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/opory_reguliruemye/opora_rezbovaya_sharnirnaya_f50_m10kh45_a954/) | 3f52a82 | нет | оставить |  |
| `soberizavod-vibro-mount` | vibro_mount | Виброопора для станков | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/opory_reguliruemye/vibroopory_dlya_stankov_f80_m12kh49_c378/) | 3f52a82 | нет | оставить |  |
| `sz-handle-plastic` | handle_u | Ручка-скоба пластиковая 90-140 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/ruchki/ruchka_dvernaya_plastikovaya_90_mm_a813/) | a0d4bf7 | нет | оставить |  |
| `sz-handle-tube` | handle_tube | Ручка из трубы 200-400 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/ruchki/ruchka_dvernaya_alyuminievaya_200_mm_a344/) | a0d4bf7 | нет | оставить |  |
| `sz-hinge-alu` | hinge | Петля алюминиевая 20-40 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/petli_zamki_zashchelki_serii_20/petlya_alyuminievaya_20_20_h42/) | a0d4bf7 | нет | оставить |  |
| `sz-hinge-plastic` | hinge | Петля пластиковая 30-40 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/petli_zamki_zashchelki_seriya_30/petlya_plastikovaya_30_30_t33/) | a0d4bf7 | нет | оставить |  |
| `soberizavod-latch-bolt` | latch_bolt | Защёлка-засов | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #83 | нет | оставить |  |
| `plate-g` | plate_poly | Пластина Г-образная | СОБЕРИЗАВОД | СОБЕРИЗАВОД | a24a9fb | нет | переименовано |  |
| `plate-straight` | plate_poly | Пластина прямая | СОБЕРИЗАВОД | СОБЕРИЗАВОД | a24a9fb | нет | переименовано |  |
| `plate-t` | plate_poly | Пластина Т-образная | СОБЕРИЗАВОД | СОБЕРИЗАВОД | a24a9fb | нет | переименовано |  |
| `plate-u` | plate_poly | Пластина под углом | СОБЕРИЗАВОД | СОБЕРИЗАВОД | a24a9fb | нет | переименовано |  |
| `plate-x` | plate_poly | Пластина крестовая | СОБЕРИЗАВОД | СОБЕРИЗАВОД | a24a9fb | нет | переименовано |  |
| `roller-double` | roller_double | Ролик V-образный двойной | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `roller-plain` | roller_wheel | Ролик гладкий, паз 6 | СОБЕРИЗАВОД | СОБЕРИЗАВОД | 0298ebf | нет | переименовано |  |
| `roller-plate` | roller_plate | Пластина роликовой каретки | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `roller-v` | roller_wheel | Ролик V-образный, паз 6 | СОБЕРИЗАВОД | СОБЕРИЗАВОД | 0298ebf | нет | переименовано |  |
| `plate-nut2` | plate_nut2 | Т-гайка плоская двойная | СОБЕРИЗАВОД | СОБЕРИЗАВОД | bc6dc01 | нет | переименовано |  |
| `romb-nut` | romb_nut | Ромб-гайка, паз 8 и 10 | СОБЕРИЗАВОД | СОБЕРИЗАВОД | bc6dc01 | нет | переименовано |  |
| `romb-sukhar` | romb_nut | Ромб-сухарь, паз 6 и 10 | СОБЕРИЗАВОД | СОБЕРИЗАВОД | bc6dc01 | нет | переименовано |  |
| `sz-nut-square-slot` | slot_block | Гайка квадратная, паз 6-10 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_6/gayka_kvadratnaya_m4_paz_6_f27/) | a0d4bf7 | нет | оставить |  |
| `sz-stanochny-sukhar` | hammer_nut | Станочный сухарь, паз 8-32 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/stanochnye_sukhari/stanochnyy_sukhar_m6_paz_8_kl_pr_10_9_c135/) | f3399b5 | нет | оставить |  |
| `sz-sukhar-ball-10` | ball_nut | Сухарь с фиксатором, паз 10 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_10/sukhar_pazovyy_s_fiksatorom_m5_paz_10_c175/) | f5032bf | нет | оставить |  |
| `sz-sukhar-ball-6` | ball_nut | Сухарь с фиксатором, паз 6 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_6/sukhar_pazovyy_s_fiksatorom_m3_paz_6_a134/) | f5032bf | нет | оставить |  |
| `sz-sukhar-ball-8` | ball_nut | Сухарь с фиксатором, паз 8 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_8/sukhar_pazovyy_s_fiksatorom_m6_paz_8_seriya_40_c329/) | f5032bf | нет | оставить |  |
| `sz-sukhar-double` | double_nut | Сухарь пазовый двойной, паз 10 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_10/sukhar_pazovyy_m8_l_60mm_paz_10_c167/) | f5032bf | нет | оставить |  |
| `sz-sukhar-flat` | flat_nut | Сухарь пазовый плоский, паз 6-10 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_6/sukhar_pazovyy_ploskiy_m3_paz_6_a210/) | 4a0dd97 | нет | оставить |  |
| `sz-sukhar-slot` | slot_block | Сухарь пазовый, паз 6-10 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_6/sukhar_pazovyy_m3_paz_6_a131/) | a0d4bf7 | нет | оставить |  |
| `sz-sukhar-slot-40` | slot_block | Сухарь длинный 20 мм, паз 8 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_8/sukhar_pazovyy_m4_paz_8_seriya_40_c391/) | f3399b5 | нет | оставить |  |
| `sz-sukhar-slot-a` | slot_block | Сухарь пазовый, исполнение 2 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_6/sukhar_pazovyy_m4_paz_6_a263/) | f3399b5 | нет | оставить |  |
| `sz-sukhar-slot-c` | slot_block | Сухарь с канавкой, паз 8-10 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_8/sukhar_pazovyy_m4_paz_8_c50/) | f3399b5 | нет | оставить |  |
| `sz-sukhar-slot-h` | slot_block | Сухарь пазовый узкий, паз 6 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_6/sukhar_pazovyy_m3_paz_6_s34/) | f3399b5 | нет | оставить |  |
| `sz-sukhar-slot-stainless` | slot_block | Сухарь пазовый нерж., паз 6-10 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_6/sukhar_pazovyy_m4_paz_6_nerzh_a865/) | f3399b5 | нет | оставить |  |
| `sz-sukhar-tab-10a` | tab_nut | Сухарь с лапкой, паз 10, A363+ | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_10/sukhar_pazovyy_m4_s_lapkoy_paz_10_a363/) | f5032bf | нет | оставить |  |
| `sz-sukhar-tab-10b` | tab_nut | Сухарь с лапкой, паз 10, B22+ | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_10/sukhar_pazovyy_m4_s_lapkoy_paz_10_b29/) | f5032bf | нет | оставить |  |
| `sz-sukhar-tab-8a` | tab_nut | Сухарь с лапкой, паз 8, A359+ | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_8/sukhar_pazovyy_m4_s_lapkoy_paz_8_a359/) | f5032bf | нет | оставить |  |
| `sz-sukhar-tab-8b` | tab_nut | Сухарь с лапкой, паз 8, B25+ | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_pazovye_paz_8/sukhar_pazovyy_m4_s_lapkoy_paz_8_b25/) | f5032bf | нет | оставить |  |
| `sz-t-track-nut` | hammer_nut | Сухарь для T-track M6-M8 | СОБЕРИЗАВОД | [ссылка](https://www.soberizavod.ru/catalog/sukhari_dlya_t_track/sukhar_dlya_t_track_m6_siniy_b724/) | f3399b5 | нет | оставить |  |
| `t-bolt` | t_bolt | Болт Т-образный, паз 8 и 10 | СОБЕРИЗАВОД | СОБЕРИЗАВОД | bc6dc01 | нет | переименовано |  |
| `t-nut-profile` | t_nut_swivel | Т-гайка поворотная, паз 6-10 | СОБЕРИЗАВОД | СОБЕРИЗАВОД | 9f34dd0 | нет | форма исправлена | поворотная гайка B802-B809 вместо бруска McMaster |
| `tnut-slot` | hammer_nut | Т-гайка молоток | СОБЕРИЗАВОД | СОБЕРИЗАВОД | bc6dc01 | нет | переименовано |  |

## screws

Галерея: [screws.png](catalog_audit/screws.png)

| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |
|---|---|---|---|---|---|---|---|---|
| `din-6921` | hex_flange_bolt | DIN 6921 · Болт |  | fasten.it/Norms/Norm/DIN_6921 | fc1968b | нет | оставить |  |
| `din-931` | hex_bolt | DIN 931 · Болт |  | boltport.com/standards/din-931 | cd64ec4 | нет | оставить |  |
| `din-933` | hex_bolt | DIN 933 · Болт |  | boltport.com/standards/din-933 | cd64ec4 | нет | оставить |  |
| `din-960` | hex_bolt | DIN 960 · Болт |  | Размеры головки и длин как у DIN 931 | 9f34dd0 | нет | оставить |  |
| `din-961` | hex_bolt | DIN 961 · Болт |  | Размеры головки и длин как у DIN 933 | 9f34dd0 | нет | оставить |  |
| `din-6912` | cap_screw | DIN 6912 · Винт |  | boltport.com/standards/din-6912 | 9f34dd0 | нет | оставить |  |
| `din-7984` | cap_screw | DIN 7984 · Винт |  | boltport.com/standards/din-7984 | 00052f2 | нет | оставить |  |
| `din-7991` | csk_screw | DIN 7991 · Винт |  | fasteners.eu/standards/din/7991 | 0cd3130 | нет | оставить |  |
| `din-912` | cap_screw | DIN 912 · Винт |  | Размеры dk, k, s, t, b | 0cd3130 | нет | оставить |  |
| `iso-7380-1` | button_screw | ISO 7380-1 · Винт |  | boltport.com/standards/iso-7380 | 0cd3130 | нет | оставить |  |
| `iso-7380-2` | flange_button_screw | ISO 7380-2 · Винт |  | fasteners.eu/standards/ISO/7380-FL | 0cd3130 | нет | оставить |  |
| `din-913` | set_screw | DIN 913 · Винт |  | boltport.com/standards/din-913 | 00052f2 | нет | оставить |  |
| `din-914` | set_screw | DIN 914 · Винт |  | boltport.com/standards/din-914 | 00052f2 | нет | оставить |  |
| `din-916` | set_screw | DIN 916 · Винт |  | boltport.com/standards/din-916 | 00052f2 | нет | оставить |  |
| `din-7985` | cyl_slot_screw | DIN 7985 · Винт |  | boltport.com/standards/din-7985 | 9f34dd0 | нет | оставить |  |
| `din-84` | cyl_slot_screw | DIN 84 · Винт |  | boltport.com/standards/din-84 | 9f34dd0 | нет | оставить |  |
| `din-963` | csk_slot_screw | DIN 963 · Винт |  | boltport.com/standards/din-963 | 9f34dd0 | нет | оставить |  |
| `din-965` | csk_slot_screw | DIN 965 · Винт |  | boltport.com/standards/din-965 | 9f34dd0 | нет | оставить |  |
| `din-580` | eye_bolt | DIN 580 · Рым-болт |  | fasten.it/Norms/Norm/DIN_580 | fc1968b | нет | оставить |  |
| `din-603` | carriage_bolt | DIN 603 · Болт |  | fasteners.eu/standards/DIN/603/ | fc1968b | нет | оставить |  |
| `din-976` | stud | DIN 976-1 · Шпилька |  | fasten.it/Norms/Norm/DIN_976-1 | fc1968b | нет | оставить |  |

## transmission

Галерея: [transmission.png](catalog_audit/transmission.png)

| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |
|---|---|---|---|---|---|---|---|---|
| `bearing-iso15` | bearing_ball | Подшипник шариковый ISO 15 |  | [ссылка](https://www.igus.co.uk/ball-bearings/wiki/ball-bearing-dimension-table) | fa1f404 | нет | переименовано |  |
| `maedler-kfl` | bearing_kfl | Подшипник фланцевый KFL | Mädler | [ссылка](https://smarthost.maedler.de/datenblaetter/K43_473_EN.pdf) | 3617ed0 | нет | форма исправлена | круглые уши (PR 47); видимая вставка: уплотнение, кольцо, стопорные отверстия (размеры условные; проверено на v25, 0.21.11) |
| `maedler-kp` | bearing_kp | Подшипник на лапах KP | Mädler | [ссылка](https://smarthost.maedler.de/datenblaetter/K43_472_EN.pdf) | d2d06d5 | нет | форма исправлена | верх корпуса дугой вместо 24 хорд; видимая вставка: уплотнение, кольцо, стопорные отверстия (размеры условные; проверено на v25, 0.21.11) |
| `elesa-gn2243-coupling-jaw` | coupling_oldham | Муфта кулачковая · GN 2243 | Elesa-Ganter | [ссылка](https://www.elesa-ganter.com/siteassets/PDF/RU/GN%202243.pdf) | fa1f404 | нет | переименовано |  |
| `elesa-gn2264-coupling-rigid` | coupling_rigid | Муфта жёсткая · GN 2264 | Elesa-Ganter | [ссылка](https://www.elesa-ganter.com/siteassets/PDF/RU/GN%202264.pdf) | fa1f404 | нет | переименовано |  |
| `ktr-rotex-gs-jaw` | coupling_jaw | Муфта кулачковая · ROTEX GS | KTR | [ссылка](https://www.morskatedrivetechnology.com/wp-content/uploads/sites/3/2024/08/ROTEX-GS_specs.pdf#page=2) | 1717feb | нет | переименовано |  |
| `misumi-cpdt-disc` | coupling_disc | Муфта 1-дисковая · CPDT | MISUMI | [ссылка](https://pt.misumi-ec.com/files/images/products/docs/flexibleshaftcouplings.pdf#page=10) | 3fedc3d | нет | форма исправлена | тонкий диск с зазорами вместо сплошного цилиндра |
| `misumi-cpdw-disc` | coupling_disc2 | Муфта 2-дисковая · CPDW | MISUMI | [ссылка](https://pt.misumi-ec.com/files/images/products/docs/flexibleshaftcouplings.pdf#page=10) | 3fedc3d | нет | форма исправлена | два диска и проставка вместо сплошного цилиндра |
| `misumi-cpjc-jaw` | coupling_jaw_seats | Муфта кулачковая · CPJC | MISUMI | [ссылка](https://my.misumi-ec.com/vona2/detail/110300125940/) | 1717feb | нет | переименовано |  |
| `misumi-slit-long` | coupling_slit | Муфта щелевая · MISUMI | MISUMI | [ссылка](https://my.misumi-ec.com/vona2/detail/110302557220/) | aeae071 | нет | переименовано |  |
| `soberizavod-coupling-clamp` | coupling_slit | Муфта зажимная · СОБЕРИЗАВОД | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `soberizavod-coupling-rigid` | coupling_setscrew | Муфта жёсткая · СОБЕРИЗАВОД | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `soberizavod-coupling-spiral` | coupling_setscrew | Муфта спиральная · СОБЕРИЗАВОД | СОБЕРИЗАВОД | СОБЕРИЗАВОД | #75 | нет | оставить |  |
| `hiwin-hgh-block` | linear_block | Каретка HGH узкая · HIWIN | HIWIN | [ссылка](https://s3.amazonaws.com/www.motionusa.com/hiwin/2025/HG%20Series_2025.pdf) | fa1f404 | нет | переименовано |  |
| `hiwin-hgr-rail` | linear_rail | Рельс HGR · HIWIN | HIWIN | [ссылка](https://s3.amazonaws.com/www.motionusa.com/hiwin/2025/HG%20Series_2025.pdf) | fa1f404 | нет | переименовано |  |
| `hiwin-hgw-block` | linear_block | Каретка HGW фланцевая · HIWIN | HIWIN | [ссылка](https://s3.amazonaws.com/www.motionusa.com/hiwin/2025/HG%20Series_2025.pdf) | fa1f404 | нет | переименовано |  |
| `hiwin-mgn-block` | linear_block | Каретка MGN мини · HIWIN | HIWIN | [ссылка](https://s3.amazonaws.com/www.motionusa.com/hiwin/2025/MG%20Series-2025.pdf) | fa1f404 | нет | переименовано |  |
| `hiwin-mgn-rail` | linear_rail | Рельс MGN мини · HIWIN | HIWIN | [ссылка](https://s3.amazonaws.com/www.motionusa.com/hiwin/2025/MG%20Series-2025.pdf) | fa1f404 | нет | переименовано |  |
| `samick-lm-bushing` | linear_bushing | Линейный подшипник LM | SAMICK | [ссылка](https://aimsindustrial.com.au/cdn/shop/files/Samick-Closed-Linear-Bushing-LM-Asian-Standard-Catalogue-Cover-and-Pages-62-63.pdf) | fa1f404 | нет | переименовано |  |
| `samick-lmf-flange` | linear_bushing_flange | Фланцевый LMF (линейный) | SAMICK | [ссылка](https://slsbearings.com/uploads/pdf/Samick_Linear%20Bushing.pdf) | fa1f404 | нет | переименовано |  |
| `samick-sf-shaft` | shaft_round | Вал линейный SF · SAMICK | SAMICK | [ссылка](https://slsbearings.com/uploads/pdf/Samick_Linear%20Bushing.pdf) | fa1f404 | нет | переименовано |  |
| `hiwin-din69051-ballscrew-nut` | ballscrew_nut | Гайка ШВП DIN 69051 · HIWIN | HIWIN | [ссылка](https://mmintercom.com/upload/catalog/product/3696/hiwin%20-%20ballscrews%20and%20accessories.pdf) | fa1f404 | нет | форма исправлена | добавлены крепёжные отверстия фланца по чертежу HIWIN |
| `hiwin-fsi-ballscrew-nut` | ballscrew_nut | Гайка ШВП FSI · HIWIN | HIWIN | [ссылка](https://mmintercom.com/upload/catalog/product/3696/hiwin%20-%20ballscrews%20and%20accessories.pdf) | fa1f404 | нет | форма исправлена | добавлены крепёжные отверстия фланца по чертежу HIWIN |
| `lead-nut-t8-flange` | lead_nut_flange | Гайка ходовая Tr8x8 фланцевая |  | [ссылка](https://handsontec.com/dataspecs/linear%20motion/T8-Copper-Nut.pdf) | fa1f404 | нет | переименовано |  |
| `shaft-support-shf` | shaft_support_shf | Опора вала фланцевая SHF |  | [ссылка](https://cdn.shopify.com/s/files/1/0509/9690/4105/files/SHF_supports_technical_specification.pdf) | fa1f404 | нет | форма исправлена | прорезь зажима, отверстия под зажимной винт и ромбовидный фланец по чертежу; размеры прорези и гнезда условные |
| `shaft-support-sk` | shaft_support_sk | Опора вала на лапах SK |  | [ссылка](https://cdn.shopify.com/s/files/1/0509/9690/4105/files/SK_supports_technical_specification.pdf) | fa1f404 | нет | форма исправлена | прорезь зажима и отверстия под зажимной винт с гнездом по чертежу; размеры прорези и гнезда условные |
| `tbi-bf-support-unit` | screw_support_bf | Опора ШВП BF (плав.) | TBI | [ссылка](https://anaheimautomation.com/media/anaheim/files/manuals/linearcomponents/L011178_-_TBI_Support_Unit_BF_Series.pdf) | 0155503 | нет | форма исправлена | перерисована по чертежу TBI, таблица TBI |
| `tbi-bk-support-unit` | screw_support_bk | Опора ШВП BK (фикс.) | TBI | [ссылка](https://anaheimautomation.com/media/anaheim/files/manuals/linearcomponents/L011175_-_TBI_Support_Unit_BK_Series.pdf) | fa1f404 | нет | форма исправлена | перерисована по чертежу TBI |

## washers

Галерея: [washers.png](catalog_audit/washers.png)

| id | форма | в дереве | производитель | источник | добавлено | verified | решение | замечание |
|---|---|---|---|---|---|---|---|---|
| `din-125-a` | washer_flat | DIN 125 A · Шайба |  | boltport.com/standards/din-125-a | 0cd3130 | нет | оставить |  |
| `din-125-b` | washer_flat | DIN 125 B · Шайба |  | boltport.com/standards/din-125-b | 9f34dd0 | нет | оставить |  |
| `din-433` | washer_flat | DIN 433 · Шайба |  | boltport.com/standards/din-433 | 9f34dd0 | нет | оставить |  |
| `din-9021` | washer_flat | DIN 9021 · Шайба |  | boltport.com/standards/din-9021. Заголов | cd64ec4 | нет | оставить |  |
| `din-127-b` | washer_spring | DIN 127 B · Шайба |  | boltport.com/standards/din-127-b | 0cd3130 | нет | оставить |  |
| `din-6797` | washer_tooth_ext | DIN 6797 · Шайба |  | boltport.com/standards/din-6797 | 9f34dd0 | нет | форма исправлена | добавлены зубья (условные) |
| `din-6798-a` | washer_tooth_ser | DIN 6798 A · Шайба |  | fasten.it/Norms/Norm/DIN_6798 | fc1968b | нет | форма исправлена | добавлены зубья (условные) |
| `din-6798-j` | washer_tooth_int | DIN 6798 J · Шайба |  | fasten.it/Norms/Norm/DIN_6798 | fc1968b | нет | форма исправлена | добавлены зубья (условные) |
| `din-7980` | washer_spring | DIN 7980 · Шайба |  | boltport.com/standards/din-7980 | 9f34dd0 | нет | оставить |  |
| `din-93` | washer_tab | DIN 93 · Шайба |  | fasten.it/Norms/Norm/DIN_93 | fc1968b | нет | оставить |  |
