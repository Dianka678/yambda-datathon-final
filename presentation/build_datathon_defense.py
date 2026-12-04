"""Build the warm, opening-deck style defense with a detailed technical appendix."""

import argparse
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas

import build_dashboard_defense as d
from build_pdf import H, ROOT, W, setup_fonts


def code(pdf, lines, top=169):
    height = 31 + 21*len(lines)
    d.box(pdf, 54, top, 850, height, HexColor("#29241f"))
    pdf.setFillColor(HexColor("#f4eadc"))
    pdf.setFont("Courier", 14)
    for i, line in enumerate(lines):
        if pdf.stringWidth(line, "Courier", 14) > 815:
            raise ValueError(f"SQL line overflows: {line}")
        pdf.drawString(72, H-top-26-21*i, line)
    return top+height


def field(pdf, name, detail, x, top, width=404):
    d.draw(pdf, name, x, top, width, 16, d.REC, True)
    d.draw(pdf, detail, x, top+26, width, 15)


def plot_bar(pdf, x, y, width, percent, color, label):
    pdf.setFillColor(d.LINE)
    pdf.roundRect(x, H-y-13, width, 12, 4, fill=1, stroke=0)
    pdf.setFillColor(color)
    pdf.roundRect(x, H-y-13, max(1, width*percent/100), 12, 4, fill=1, stroke=0)
    d.draw(pdf, label, x+width+10, y-5, 91, 16, d.INK, True)


def eda(pdf):
    audit = d.experiment("cleaning-audit")
    full = d.experiment("full-profile")
    d.base(pdf, 14, "Что нашли и почистили",
           "Проверили 47 790 449 строк исходного Parquet. Копия совпадает по всем семи полям.",
           ("Открыть аудит очистки", d.REPO+"reports/experiments/cleaning-audit.json"), appendix=True)
    d.draw(pdf, "Лишние копии по типу события, строк", 54, 175, size=19, color=d.REC, bold=True)
    counts = audit["duplicates_by_type"]
    for i, (key, label) in enumerate((
        ("listen", "Прослушивания"), ("like", "Лайки"), ("unlike", "Отмены лайков"),
        ("dislike", "Дизлайки"), ("undislike", "Отмены дизлайков"),
    )):
        y = 212+i*34
        d.draw(pdf, label, 54, y-2, 280, 16)
        plot_bar(pdf, 334, y, 398, 100*counts[key]/240_000, d.REC, d.number(counts[key]))
    d.draw(pdf, "Убрали 236 230 копий (0,49%). В очищенном Parquet осталось 47 554 219 строк. Повторная проверка нашла 0 точных дублей.",
           54, 401, size=17)
    d.draw(pdf, "Разные старты в одном 5-секундном бине сохранили. Если нужен порядок, отмечаем неоднозначность.",
           54, 450, size=14, color=d.MUTED)
    pdf.showPage()

    d.base(pdf, 15, "Почему сохранили 0%, 100% и выше 100%",
           "График показывает доли по всем прослушиваниям. У реакций процент и длительность остаются NULL.",
           ("Распределения, пропуски и исключения", d.REPO+"reports/dataset-profile.md"), appendix=True)
    all_sources = list(full["sources"].values())
    n = sum(row["playback"]["n"] for row in all_sources)
    labels = [("Ровно 0% трека", "pct_eq_0"), ("Ровно 100% трека", "pct_eq_100"), ("Больше 100% трека", "pct_gt_100")]
    d.bars(pdf, [(label, 100*sum(row[key] for row in all_sources)/n, d.ORG) for label, key in labels],
           top=173, scale=60)
    d.draw(pdf, "0% — значение в логе. 100% — реальный пик. Свыше 100% возможно при повторе фрагментов.",
           54, 362, size=18)
    d.draw(pdf, "Длительность треков — 5–2 495 с. Короткие и длинные хвосты сохранили. Пропусков процента и длины у прослушиваний нет.",
           54, 421, size=16, color=d.MUTED)
    pdf.showPage()

    d.base(pdf, 16, "Длина трека меняет смысл глубины",
           "Первые рекомендованные прослушивания позднего окна. Процент и время описывают разные стороны одного старта.",
           ("Медианы и знаменатели по длине", d.REPO+"sql/analysis/003_pair_listens_and_depth.sql"), appendix=True)
    length_rows = {(row["length_segment"]): row for row in d.experiment("postgres-demo-h1")["depth"]
                   if row["period_key"] == "late" and row["source"] == "recommendation"}
    d.draw(pdf, "Длина трека, с", 54, 170, 177, 15, d.MUTED, True)
    d.draw(pdf, "Прослушали больше половины, %", 250, 170, 300, 15, d.MUTED, True)
    d.draw(pdf, "Медиана звучания, с", 609, 170, 250, 15, d.MUTED, True)
    for i, (key, label) in enumerate((("lt120", "До 120"), ("120_to_lt240", "120–239"), ("ge240", "От 240"))):
        row = length_rows[key]
        ratio = 100*row["n_listen_plus"]/row["n_events"]
        time = row["median_played_seconds_est"]
        y = 215+i*52
        d.draw(pdf, label, 54, y-3, 155, 18, d.INK, True)
        d.draw(pdf, f"n = {d.number(row['n_events'])}", 54, y+19, 170, 11, d.MUTED)
        plot_bar(pdf, 250, y, 234, ratio, d.REC, d.percent(ratio, 2))
        plot_bar(pdf, 609, y, 195, 100*time/300, d.ORG, d.number(time)+" с")
    d.draw(pdf, "Секунды звучания = длина трека × доля прослушивания / 100.", 54, 386, size=17, color=d.REC, bold=True)
    d.draw(pdf, "Например, 60 с из 120 — ровно 50%. 150 с из 360 — около 42%. Оба старта ниже нашего порога Listen+.",
           54, 435, size=16, color=d.MUTED)
    pdf.showPage()


def entity(pdf, x, y, title, keys, width=340, height=105):
    d.box(pdf, x, y, width, height)
    d.draw(pdf, title, x+14, y+10, width-28, 18, d.REC, True)
    d.draw(pdf, keys, x+14, y+41, width-28, 15)


def relation(pdf, x1, y1, x2, y2, label, x, y):
    pdf.setLineWidth(1.5)
    pdf.setStrokeColor(d.REC)
    pdf.line(x1, H-y1, x2, H-y2)
    d.draw(pdf, label, x, y, 130, 11, d.MUTED, True)


def database(pdf):
    d.base(pdf, 17, "ER-диаграмма ядра PostgreSQL",
           "PK — ключ таблицы. FK — ссылка на запись другой таблицы. Один запуск может включать несколько партий.",
           ("Открыть фактический DDL", d.REPO+"sql/demo/001_schema.sql"), appendix=True)
    entity(pdf, 54, 169, "core.load_batch", "PK batch_id\nРевизия файла, SHA-256, объём")
    entity(pdf, 569, 169, "core.event", "PK batch_id + source_row\nFK batch_id; семь полей источника")
    entity(pdf, 54, 313, "analytics.analysis_run", "PK analysis_run_id\nГраницы окна, якорь недели")
    entity(pdf, 569, 313, "analytics.run_batch", "PK analysis_run_id + batch_id\nДва FK на запуск и партию")
    relation(pdf, 394, 221, 569, 221, "1 → много", 435, 199)
    relation(pdf, 394, 367, 569, 367, "1 → много", 435, 368)
    relation(pdf, 390, 274, 569, 318, "1 → много", 465, 275)
    d.draw(pdf, "Исходная строка и версия расчёта адресуются независимо. Витрины собираются по analysis_run_id.",
           54, 445, size=15, color=d.MUTED)
    pdf.showPage()

    d.base(pdf, 18, "Как связаны события и артисты",
           "Широкая когорта исследуется в отдельной схеме. Данные загрузили в локальную PostgreSQL.",
           ("Схема research_artist и сверка объёма", d.REPO+"sql/demo/006_artist_research.sql"), appendix=True)
    entity(pdf, 54, 190, "research_artist.events", "PK source_row\n16 751 879 событий; item_id", height=105)
    entity(pdf, 569, 190, "research_artist.item_artist", "item_id и artist_id\n544 687 строк каталога", height=105)
    relation(pdf, 394, 242, 569, 242, "JOIN по item_id", 425, 218)
    d.rows(pdf, [
        ("artist_single", "VIEW оставляет связь, если min(artist_id) = max(artist_id)."),
        ("listen_bins", "VIEW группирует старты по слушателю и времени, помечает неоднозначный бин."),
    ], top=328, space=53, column=230)
    d.draw(pdf, "SQL воспроизвёл 45 141 переключение у 2 790 слушателей.", 54, 446, size=17, color=d.REC, bold=True)
    pdf.showPage()

    d.base(pdf, 19, "Исходные и добавленные поля",
           "В исходной таблице сохраняем семь полей. Признаки и метрики вычисляем на аналитическом слое.",
           ("Витрины пары слушатель–трек и глубины", d.REPO+"sql/analysis/003_pair_listens_and_depth.sql"), appendix=True)
    field(pdf, "uid, item_id, source_time_bin", "Кто слушал, какой трек и в какой 5-секундный интервал.", 54, 176)
    field(pdf, "source, is_eligible, is_listen_plus", "Источник, пригодность первого старта и порог строго больше 50%.", 510, 176)
    field(pdf, "event_type, is_organic", "Прослушивание или реакция. Источник 0 — рекомендации, 1 — сам.", 54, 271)
    field(pdf, "week_index, period_key, length_segment", "Неделя, окно и группа длины. Позволяют сравнивать одинаковые срезы.", 510, 271)
    field(pdf, "played_ratio_pct, track_length_seconds", "Исходная глубина в процентах и полная длина трека в секундах.", 54, 366)
    field(pdf, "n_events, n_listen_plus, n_users, median_seconds", "Знаменатель, числитель, охват и типичное время звучания.", 510, 366)
    pdf.showPage()

    d.base(pdf, 20, "Что ещё посчитали заранее",
           "Разделяем события, агрегаты и историю. Так одна метрика считается одинаково в отчёте и на дашборде.",
           ("Счётчики пары и правила источника", d.REPO+"sql/analysis/003_pair_listens_and_depth.sql"), appendix=True)
    d.rows(pdf, [
        ("Пара слушатель–трек", "n_listens, n_organic, n_recommendation дают повторные старты по источникам. n_unresolved_source сохраняет случаи с неизвестным источником."),
        ("Трек и неделя", "bi.track_week_kpi_cache отдельно хранит счётчики прослушиваний, лайков, дизлайков и отмен. Это агрегат событий."),
        ("История для ML", "ml.h1_training отдаёт прошлые старты и давность. Текущий played_ratio_pct используется только для формирования метки target."),
    ], top=173, space=87, column=248)
    d.draw(pdf, "Точные копии сворачиваются в анализе. Исходные поля сохраняются для повторной проверки.", 54, 442, size=15, color=d.MUTED)
    pdf.showPage()


def approach(pdf):
    d.base(pdf, 4, "Как находим точки для разбора",
           "Сначала считаем сопоставимые доли по неделям. Затем разбираем следующие старты на выбранном отрезке.",
           ("Протокол, знаменатели и фильтры", d.REPO+"docs/dashboard-defense-technical.md"))
    d.rows(pdf, [
        ("Сопоставимые старты", "Берём первое наблюдаемое прослушивание пары слушатель–трек. Глубокий старт — больше половины трека. Доли считаем внутри источника."),
        ("Сигнал по неделям", "Доля самостоятельных первых стартов выросла, доля глубоких стартов из рекомендаций упала. Сравниваем с предыдущей полной неделей."),
        ("После выбора артиста", "Проверяем следующий старт за 24 часа и время до другого трека артиста. Учитываем только эпизоды с полным сроком наблюдения."),
    ], top=168, space=87, column=224)
    d.draw(pdf, "Сигнал помогает выбрать эпизоды для исследования. Эффект новой выдачи проверяем в эксперименте.", 54, 447, size=15, color=d.MUTED)
    pdf.showPage()


def dashboard(pdf):
    d.base(pdf, 8, "Как продуктовый аналитик работает с дашбордом",
           "Цель — найти, где рекомендации могли бы быстрее подхватить самостоятельный выбор слушателя.",
           ("Перейти к демо 37-й недели", d.BOARD+"?week=37#weekly"))
    d.rows(pdf, [
        ("1. Найти неделю", "На жёлтой точке сравнить долю самостоятельных стартов и долю рекомендованных треков, которые слушали больше половины."),
        ("2. Проверить переходы", "Открыть следующий старт за 24 часа. Посмотреть источник и продолжение по артисту. Отсчёт идёт от запуска выбранного трека."),
        ("3. Выбрать эксперимент", "Проверить, в каких случаях другой трек артиста появляется позже. Сравнить прогнозы модели с фактом в разделе «Модели»."),
    ], top=171, space=88, column=220)
    d.draw(pdf, "Фильтр недели меняет выборку исходных стартов, у каждого остаются полные сутки наблюдения.",
           54, 443, size=15, color=d.MUTED)
    pdf.showPage()


def queries(pdf):
    d.base(pdf, 21, "SQL для недельного графика",
           "Читаем опубликованную витрину. Драйвер связывает версию, окно и группу длины как параметры $1–$3.",
           ("SQL витрины по неделям и ключ индекса", d.REPO+"sql/analysis/005_dashboard_weeks.sql"), appendix=True)
    end = code(pdf, [
        "SELECT week_index + 1 AS week, source,",
        "       n_events, n_listen_plus, n_users, is_partial_week,",
        "       round(100.0 * n_listen_plus / nullif(n_events, 0), 2)",
        "           AS listen_plus_pct",
        "FROM bi.h1_dashboard_weekly",
        "WHERE analysis_run_id = $1 AND period_key = $2",
        "  AND length_segment = $3",
        "ORDER BY week_index, source",
    ])
    d.draw(pdf, "Источник выгрузки weeks.js — bi.h1_dashboard_weekly. В режиме «Источник старта» делим n_events на сумму стартов обоих источников.",
           54, end+23, size=16)
    pdf.showPage()

    d.base(pdf, 22, "SQL для ключевых метрик H1",
           "Читаем числитель, знаменатель, охват и медианы из опубликованной версии.",
           ("SQL витрины ключевых метрик", d.REPO+"sql/analysis/004_dashboard_ml.sql"), appendix=True)
    end = code(pdf, [
        "SELECT source, n_events, n_listen_plus, n_users,",
        "       median_seconds, median_ratio_pct",
        "FROM bi.h1_dashboard",
        "WHERE analysis_run_id = $1 AND period_key = 'late'",
        "  AND length_segment = 'all'",
        "ORDER BY source",
    ])
    d.draw(pdf, "Контроль: 14 976 / 20 160 из рекомендаций и 4 845 / 9 581 при самостоятельном выборе.",
           54, end+22, size=17, color=d.REC, bold=True)
    d.draw(pdf, "Переходы по артистам и модели публикуются отдельными агрегатами. Их фильтры используют собственные выборки.",
           54, end+80, size=15, color=d.MUTED)
    pdf.showPage()

    d.base(pdf, 23, "Материализация, обновление и триггер",
           "VIEW хранит логику запроса. MATERIALIZED VIEW хранит рассчитанные строки до обновления.",
           ("Триггер, индексы и SQL выпуска", d.REPO+"sql/analysis/004_dashboard_ml.sql"), appendix=True)
    d.rows(pdf, [
        ("1. Загрузить", "COPY FROM STDIN после проверки ревизии и SHA-256. ANALYZE обновляет статистики таблиц."),
        ("2. Пересчитать", "REFRESH MATERIALIZED VIEW bi.h1_kpi и bi.h1_weekly. Уникальные индексы учитывают версию, окно, длину, источник и для недель week_index."),
        ("3. Опубликовать", "guard_h1_release перед INSERT/UPDATE проверяет четыре сочетания источников и периодов, ненулевые знаменатели и границы числителей."),
    ], top=173, space=85, column=240)
    d.draw(pdf, "На демо чтение агрегата заняло 0,223 мс в одном замере. Пересчёт запускается пакетом, роли дашборда и ML имеют отдельный доступ на чтение.",
           54, 422, size=16, color=d.MUTED)
    pdf.showPage()


def ml_architecture(pdf):
    d.base(pdf, 24, "Как устроены данные и модели ML",
           "Прогноз используем для диагностики. Изменение выдачи проверяем экспериментом с реальными показами.",
           ("Постановка ML, признаки, пропуски и тест", d.REPO+"docs/ml.md"), appendix=True)
    d.rows(pdf, [
        ("Вход и время", "ml.h1_training → локальный Parquet. Счётчики и давность строго до текущего бина. Процент текущего трека формирует только метку."),
        ("База, логрег и CatBoost", "Одна вероятность для всех. Логрег с log1p и масштабированием по обучению. CatBoost разбивает признаки порогами и учитывает неизвестные значения."),
        ("Проверка", "Обучение, валидация и тест идут по времени. Brier — средняя ошибка вероятности в квадрате, ROC-AUC — различимость классов."),
    ], top=173, space=83, column=235)
    d.draw(pdf, "Угасание по артисту задаёт новый кандидат ML: прогноз повторного выбора через 24–48 часов. Его ещё не обучали.",
           54, 435, size=16, color=d.MUTED)
    pdf.showPage()


def conclusion(pdf):
    d.base(pdf, 13, "Выводы и ограничения",
           "После смены артиста есть эпизоды, где самостоятельное продолжение начинается раньше рекомендованного.",
           ("Расчёт, знаменатели и группы", d.REPO+"reports/switch-followup.md"))
    d.rows(pdf, [
        ("Что увидели", "1 109 из 1 365 эпизодов с обоими источниками. Другой трек артиста из рекомендаций начинался позже самостоятельного."),
        ("Что хотим поменять", "В A/B проверить один ранний слот. Затем отдельно проверить вес выбора: дольше сохранять при регулярных возвратах, быстрее снижать после разового всплеска."),
        ("Границы данных", "Видим старты и глубину. Время показов, позиция в выдаче и настроение слушателя неизвестны. Изменение глубины и удержания проверит A/B."),
    ], top=170, space=88, column=235)
    pdf.showPage()


def correlations(pdf, model):
    d.base(pdf, 25, "Какие признаки меняются вместе",
           "Матрица Спирмена для модели глубины на позднем тесте. Каждый коэффициент лежит от −1 до +1.",
           ("Открыть интерактивную матрицу признаков", d.BOARD+"#model-details"), appendix=True)
    names = {
        "seconds_since_user_start": "Интервал",
        "prior_user_starts_1d": "Сутки",
        "prior_active_bins_7d": "Бины 7 дн.",
        "prior_user_starts_30d": "Старты 30 дн.",
        "prior_user_organic_30d": "Сами 30 дн.",
        "prior_track_starts_30d": "Трек 30 дн.",
    }
    correlations = model["depth"]["correlations"]
    x0, y0, cell_width, cell_height = 169, 205, 72, 31
    for i, key in enumerate(correlations["features"]):
        label = names[key]
        d.draw(pdf, label, 53, y0+i*cell_height+4, 111, 12, d.MUTED, True)
        d.draw(pdf, label, x0+i*cell_width, y0-24, cell_width, 10, d.MUTED, True)
    for i, row in enumerate(correlations["rows"]):
        for j, tile in enumerate(row):
            rho = tile["rho"]
            x, top = x0+j*cell_width, y0+i*cell_height
            if rho is not None:
                tint = d.ORG if rho < 0 else d.REC
                weight = abs(rho)*.36
                background = HexColor("#faf6ee")
                pdf.setFillColorRGB(*[(1-weight)*base+weight*ink
                                      for base, ink in zip(background.rgb(), tint.rgb(), strict=True)])
                pdf.roundRect(x, H-top-cell_height+2, cell_width-3, cell_height-3, 4, fill=1, stroke=0)
            d.draw(pdf, d.number(rho, 2) if rho is not None else "—", x+14, top+4, 53, 13)
    d.draw(pdf, "Положительная связь — зелёный тон. Отрицательная — коричневый.", 650, 207, 223, 16, d.MUTED)
    d.draw(pdf, "Вклад признака проверили переобучением. Без интервала между стартами ошибка CatBoost выросла до 0,19926.",
           650, 303, 223, 17, d.INK, True)
    d.draw(pdf, "Корреляцию считали на парах с известными значениями. Диагональ — совпадение признака с самим собой.",
           54, 438, size=14, color=d.MUTED)
    pdf.showPage()


TITLE = "Yambda Datathon | Когда рекомендовать другой трек выбранного артиста"


def draw_deck(pdf):
    setup_fonts()
    d.use_opening_style()
    pdf.setTitle(TITLE)
    d.cover(pdf)
    d.data_and_method(pdf, d.experiment("cleaning-audit"), d.experiment("postgres-artist-research"))
    approach(pdf)
    d.weekly(pdf, d.read("dashboard/weeks.js"), 5)
    d.transitions(pdf, d.experiment("switch-followup"), 6)
    dashboard(pdf)
    models = d.read("dashboard/model-data.js")
    d.prediction(pdf, models, d.experiment("next-organic-artist"), 9)
    d.artist_burst(pdf, d.experiment("artist-bursts"), 11)
    d.experiment_slide(pdf, d.experiment("artist-slot"), 12)
    conclusion(pdf)
    eda(pdf)
    database(pdf)
    queries(pdf)
    ml_architecture(pdf)
    correlations(pdf, models)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"presentation/yambda-datathon-defense.pdf")
    args = parser.parse_args()
    pdf = canvas.Canvas(str(args.output), pagesize=(W, H), pageCompression=1)
    draw_deck(pdf)
    pdf.save()
    print(args.output)


if __name__ == "__main__":
    main()
