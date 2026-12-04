"""Build the dashboard-led defense PDF from checked release aggregates."""

import argparse
import json
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas

from build_pdf import H, ROOT, W, setup_fonts, text

BG, WHITE, INK, MUTED, REC, ORG, FACT, LINE = map(
    HexColor, ("#f5f3fa", "#ffffff", "#282640", "#57536e", "#6451bc", "#ad4f60", "#277568", "#e5e0ef")
)
BOARD = "https://dianka678.github.io/yambda-datathon-final/"
REPO = "https://github.com/Dianka678/yambda-datathon-final/blob/main/"
OPENING_STYLE = False


def use_opening_style():
    global BG, WHITE, INK, MUTED, REC, ORG, FACT, LINE, OPENING_STYLE
    BG, WHITE, INK, MUTED, REC, ORG, FACT, LINE = map(
        HexColor, ("#efe5d5", "#fff9ee", "#2b2521", "#665951", "#52634d", "#985339", "#446080", "#d7c9b9")
    )
    OPENING_STYLE = True


def read(relative):
    payload = (ROOT / relative).read_text(encoding="utf-8")
    return json.loads(payload.split("=", 1)[1].strip().removesuffix(";") if relative.endswith(".js") else payload)


def experiment(name):
    return read(f"reports/experiments/{name}.json")


def number(value, digits=0):
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",").replace("-", "−")


def percent(value, digits=1):
    return number(value, digits) + "%"


def draw(pdf, value, x, y, width=842, size=18, color=None, bold=False):
    renderer = getattr(pdf, "record_text", text)
    return renderer(pdf, value, x, y, width, size, INK if color is None else color, bold)


def box(pdf, x, top, width, height, tone=None):
    pdf.setFillColor(WHITE if tone is None else tone)
    pdf.setStrokeColor(LINE)
    pdf.roundRect(x, H-top-height, width, height, 11, fill=1, stroke=1)


def base(pdf, n, title, subtitle=None, source=None, appendix=False):
    if OPENING_STYLE:
        pdf.linearGradient(0, 0, W, H, [HexColor("#e3d6c2"), BG, HexColor("#faf6ee")])
    else:
        pdf.setFillColor(BG)
        pdf.rect(0, 0, W, H, stroke=0, fill=1)
    pdf.setFillColor(REC)
    pdf.roundRect(54, H-38, 43, 4, 2, fill=1, stroke=0)
    draw(pdf, title, 54, 48, size=31, bold=True)
    if subtitle:
        draw(pdf, subtitle, 54, 115, size=16, color=MUTED)
    draw(pdf, str(n), 885, 490, 32, 11, MUTED)
    if source:
        label, url = source
        draw(pdf, label, 54, 489, 810, 12, REC, True)
        pdf.linkURL(url, (54, 31, 54 + min(len(label)*7, 805), 53))
    if appendix:
        draw(pdf, "Приложение", 770, 24, 100, 11, MUTED)


def rows(pdf, content, top=193, space=83, column=310):
    for number_, (title, detail) in enumerate(content):
        y = top + number_ * space
        pdf.setStrokeColor(LINE)
        pdf.line(54, H-y+9, 906, H-y+9)
        draw(pdf, title, 54, y, column-18, 17, REC, True)
        draw(pdf, detail, 54+column, y, 850-column, 17)


def bars(pdf, content, top=193, scale=100):
    for index, (label, value, tone) in enumerate(content):
        y = top + index*57
        draw(pdf, label, 54, y, 310, 17)
        pdf.setFillColor(LINE)
        pdf.roundRect(377, H-y-18, 375, 14, 5, fill=1, stroke=0)
        pdf.setFillColor(tone)
        pdf.roundRect(377, H-y-18, max(1, 375*value/scale), 14, 5, fill=1, stroke=0)
        draw(pdf, percent(value, 2), 771, y-2, 124, 21, INK, True)


def legend(pdf, series, x, top):
    for name, color in series:
        pdf.setFillColor(color)
        pdf.circle(x+4, H-top-6, 4, fill=1, stroke=0)
        draw(pdf, name, x+14, top-1, 310, 12, MUTED)
        x += len(name)*7 + 26


def chart(pdf, labels, series, ticks, x=83, top=192, width=550, height=193, values=False):
    x_at = lambda i: x + i*width/(len(labels)-1)
    y_at = lambda rate: H-top-height + height*(rate-ticks[0])/(ticks[-1]-ticks[0])
    for tick in ticks:
        yy = y_at(tick)
        pdf.setStrokeColor(LINE)
        pdf.line(x, yy, x+width, yy)
        draw(pdf, str(tick), x-27, H-yy-7, 25, 11, MUTED)
    for i, label in enumerate(labels):
        draw(pdf, label, x_at(i)-11, top+height+8, 105, 11, MUTED)
    for readings, color, dashed in series:
        pdf.setStrokeColor(color)
        pdf.setFillColor(color)
        pdf.setLineWidth(2.5)
        pdf.setDash(5, 4) if dashed else pdf.setDash()
        path = pdf.beginPath()
        path.moveTo(x_at(0), y_at(readings[0]))
        for i, rate in enumerate(readings[1:], 1):
            path.lineTo(x_at(i), y_at(rate))
        pdf.drawPath(path)
        pdf.setDash()
        for i, rate in enumerate(readings):
            pdf.circle(x_at(i), y_at(rate), 4, fill=1, stroke=0)
            if values:
                draw(pdf, percent(rate), x_at(i)-15, H-y_at(rate)-22, 65, 12, color, True)


def cover(pdf):
    if OPENING_STYLE:
        pdf.linearGradient(0, 0, W, H, [HexColor("#201b17"), HexColor("#332c26"), HexColor("#55504b")])
        pdf.drawImage(str(ROOT/"presentation/assets/opening-motif.png"), 545, -24, width=470, height=470, mask="auto")
        white, cream = HexColor("#ffffff"), HexColor("#e9dbcb")
        draw(pdf, "Yambda Datathon", 55, 57, 435, 16, cream, True)
        draw(pdf, "Когда рекомендовать\nдругой трек\nвыбранного артиста?", 53, 127, 530, 42, white, True)
        draw(pdf, "Ищем, что изменить в рекомендациях, когда люди чаще выбирают музыку сами, а рекомендованные треки слушают менее глубоко.",
             56, 318, 476, 18, cream)
        draw(pdf, "Как скоро после самостоятельного выбора слушатель начинает другие треки этого артиста?",
             56, 400, 476, 15, cream)
        draw(pdf, "Исследование на Yambda 50M", 56, 461, 465, 14, cream)
        pdf.showPage()
        return
    pdf.setFillColor(BG)
    pdf.rect(0, 0, W, H, stroke=0, fill=1)
    draw(pdf, "Yambda Datathon", 56, 48, size=17, color=REC, bold=True)
    draw(pdf, "Когда рекомендовать другой\nтрек выбранного артиста?", 53, 118, 838, 46, INK, True)
    draw(pdf, "Смотрим, что люди включают дальше, когда рекомендации слушают менее глубоко и чаще выбирают музыку сами.",
         56, 285, 620, 24)
    for i, height in enumerate((19, 33, 62, 87, 43, 23)):
        pdf.setFillColor(REC if i < 4 else ORG)
        pdf.roundRect(722+i*27, H-380-height/2, 11, height, 5, fill=1, stroke=0)
    draw(pdf, "Как скоро после самостоятельного выбора слушатель начинает другие треки этого артиста?",
         56, 401, 625, 16, REC, True)
    draw(pdf, "Yambda 50M · для продуктового аналитика", 56, 465, size=13, color=MUTED)
    pdf.showPage()


def data_and_method(pdf, audit, pg_count):
    base(pdf, 2, "Какие данные лежат в основе дашборда",
         f"Yambda 50M · {number(audit['input_rows'])} исходных событий. Одна строка — прослушивание или реакция.",
         ("Полный профиль и правила очистки", REPO+"reports/dataset-profile.md"))
    rows(pdf, [
        ("Что оставили", "Идентификаторы, время, источник, тип события, доля и длина трека. Каталог связывает трек с артистом."),
        ("Что почистили", f"Свёрнули {number(audit['exact_duplicate_extra_rows'])} точных копий. Временные бины по 5 секунд оставили. При совпадении времени отмечаем неопределённый порядок."),
        ("Что сравниваем", "Глубина = доля первых наблюдаемых прослушиваний, где прошли строго больше половины. Переходы считаем за 24 часа после исходного старта."),
    ], top=176, space=80, column=219)
    draw(pdf, "Поздняя проверка начинается с 22 100 000 относительных секунд. Недели отсчитываем от нуля.", 54, 421, size=15, color=MUTED)
    pdf.showPage()

    base(pdf, 3, "От события до графика",
         "PostgreSQL хранит исходные строки и проверенные срезы. Дашборд загружает опубликованные агрегаты.",
         ("Схема, подключение и контрольный запрос", REPO+"sql/demo/README.md"))
    draw(pdf, "590 351", 54, 179, 360, 48, REC, True)
    draw(pdf, "событие в демонстрационной когорте H1", 54, 250, 350, 18)
    if pg_count:
        draw(pdf, number(pg_count["event_rows"]), 486, 179, 427, 48, REC, True)
        draw(pdf, "событий широкой когорты в схеме research_artist", 486, 250, 392, 18)
        draw(pdf, "SQL подтвердил размер выборки переключений. Сценарии артистов рассчитаны на том же Parquet.",
             54, 367, size=20)
    else:
        draw(pdf, "Широкая когорта", 486, 194, 383, 26, REC, True)
        draw(pdf, "Дополнительные проверки артистов считаются по закреплённому Parquet и каталогу.", 486, 250, 392, 18)
        draw(pdf, "Проверенный релиз H1 даёт недельный график. Дополнительные расчёты загружаются отдельными агрегатами.",
             54, 367, size=20)
    pdf.showPage()


def weekly(pdf, data, num=4):
    weeks = {}
    for row in data["rows"]:
        if row["period_key"] == "overall" and row["length_segment"] == "all" and not row["is_partial_week"]:
            weeks.setdefault(row["week_index"], {})[row["source"]] = row

    def rate(week, source):
        current = weeks[week][source]
        return 100*current["n_listen_plus"]/current["n_events"]

    def organic(week):
        return 100*weeks[week]["organic"]["n_events"]/sum(x["n_events"] for x in weeks[week].values())

    comparisons = [i for i in weeks if i-1 in weeks]
    both = [i for i in comparisons if all(rate(i, s) < rate(i-1, s) for s in ("organic", "recommendation"))]
    base(pdf, num, "37-я неделя даёт повод разобрать рекомендации",
         "Жёлтая точка отмечает неделю, когда выросла доля самостоятельных стартов и упала глубина рекомендаций.",
         ("Открыть 37-ю неделю и нажать на жёлтую точку", BOARD+"?week=37#weekly"))
    for i, (label, before, after, color) in enumerate((
        ("Доля самостоятельных первых стартов", organic(35), organic(36), ORG),
        ("В рекомендациях прослушали больше половины", rate(35, "recommendation"), rate(36, "recommendation"), REC),
        ("В самостоятельных стартах прослушали больше половины", rate(35, "organic"), rate(36, "organic"), ORG),
    )):
        y = 224+i*43
        draw(pdf, label, 54, y, 474, 17)
        draw(pdf, percent(before), 560, y, 118, 19)
        draw(pdf, percent(after), 713, y, 129, 20, color, True)
    draw(pdf, "Неделя 36", 560, 187, 118, 14, MUTED)
    draw(pdf, "Неделя 37", 713, 187, 129, 14, MUTED)
    draw(pdf, f"В {len(both)} из {len(comparisons)} сравнений глубина снижалась у обоих источников. На 37-й неделе самостоятельные треки слушали глубже.",
         54, 400, size=17, color=MUTED)
    pdf.showPage()


def transitions(pdf, switch, num=5):
    base(pdf, num, "Что включают сразу после смены артиста",
         f"Позднее окно · {number(switch['switches'])} случаев, когда слушатель сам выбрал другого артиста.",
         ("Открыть переходы за 24 часа", BOARD+"#transition"))
    first = switch["first_next"]
    items = []
    for name, key, color in (
        ("Следующий старт из рекомендаций", "recommendation", REC),
        ("Следующий старт самостоятельный", "organic", ORG),
    ):
        totals = first[key]
        share = 100*(totals["same_artist"]+totals["same_track"])/sum(totals.values())
        items.append((name, share, color))
    draw(pdf, "Следующим запустили трек нового артиста, включая повтор, %", 54, 183, size=19, color=REC, bold=True)
    bars(pdf, items, 236, scale=25)
    draw(pdf, "Другой артист всё равно звучал чаще в обоих источниках. Среди самостоятельных стартов было больше продолжений с новым артистом.",
         54, 395, size=18, color=MUTED)
    pdf.showPage()

    base(pdf, num+1, "Самостоятельное продолжение начинается раньше",
         "Доля всех переключений, после которых начался другой трек нового артиста, %.",
         ("Расчёт времени и правила отбора", REPO+"reports/switch-followup.md"))
    result = switch["cumulative_other_track_same_artist"]
    values = lambda key: [100*result[f"{key}_{t}s"]/switch["switches"] for t in (3600, 21600, 86400)]
    legend(pdf, [("Включили сами", ORG), ("Включили из рекомендаций", REC)], 83, 164)
    chart(pdf, ["1 час", "6 часов", "24 часа"], [(values("organic"), ORG, False), (values("rec"), REC, False)],
          [0, 10, 20, 30], x=83, top=201, width=513, height=202, values=True)
    both = switch["both_sources"]
    draw(pdf, percent(100*both["recommendation_later"]/both["n"]), 663, 204, 210, 42, REC, True)
    draw(pdf, f"Рекомендованный старт был позже среди {number(both['n'])} эпизодов, где были оба источника.",
         663, 264, 227, 17)
    seconds = both["median_recommendation_minus_organic_seconds"]
    draw(pdf, f"Медианный разрыв {seconds//3600} ч {round((seconds%3600)/60)} мин.", 663, 387, 227, 16, MUTED)
    pdf.showPage()


def prediction(pdf, model, next_artist, num=7):
    base(pdf, num, "Как предсказываем глубину уже начатого трека",
         "Факт и две модели на одних рекомендованных стартах. По вертикали доля прослушиваний больше половины, %.",
         ("Открыть графики и признаки моделей", BOARD+"#model-details"))
    depth = model["depth"]
    series = [("actual_pct", FACT), ("without_pct", ORG), ("with_pct", REC)]
    legend(pdf, [("Факт", FACT), ("Без времени между стартами", ORG), ("С временем между стартами", REC)], 83, 159)
    chart(pdf, [str(row["week"]) for row in depth["weeks"]],
          [([r[key] for r in depth["weeks"]], color, key=="without_pct") for key, color in series],
          [60, 65, 70, 75, 80], x=83, top=199, width=510, height=181)
    draw(pdf, "Относительная неделя теста", 198, 410, 300, 12, MUTED)
    draw(pdf, "Давность предыдущего старта", 660, 192, 236, 19, REC, True)
    draw(pdf, f"Ошибка CatBoost снизилась с {number(depth['models']['without']['brier'], 5)} до {number(depth['models']['with']['brier'], 5)}.",
         660, 249, 236, 17)
    retention = model["retention"]["models"]
    draw(pdf, f"Для возврата помогла недельная активность. Ошибка {number(retention['without']['brier'], 5)} → {number(retention['with']['brier'], 5)}.",
         660, 347, 235, 16, MUTED)
    pdf.showPage()

    base(pdf, num+1, "Кого слушатель выберет сам следующим",
         f"Назвали трёх артистов заранее. Проверка на {number(next_artist['known_outcomes'])} эпизодах с известным следующим выбором.",
         ("Методика и контрольные агрегаты", REPO+"reports/next-organic-artist.md"))
    hits = next_artist["hits"]
    names = [
        ("Общий топ", "popular", MUTED), ("История слушателя", "history", ORG),
        ("История и текущий артист", "history_and_current_artist", REC),
    ]
    bars(pdf, [(name, 100*hits[key]/next_artist["known_outcomes"], tone) for name, key, tone in names],
         192, scale=20)
    draw(pdf, "Попадание артиста в тройку прогнозов, %", 54, 372, size=18, color=REC, bold=True)
    draw(pdf, "Большую часть выигрыша дала история самостоятельных выборов. Текущий рекомендованный артист добавил 0,69 п. п.",
         54, 420, size=17, color=MUTED)
    pdf.showPage()


def experiment_slide(pdf, slot, num):
    base(pdf, num, "Проверим один ранний слот в A/B-тесте",
         "После самостоятельного выбора артиста поднимаем другой его трек в топ-3, если подходящий вариант доступен.",
         ("План эксперимента и ограничения", BOARD+"#ab"))
    names = [("Обычная выдача", "Текущий порядок рекомендаций."),
             ("Тестовая выдача", "Один другой трек недавно выбранного артиста может занять третье место.")]
    for i, (head, body) in enumerate(names):
        x = 54+i*441
        box(pdf, x, 169, 411, 104)
        draw(pdf, head, x+15, 182, 370, 20, REC, True)
        draw(pdf, body, x+15, 220, 370, 17)
    draw(pdf, "Главная метрика", 54, 307, size=18, color=REC, bold=True)
    draw(pdf, "Доля слушателей, которые за 24 часа прослушали больше половины другого трека этого артиста из рекомендаций.",
         54, 339, size=22, bold=True)
    policies = slot["policies"]
    old, new = [percent(100*policies[k]["days_with_fresh_artist"]/slot["days"], 2) for k in ("length_baseline", "one_slot")]
    draw(pdf, f"В симуляции присутствие свежего артиста выросло с {old} до {new}. Для эффекта глубины нужны реальные показы.",
         54, 429, size=15, color=MUTED)
    pdf.showPage()


def artist_burst(pdf, data, num=9):
    base(pdf, num, "Как долго держится интерес к артисту",
         "Два разных трека артиста включили сами и прослушали больше половины за шесть часов.",
         ("Методика, медианы и недельные возвраты", REPO+"reports/artist-bursts.md"))
    draw(pdf, "Первое окно · до 24 часов", 477, 183, 204, 14, MUTED)
    draw(pdf, "Второе окно · 24–48 часов", 699, 183, 210, 14, MUTED)
    for i, (cohort, source, label, color) in enumerate((
        ("isolated", "organic", "Редкий выбор · включили сами", ORG),
        ("regular", "organic", "Регулярный выбор · включили сами", ORG),
        ("isolated", "recommendation", "Редкий выбор · из рекомендаций", REC),
        ("regular", "recommendation", "Регулярный выбор · из рекомендаций", REC),
    )):
        sample = data["groups"][cohort]
        y = 220+i*38
        draw(pdf, label, 54, y, 390, 16)
        for x, window in ((477, "day1"), (699, "day2")):
            draw(pdf, percent(100*sample[f"{source}_{window}"]/sample["episodes"]), x, y, 180, 18, color, True)
    draw(pdf, "До всплеска у редкой группы не было таких стартов за 30 суток. У регулярной они были в три дня и больше.",
         54, 370, size=14, color=MUTED)
    repeat = [percent(100*data["groups"][cohort]["organic_repeat_days"]/data["groups"][cohort]["episodes"])
              for cohort in ("isolated", "regular")]
    draw(pdf, f"В два или больше дней за неделю сами возвращались в {repeat[0]} эпизодов после редкого выбора и в {repeat[1]} после регулярного.",
         54, 407, size=16, color=REC, bold=True)
    draw(pdf, "В тесте проверим, помогает ли дольше сохранять вес частых возвратов и быстрее снижать вес единичного всплеска.",
         54, 448, size=15, color=MUTED)
    pdf.showPage()


def appendix(pdf, start):
    base(pdf, start, "Какие особенности данных сохранили",
         "Проверки, которые влияют на глубину и порядок прослушиваний.",
         ("Аудит Parquet и статистики очистки", REPO+"reports/dataset-profile.md"), appendix=True)
    rows(pdf, [
        ("Пропуски", "У прослушиваний процент и длина заполнены. У лайков и дизлайков они неприменимы и остаются NULL."),
        ("Края распределения", "7,45% слушали 0%, 53,23% — ровно 100%, 0,47% — выше 100%. Повтор фрагментов может давать значения выше 100%."),
        ("Длина и порядок", "Сохранили необычно короткие и длинные треки. Для сравнения используем пороги 120 и 240 секунд. При нескольких стартах в одном бине порядок неизвестен."),
    ], top=179, space=86, column=226)
    draw(pdf, "Расчёт секунд звучания = длина трека × процент прослушивания / 100.", 54, 448, size=15, color=MUTED)
    pdf.showPage()

    base(pdf, start+1, "Схема PostgreSQL и ключи",
         "Строка источника сохраняется, версия расчёта связывается с партией. Опубликованные агрегаты хранятся отдельно.",
         ("DDL, ER-диаграмма и команды запуска", REPO+"sql/demo/README.md"), appendix=True)
    for x, top, title, body in (
        (54, 168, "core.load_batch", "PK batch_id\nВерсия, SHA-256, правило отбора"),
        (518, 168, "core.event", "PK batch_id + source_row\nFK batch_id, семь полей источника"),
        (54, 294, "analytics.analysis_run", "PK analysis_run_id\nГраницы истории и якорь недели"),
        (518, 294, "analytics.run_batch", "PK analysis_run_id + batch_id\nFK на версию и партию"),
    ):
        box(pdf, x, top, 379, 94)
        draw(pdf, title, x+12, top+11, 350, 18, REC, True)
        draw(pdf, body, x+12, top+40, 347, 15)
    pdf.setStrokeColor(REC)
    pdf.line(433, H-212, 518, H-212)
    pdf.line(433, H-341, 518, H-341)
    pdf.line(410, H-262, 519, H-294)
    draw(pdf, "research_artist связывает события широкой когорты с каталогом по item_id. Витрина допускает однозначного артиста.",
         54, 417, size=16, color=MUTED)
    pdf.showPage()

    base(pdf, start+2, "Какие поля готовим заранее",
         "Производные поля живут в представлениях и витринах. Исходные семь полей остаются доступными для проверки.",
         ("SQL-поля, ключи агрегации и выводы", REPO+"sql/analysis/003_pair_listens_and_depth.sql"), appendix=True)
    rows(pdf, [
        ("Исследование", "source, is_eligible, is_listen_plus. Первый старт ищем по всей истории, затем применяем фильтры."),
        ("Срезы дашборда", "period_key, week_index, length_segment. n_events и n_listen_plus дают долю, n_users — охват. median_seconds показывает время."),
        ("История и качество", "n_listens, n_organic, n_recommendation по паре слушатель–трек. n_unresolved_source и has_undated_listen помечают неоднозначность."),
    ], top=171, space=83, column=211)
    draw(pdf, "Счётчики реакций хранят события лайков, дизлайков и отмен отдельно. Баланс событий отличается от числа активных лайков.",
         54, 431, size=15, color=MUTED)
    pdf.showPage()

    base(pdf, start+3, "Какие запросы читают данные для дашборда",
         "Обычные VIEW содержат логику. Материализованные представления сохраняют результат до следующего REFRESH.",
         ("SQL недельной витрины", REPO+"sql/analysis/005_dashboard_weeks.sql"), appendix=True)
    rows(pdf, [
        ("analytics.first_listen", "Определяет первый старт пары и пригодность. Срезы строятся по периоду, источнику и длине."),
        ("bi.h1_weekly → bi.h1_dashboard_weekly", "Сохраняет числа по неделе и читает только опубликованный analysis_run_id. Экспорт формирует weeks.js."),
        ("bi.h1_kpi → bi.h1_dashboard", "Сохраняет числители, охват и медианы. Страница получает data.js. Каталог и переходы поступают из закреплённых исследовательских агрегатов."),
    ], top=170, space=87, column=282)
    draw(pdf, "Запрос недельного среза связывает analysis_run_id, period_key и length_segment параметрами.", 54, 443, size=16, color=MUTED)
    pdf.showPage()

    base(pdf, start+4, "Обновление, триггер и оптимизация",
         "Материализованные представления пересчитываем пакетом при выпуске версии.",
         ("Реализация витрины, индекса и защитного триггера", REPO+"sql/analysis/004_dashboard_ml.sql"), appendix=True)
    rows(pdf, [
        ("Загрузка", "COPY FROM STDIN в PostgreSQL. Проверяем ревизию, хеш и число строк. По окончании импорта обновляем агрегаты."),
        ("Проверка релиза", "guard_h1_release перед INSERT/UPDATE в bi.h1_release проверяет оба источника в раннем и позднем окнах и допустимые числители."),
        ("Чтение", "Уникальные индексы по версии, периоду, длине и источнику. Для недель в ключ добавлен week_index. Дашборду и ML выделены роли чтения."),
    ], top=168, space=82, column=218)
    draw(pdf, "Для 24 строк демонстрационной витрины единичный EXPLAIN ANALYZE показал 0,223 мс. Полный пересчёт измеряется отдельно.",
         54, 420, size=16, color=MUTED)
    pdf.showPage()

    base(pdf, start+5, "Архитектура моделей и диагностика признаков",
         "Вход формируем из истории до момента прогноза. Учимся на ранних событиях и проверяем на поздних.",
         ("Описание признаков, временной сплит и метрики", REPO+"docs/ml.md"), appendix=True)
    rows(pdf, [
        ("Глубина трека", "ml.h1_training → Parquet → прогноз «больше половины». CatBoost моделирует пороги и сочетания признаков. Логрег даёт линейное сравнение."),
        ("Возврат к музыке", "Логрег по активности и давности. Недельная история полезна. Цель — любой старт на следующие сутки."),
        ("Корреляция и ошибка", "Матрица Спирмена показывает, какие признаки меняются вместе. Удаление признаков и повторное обучение проверяют их вклад. Ошибка = среднее (вероятность − факт)²."),
    ], top=167, space=88, column=219)
    draw(pdf, "Знание истории артиста снизило ошибку отдельного CatBoost на 0,13%. Для эффекта новой выдачи нужен A/B.",
         54, 446, size=15, color=MUTED)
    pdf.showPage()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"presentation/yambda-dashboard-defense.pdf")
    args = parser.parse_args()
    setup_fonts()
    pdf = canvas.Canvas(str(args.output), pagesize=(W, H), pageCompression=1)
    pdf.setTitle("Yambda · Когда рекомендовать другой трек выбранного артиста")
    database_audit = ROOT/"reports/experiments/postgres-artist-research.json"
    burst_audit = ROOT/"reports/experiments/artist-bursts.json"
    cover(pdf)
    data_and_method(pdf, experiment("cleaning-audit"), experiment("postgres-artist-research") if database_audit.exists() else None)
    weekly(pdf, read("dashboard/weeks.js"))
    transitions(pdf, experiment("switch-followup"))
    prediction(pdf, read("dashboard/model-data.js"), experiment("next-organic-artist"))
    if burst_audit.exists():
        artist_burst(pdf, experiment("artist-bursts"))
        experiment_slide(pdf, experiment("artist-slot"), 10)
        appendix(pdf, 11)
    else:
        experiment_slide(pdf, experiment("artist-slot"), 9)
        appendix(pdf, 10)
    pdf.save()
    print(args.output)


if __name__ == "__main__":
    main()
