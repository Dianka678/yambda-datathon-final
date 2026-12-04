"""Build a review deck for the adaptive recommendation hypothesis."""

from pathlib import Path
import json

from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas

from build_pdf import ROOT, W, H, GREEN, MUTED, INK, cover, figure, page, setup_fonts, text


def number(value, digits=2):
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def bars(pdf, rows, top, max_value=100):
    for index, (label, value, formatted, color) in enumerate(rows):
        y = top + 48 * index
        text(pdf, label, 55, y, 330, 17)
        pdf.setFillColor(HexColor("#e3d9cb"))
        pdf.roundRect(395, H - y - 18, 380, 15, 5, fill=1, stroke=0)
        pdf.setFillColor(HexColor(color))
        pdf.roundRect(395, H - y - 18, 380 * value / max_value, 15, 5, fill=1, stroke=0)
        text(pdf, formatted, 790, y - 2, 112, 19, INK, True)


def slide_model(pdf, depth, retention):
    page(pdf, 7, "Что предсказывают две модели",
         "Проверяем на более поздних данных. Чем меньше Brier, тем меньше ошибка прогнозируемой вероятности.")
    n = number(depth["n_test"], 0)
    text(pdf, f"Глубина · {n} уже начатых рекомендаций", 54, 197, 810, 22, GREEN, True)
    for index, (key, label) in enumerate((
        ("activity", "История активности"), ("organic", "Добавили свежий самостоятельный выбор"),
        ("organic_shift", "Добавили изменение источника стартов"),
    )):
        value = depth["test_metrics"][key]["brier"]
        text(pdf, label, 60, 241 + index * 31, 590, 18)
        text(pdf, number(value, 5), 718, 241 + index * 31, 163, 18, INK, True)
    actual = number(retention["actual_pct"])
    forecast = number(retention["models"]["fresh"]["predicted_pct"])
    text(pdf, "Свежий выбор и сдвиг не улучшили прогноз глубины.", 54, 341, 840, 16, MUTED)
    text(pdf, "Удержание · включили музыку в следующие сутки", 54, 388, 840, 21, GREEN, True)
    text(pdf, f"Факт {actual}% · прогноз со свежим выбором {forecast}%. "
              "Убедительного улучшения прогноза удержания не установили.",
         55, 426, 835, 18)
    pdf.showPage()


def week_slide(pdf, signal):
    page(pdf, 3, "На 37-й неделе слушатели чаще выбирали сами",
         "В недельном графике эта точка выделена жёлтым. Нажимаем на неё и проверяем, что люди слушали дальше.")
    text(pdf, "Что изменилось", 54, 197, 415, 16, MUTED)
    text(pdf, "Неделя 36", 570, 197, 140, 16, MUTED)
    text(pdf, "Неделя 37", 732, 197, 140, 16, MUTED)
    for i, (label, before, after) in enumerate((
        ("Доля самостоятельных первых стартов", "32,2%", "35,1%"),
        ("Из рекомендаций прослушали больше половины", "74,6%", "71,1%"),
        ("Продолжили с тем же артистом из рекомендаций", "4,9%", "4,5%"),
    )):
        y = 233 + i * 44
        text(pdf, label, 54, y, 485, 17)
        text(pdf, before, 570, y, 130, 21, bold=True)
        text(pdf, after, 732, y, 130, 21, GREEN, True)
    r = number(signal["weekly"]["pearson_r"])
    n = signal["weekly"]["comparisons"]
    text(pdf, f"По {n} парам соседних недель r = {r}. Линейная связь почти нулевая.",
         54, 378, 840, 17, MUTED)
    text(pdf, "Открыть 37-ю неделю в дашборде", 54, 453, 520, 19, GREEN, True)
    pdf.linkURL("https://dianka678.github.io/yambda-datathon-final/?week=37#weekly", (54, 59, 420, 92))
    pdf.showPage()


def next_source_slide(pdf, signal):
    page(pdf, 4, "После какого старта чаще выбирали музыку сами?",
         "37-я неделя. Берём первый рекомендованный старт трека и смотрим источник следующего старта в течение суток.")
    cases = signal["week_37_next_after_recommendation"]
    records = []
    for key, label, color in (("short", "Прослушали до половины включительно", "#a36b4f"),
                              ("deep", "Прослушали больше половины", "#56786d")):
        current = cases[key]
        value = 100 * current["organic"] / sum(current.values())
        records.append((label, value, number(value) + "%", color))
    bars(pdf, records, 230, max_value=max(10, *(value for _, value, _, _ in records)))
    text(pdf, "Доля эпизодов, в которых следующим был самостоятельный старт, %", 54, 341, 848, 18, GREEN, True)
    delta = number(signal["paired_organic_short_minus_deep_pp"])
    low, high = (number(value) for value in signal["paired_organic_ci95"])
    text(pdf, f"У {number(signal['paired_users'], 0)} слушателей с обеими группами разница составила {delta} п. п. "
              f"95% интервал от {low} до {high} п. п.", 54, 397, 845, 18)
    pdf.showPage()


def feature_slide(pdf, retention_features):
    page(pdf, 10, "Какие признаки помогли прогнозу",
         "Убирали признаки и заново обучали модель. Рост ошибки на поздних данных показывает, что полезная информация потерялась.")
    text(pdf, "Глубина · давность последнего старта", 54, 205, 840, 21, GREEN, True)
    text(pdf, "В диагностике CatBoost без этого признака ошибка Brier выросла с 0,06260 до 0,19926. "
              "Перед применением нужно подтвердить доступность времени старта в плеере.", 54, 241, 837, 17)
    text(pdf, "Возврат к музыке · история активности", 54, 313, 840, 21, GREEN, True)
    names = {
        "recency": "давность последнего старта", "short_activity": "активность за 1 и 6 часов",
        "day_activity": "активность за сутки", "week_activity": "активность и число активных дней за неделю",
    }
    ablations = retention_features["brier_without_minus_full"]
    supported = [(key, row) for key, row in ablations.items() if row["ci95"][0] > 0]
    supported.sort(key=lambda item: item[1]["estimate"], reverse=True)
    helpful = ", ".join(names[key] for key, _ in supported)
    text(pdf, f"При удалении этих групп ошибка росла устойчиво: {helpful}." if helpful else
         "Набор активности в целом улучшил прогноз. Отдельный вклад групп не установлен.",
         54, 353, 837, 17)
    text(pdf, "Свежий самостоятельный выбор сам по себе не улучшил прогноз глубины или возврата.", 54, 437, 840, 17, MUTED)
    pdf.showPage()


def main():
    setup_fonts()
    output = ROOT / "presentation/yambda-adaptive-draft.pdf"
    pdf = canvas.Canvas(str(output), pagesize=(W, H), pageCompression=1)
    pdf.setTitle("Yambda | Когда рекомендациям стоит подхватить выбор слушателя")
    experiments = ROOT / "reports/experiments"
    signal = json.loads((experiments / "week-signal.json").read_text(encoding="utf-8"))
    cover(pdf)
    figure(pdf, 2, "02-h1.png")
    week_slide(pdf, signal)
    next_source_slide(pdf, signal)
    page(pdf, 5, "Другой трек знакомого артиста включали чаще",
         "После глубокого самостоятельного старта. Доля эпизодов, где за 24 часа начался другой рекомендованный трек этого артиста.")
    bars(pdf, [
        ("Без недавних глубоких выборов", 3.30, "3,30%", "#667c8e"),
        ("Выбирали в 1–2 разных дня", 4.25, "4,25%", "#a36b4f"),
        ("Выбирали в 3 и более дней", 6.94, "6,94%", "#56786d"),
    ], 236, max_value=8)
    text(pdf, "История за 30 суток. При сравнении внутри слушателей и групп длины знакомые артисты связаны с +2,30 п. п. Listen+.",
         54, 426, 830, 17, MUTED)
    pdf.showPage()
    page(pdf, 6, "Один слот изменил состав списков",
         "В симуляции поднимали другой трек недавно выбранного артиста на третье место, если подходящий трек был среди кандидатов.")
    bars(pdf, [
        ("Обычное правило по длине", 8.47, "8,47%", "#667c8e"),
        ("С одним слотом для артиста", 22.71, "22,71%", "#56786d"),
    ], 235, max_value=25)
    text(pdf, "Доля списков с недавно выбранным артистом, %", 54, 343, 830, 18, GREEN, True)
    text(pdf, "У одного слота изменение глубины +0,008 п. п. Интервал от −0,092 до +0,107 п. п. включает ноль.",
         54, 390, 843, 17)
    text(pdf, "В другой офлайн-проверке учёт давности выбора дал +0,23 п. п. Listen+ к правилу всей истории артиста.",
         54, 454, 843, 16, MUTED)
    pdf.showPage()
    depth = json.loads((experiments / "depth-signals.json").read_text(encoding="utf-8"))
    retention = json.loads((experiments / "retention.json").read_text(encoding="utf-8"))["test"]
    retention_features = json.loads((experiments / "retention-features.json").read_text(encoding="utf-8"))
    slide_model(pdf, depth, retention)
    page(pdf, 8, "Что проверит A/B-тест",
         "Когда человек чаще выбирает музыку сам и реже начинает рекомендации, тестируем более раннее продолжение по недавно выбранному артисту.")
    for x, title, body in (
        (54, "Обычная выдача", "Сохраняем текущий порядок. Распределяем слушателей по группам случайно."),
        (504, "Один ранний слот", "При подходящем кандидате поднимаем другой трек артиста в топ-3. Записываем показ и старт."),
    ):
        text(pdf, title, x, 218, 380, 22, GREEN, True)
        text(pdf, body, x, 259, 380, 19)
    text(pdf, "Главная метрика", 54, 357, 380, 20, GREEN, True)
    text(pdf, "Доля участников, которые за 24 часа прослушали больше половины другого трека этого артиста из рекомендаций.",
         54, 394, 830, 24, bold=True)
    pdf.showPage()
    page(pdf, 9, "Как воспроизвести результаты",
         "В PostgreSQL хранится версия аналитического расчёта. Дополнительные разборы и модели читают закреплённый Parquet.")
    for top, label, body in (
        (207, "PostgreSQL", "Версия связывается с партиями. Витрина хранит готовые числа для дашборда. Триггер проверяет полноту публикации."),
        (295, "Дашборд", "В недельном графике нажимаем на точку спада и смотрим следующий старт за 24 часа."),
        (383, "Приложение к защите", "EDA, проверка длительностей, дополнительные гипотезы, ограничения аудиоэмбеддингов и метрики ML."),
    ):
        text(pdf, label, 54, top, 255, 19, GREEN, True)
        text(pdf, body, 326, top, 568, 18)
    pdf.showPage()
    feature_slide(pdf, retention_features)
    pdf.save()
    print(output)


if __name__ == "__main__":
    main()
