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
    page(pdf, 6, "Что предсказывают две модели",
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


def main():
    setup_fonts()
    output = ROOT / "presentation/yambda-adaptive-draft.pdf"
    pdf = canvas.Canvas(str(output), pagesize=(W, H), pageCompression=1)
    pdf.setTitle("Yambda | Когда рекомендациям стоит подхватить выбор слушателя")
    cover(pdf)
    figure(pdf, 2, "02-h1.png")
    page(pdf, 3, "Другой трек знакомого артиста включали чаще",
         "После глубокого самостоятельного старта. Доля эпизодов, где за 24 часа начался другой рекомендованный трек этого артиста.")
    bars(pdf, [
        ("Без недавних глубоких выборов", 3.30, "3,30%", "#667c8e"),
        ("Выбирали в 1–2 разных дня", 4.25, "4,25%", "#a36b4f"),
        ("Выбирали в 3 и более дней", 6.94, "6,94%", "#56786d"),
    ], 236, max_value=8)
    text(pdf, "История за 30 суток. При сравнении внутри слушателей и групп длины знакомые артисты связаны с +2,30 п. п. Listen+.",
         54, 426, 830, 17, MUTED)
    pdf.showPage()
    page(pdf, 4, "Что изменилось на 37-й неделе",
         "К 36-й неделе доля самостоятельных стартов выросла на 2,9 п. п., а доля глубоких рекомендованных стартов снизилась на 3,5 п. п.")
    text(pdf, "Доля эпизодов с другим треком того же артиста за 24 часа", 54, 209, 835, 20, GREEN, True)
    data = [
        ("Включили сами", "16,2%", "16,8%"),
        ("Включили из рекомендаций", "4,9%", "4,5%"),
        ("Продолжили любым способом", "19,6%", "20,0%"),
    ]
    text(pdf, "Неделя 36", 585, 258, 125, 16, MUTED)
    text(pdf, "Неделя 37", 735, 258, 125, 16, MUTED)
    for index, (label, before, after) in enumerate(data):
        y = 298 + index * 40
        text(pdf, label, 54, y, 470, 18)
        text(pdf, before, 585, y, 135, 20, bold=True)
        text(pdf, after, 735, y, 135, 20, bold=True)
    text(pdf, "Недельный спад даёт точку для разбора. График показывает наблюдаемые старты слушателей.", 54, 445, 840, 17, MUTED)
    pdf.showPage()
    page(pdf, 5, "Один слот изменил состав списков",
         "В симуляции поднимали другой трек недавно выбранного артиста на третье место, если подходящий трек был среди кандидатов.")
    bars(pdf, [
        ("Обычное правило по длине", 8.47, "8,47%", "#667c8e"),
        ("С одним слотом для артиста", 22.71, "22,71%", "#56786d"),
    ], 235, max_value=25)
    text(pdf, "Доля списков с недавно выбранным артистом, %", 54, 343, 830, 18, GREEN, True)
    text(pdf, "Изменение глубины +0,008 п. п. Интервал от −0,092 до +0,107 п. п. включает ноль. Эффект на реальных слушателях проверит A/B.",
         54, 399, 843, 18)
    pdf.showPage()
    experiments = ROOT / "reports/experiments"
    depth = json.loads((experiments / "depth-signals.json").read_text(encoding="utf-8"))
    retention = json.loads((experiments / "retention.json").read_text(encoding="utf-8"))["test"]
    slide_model(pdf, depth, retention)
    page(pdf, 7, "Что проверит A/B-тест",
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
    page(pdf, 8, "Как воспроизвести результаты",
         "В PostgreSQL хранится версия аналитического расчёта. Дополнительные разборы и модели читают закреплённый Parquet.")
    for top, label, body in (
        (207, "PostgreSQL", "Версия связывается с партиями. Витрина хранит готовые числа для дашборда. Триггер проверяет полноту публикации."),
        (295, "Дашборд", "В недельном графике нажимаем на точку спада и смотрим следующий старт за 24 часа."),
        (383, "Приложение к защите", "EDA, проверка длительностей, дополнительные гипотезы, ограничения аудиоэмбеддингов и метрики ML."),
    ):
        text(pdf, label, 54, top, 255, 19, GREEN, True)
        text(pdf, body, 326, top, 568, 18)
    pdf.showPage()
    pdf.save()
    print(output)


if __name__ == "__main__":
    main()
