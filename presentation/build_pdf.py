"""Build the slide-sized PDF from the checked aggregate figures and experiment results."""

import argparse
from html import escape
import json
import os
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph


ROOT = Path(__file__).resolve().parents[1]
W, H = 960, 540
INK, MUTED, GREEN, PAPER = (HexColor(x) for x in ("#28221e", "#64564d", "#784d38", "#f3eee4"))


def setup_fonts():
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    family = [(windows / "segoeui.ttf", windows / "segoeuib.ttf"),
              (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
               Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))]
    regular, bold = next((r, b) for r, b in family if r.is_file() and b.is_file())
    pdfmetrics.registerFont(TTFont("Body", str(regular)))
    pdfmetrics.registerFont(TTFont("Strong", str(bold)))


def text(pdf, value, x, top, width, size=20, color=INK, bold=False):
    style = ParagraphStyle("p", fontName="Strong" if bold else "Body", fontSize=size,
                           leading=size * 1.29, textColor=color, spaceAfter=0)
    paragraph = Paragraph(escape(value).replace("\n", "<br/>"), style)
    _, height = paragraph.wrap(width, H)
    if top + height > H - 28:
        raise ValueError(f"Slide copy overflows: {value[:60]}")
    paragraph.drawOn(pdf, x, H - top - height)
    return height


def page(pdf, number, title, caption=None):
    pdf.linearGradient(0, 0, W, H, [HexColor("#e7dfd1"), PAPER, HexColor("#faf6ee")])
    pdf.setFillColor(GREEN)
    pdf.rect(52, H - 51, 54, 5, fill=1, stroke=0)
    text(pdf, title, 52, 62, 856, 34, bold=True)
    if caption:
        text(pdf, caption, 54, 140, 840, 17, MUTED)
    text(pdf, str(number), 900, 495, 33, 11, MUTED)


def figure(pdf, number, file):
    pdf.drawImage(str(ROOT / "presentation/figures" / file), 0, 0, width=W, height=H)
    text(pdf, str(number), 900, 495, 33, 11, MUTED)
    pdf.showPage()


def cover(pdf):
    pdf.linearGradient(0, 0, W, H, [HexColor("#201b17"), HexColor("#332c26"), HexColor("#534d48")])
    motif = ROOT / "presentation/assets/opening-motif.png"
    if motif.is_file():
        pdf.drawImage(str(motif), 502, -22, width=500, height=500, mask="auto")
    accent = HexColor("#e9dbcb")
    text(pdf, "YAMBDA / ДАТАТОН", 58, 56, 450, 15, accent, True)
    text(pdf, "Как слушают\nтрек впервые?", 55, 162, 500, 53, HexColor("#ffffff"), True)
    text(pdf, "Сравнение рекомендаций и самостоятельного выбора", 58, 315, 440, 22, accent)
    text(pdf, "Исследование на Yambda 50M", 58, 451, 490, 15, accent)
    pdf.showPage()


def database(pdf):
    page(pdf, 5, "Как из события получается цифра на дашборде",
         "590 351 событие когорты H1 в PostgreSQL 16.2. Полный файл Yambda использован для EDA.")
    columns = [
        ("Партия и события", "core.load_batch хранит ревизию и SHA. Ключ события — batch_id + source_row."),
        ("Правило первого старта", "analytics.first_listen ищет первую запись пары и проверяет неоднозначность бина."),
        ("Публикация", "bi.h1_kpi хранит готовые срезы. Триггер требует четыре базовые строки перед публикацией."),
        ("Дашборд и ML", "BI читает агрегаты. Отдельная витрина ML выгружает историю до момента прогноза."),
    ]
    for index, (title, body) in enumerate(columns):
        x = 54 + index * 217
        pdf.setFillColor(HexColor("#e6d9c8"))
        pdf.roundRect(x, 179, 196, 157, 8, fill=1, stroke=0)
        text(pdf, title, x + 12, 219, 172, 16, GREEN, True)
        text(pdf, body, x + 12, 255, 172, 14)
        if index != 3:
            pdf.setStrokeColor(GREEN)
            pdf.line(x + 198, 254, x + 214, 254)
            pdf.line(x + 214, 254, x + 209, 258)
            pdf.line(x + 214, 254, x + 209, 250)
    text(pdf, "Проверка базы на показе", 54, 397, 840, 18, GREEN, True)
    text(pdf, "Открываем поздний срез SQL и тот же срез дашборда. В обоих 14 976 из 20 160 и 4 845 из 9 581.",
         54, 427, 840, 17)
    pdf.showPage()


def ml_design(pdf):
    page(pdf, 8, "Что можно предсказать по истории старта",
         "Цель — вероятность того, что уже начатый рекомендованный трек прослушают больше половины.")
    for x, title, body in (
        (54, "Что знает модель", "Прежние старты слушателя и трека, давность прошлого старта и доля недавней активности. Текущий процент нужен только как метка."),
        (352, "Зачем две модели", "Логистическая регрессия показывает пользу простого линейного правила. CatBoost проверяет, дают ли выигрыш пороги и сочетания признаков."),
        (648, "Как проверяли", "Ранние события — обучение. Следующее окно — выбор варианта. Поздние события — тест с теми же метриками для всех моделей."),
    ):
        text(pdf, title, x, 214, 258, 21, GREEN, True)
        text(pdf, body, x, 255, 258, 17)
    text(pdf, "Главная метрика — Brier. Она проверяет, насколько точны сами вероятности, и сильнее штрафует уверенные ошибки.",
         54, 401, 846, 18, INK, True)
    pdf.showPage()


def ml_results(pdf, results):
    n = f"{results['split']['test']['n']:,}".replace(",", " ")
    page(pdf, 9, "Как модели прошли поздний тест", f"{n} рекомендованных первых стартов. Ниже Brier означает точнее прогноз вероятности.")
    names = {"baseline": "Константа по обучению", "logistic_base": "Логрег · базовые признаки", "logistic_history": "Логрег · окна истории",
             "catboost_base": "CatBoost · базовые признаки", "catboost_history": "CatBoost · окна истории"}
    keys = [key for key in names if key in results["test"]]
    fields = (("brier", "Brier ↓"), ("average_precision", "AP ↑"), ("roc_auc", "ROC-AUC ↑"))
    for idx, (_, label) in enumerate(fields):
        text(pdf, label, 520 + 120 * idx, 191, 96, 14, GREEN, True)
    for idx, key in enumerate(keys):
        top = 225 + idx * 32
        is_selected = key == results["choice_before_test"]
        if is_selected:
            pdf.setFillColor(HexColor("#eadcc9"))
            pdf.roundRect(49, H - top - 23, 823, 27, 4, fill=1, stroke=0)
        text(pdf, names[key], 56, top, 450, 15, bold=is_selected)
        for field_index, (metric, _) in enumerate(fields):
            value = f"{results['test'][key][metric]:.4f}".replace(".", ",")
            text(pdf, value, 520 + 120 * field_index, top, 100, 15, bold=is_selected)
    selected = results["choice_before_test"]
    gain = results["test"]["baseline"]["brier"] - results["test"][selected]["brier"]
    delta = f"{abs(gain):.4f}".replace(".", ",")
    explanation = f"Выбранный на валидации вариант {'снизил' if gain >= 0 else 'увеличил'} Brier на тесте на {delta} относительно константы."
    text(pdf, explanation, 54, 416, 842, 15, MUTED)
    diagnostic = results["test"].get("catboost_no_gap_sensitivity")
    if diagnostic:
        score = f"{diagnostic['brier']:.4f}".replace(".", ",")
        text(pdf, f"Без давности последнего старта Brier {score}. Для применения проверяем доступность времени старта.",
             54, 447, 842, 15, MUTED)
    pdf.showPage()


def test_plan(pdf):
    page(pdf, 11, "Следующий тест проверит раннее продолжение",
         "После самостоятельного выбора артиста поднимаем другой его трек в топ-3 рекомендаций.")
    text(pdf, "Главный результат эксперимента", 54, 215, 830, 20, GREEN, True)
    text(pdf, "Доля самостоятельных выборов, после которых за 24 часа начался другой трек этого артиста из рекомендаций.",
         54, 253, 800, 24, bold=True)
    text(pdf, "Распределяем пользователей случайно, фиксируем кандидат, показ и старт. Сравниваем глубину и секунды по длине, дизлайки и разнообразие артистов.",
         54, 363, 815, 19)
    pdf.showPage()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--preview", action="store_true", help="Build the first four slides before ML is complete")
    args = parser.parse_args()
    setup_fonts()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(args.output), pagesize=(W, H), pageCompression=1)
    pdf.setTitle("Yambda | Первое прослушивание и продолжение по артисту")
    cover(pdf)
    for number, file in enumerate(("01-eda.png", "02-h1.png", "03-h4.png"), start=2):
        figure(pdf, number, file)
    if not args.preview:
        database(pdf)
        figure(pdf, 6, "04-h16.png")
        figure(pdf, 7, "05-h19.png")
        ml_design(pdf)
        ml_results(pdf, json.loads((ROOT / "reports/experiments/ml-h1.json").read_text(encoding="utf-8")))
        figure(pdf, 10, "06-ml-calibration.png")
        test_plan(pdf)
    pdf.save()


if __name__ == "__main__":
    main()
