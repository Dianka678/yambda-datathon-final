"""Render five 16:9 presentation figures from verified research aggregates."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
EXPERIMENTS = ROOT / "reports/experiments"
BLUE, ORANGE = "#4C5954", "#9B573A"
DARK, MUTED, GRID, BG = "#27211D", "#5E5148", "#D8CFC0", "#F3EEE4"
SOURCES = ("recommendation", "organic")
SOURCE_LABELS = ("Рекомендации", "Самостоятельный выбор")
COLORS = (BLUE, ORANGE)


def data(name):
    return json.loads((EXPERIMENTS / f"{name}.json").read_text(encoding="utf-8"))


def number(value, digits=1):
    return f"{value:.{digits}f}".replace(".", ",")


def figure(title, subtitle, footer, *, two=False):
    fig, axs = plt.subplots(1, 2 if two else 1, figsize=(12.8, 7.2), facecolor=BG)
    fig.subplots_adjust(left=.12 if two else .105, right=.94, top=.75, bottom=.23, wspace=.52)
    fig.text(.065, .91, title, color=DARK, fontsize=23, weight="bold")
    fig.text(.065, .848, subtitle, color=MUTED, fontsize=13)
    fig.text(.065, .065, footer, color=MUTED, fontsize=10, linespacing=1.45)
    for ax in np.atleast_1d(axs):
        ax.set_facecolor(BG)
        ax.set_axisbelow(True)
        ax.tick_params(axis="both", length=0, labelcolor=MUTED, labelsize=11, pad=8)
        for spine in ax.spines.values():
            spine.set_visible(False)
    return fig, axs


def grouped(fig, ax, labels, series, cap, unit, *, legend=True, digits=1):
    x = np.arange(len(labels))
    for i, (values, color, label) in enumerate(zip(series, COLORS, SOURCE_LABELS, strict=True)):
        bars = ax.bar(x + (i - .5) * .31, values, width=.29, color=color, label=label)
        ax.bar_label(bars, [f"{number(v, digits)}{unit}" for v in values], padding=4,
                     fontsize=10, color=DARK)
    ax.set_xticks(x, labels)
    ax.set_ylim(0, cap)
    ax.grid(axis="y", color=GRID)
    if legend:
        fig.legend(*ax.get_legend_handles_labels(), loc="lower left", bbox_to_anchor=(.061, .125),
                   ncol=2, frameon=False, fontsize=11, labelcolor=DARK)


def interval(ax, y, value, bounds, color=BLUE):
    lo, hi = bounds
    ax.plot([lo, hi], [y, y], color=color, linewidth=3, solid_capstyle="round")
    ax.scatter([value], [y], color=color, s=72, zorder=3)


def eda():
    profile = data("full-profile")
    audit = data("cleaning-audit")
    series = []
    for source in SOURCES:
        group = profile["sources"][source]
        n = group["playback"]["n"]
        counts = [group["pct_eq_0"], group["pct_le_5"] - group["pct_eq_0"],
                  n - group["pct_le_5"] - group["pct_eq_100"] - group["pct_gt_100"],
                  group["pct_eq_100"], group["pct_gt_100"]]
        series.append([100 * count / n for count in counts])
    duplicates = f"{audit['exact_duplicate_extra_rows']:,}".replace(",", " ")
    fig, ax = figure("Половина прослушиваний приходится на 100% трека",
                     "Распределение глубины по источнику · все 46,47 млн исходных прослушиваний Yambda 50M",
                     f"Оригинал содержит {duplicates} дополнительных точных копий во всех типах событий. При очистке их свернули.\n"
                     "Значения выше 100% сохранили: возможен повтор фрагмента. Источник: full-profile.json и cleaning-audit.json.")
    grouped(fig, ax, ["0%", "1–5%", "6–99%", "100%", ">100%"], series, 67, "%")
    return fig


def h1():
    late = data("late")["late"]
    fig, ax = figure("Как часто слушали больше половины трека?",
                     "Первые прослушивания, которые мы видим в данных · позднее окно",
                     "На графике доля прослушиваний. Один человек может включить несколько разных треков.\n"
                     "При равном весе слушателей разница составляет +14,96 п. п. Источник: срез H1 в PostgreSQL.")
    vals = [late["groups"][s] for s in SOURCES]
    source_bars(ax, [(row["l"], row["n"]) for row in vals])
    return fig


def source_bars(ax, totals):
    for y, (success, total), label, color in zip([1, 0], totals, SOURCE_LABELS, COLORS, strict=True):
        value = 100 * success / total
        counts = f"{success:,} из {total:,}".replace(",", " ")
        ax.barh(y, 100, color="#e6ddce", height=.35)
        ax.barh(y, value, color=color, height=.35)
        ax.text(0, y + .23, label, va="bottom", fontsize=15, color=DARK, weight="bold")
        interior = value > 86
        ax.text(value - 2 if interior else value + 2, y, f"{number(value, 2)}%",
                va="center", ha="right" if interior else "left", fontsize=19,
                color="white" if interior else DARK, weight="bold")
        ax.text(0, y - .235, counts, va="top", fontsize=13, color=MUTED)
    ax.set(xlim=(0, 105), ylim=(-.47, 1.53), xticks=[], yticks=[])


def user_reach():
    sample = data("h1-user-reach")["sources"]
    fig, ax = figure("Сколько людей слушали больше половины трека?",
                     "Считаем человека, если хотя бы один его первый старт прошёл половину трека · позднее окно",
                     "Каждого слушателя считаем один раз внутри источника. У слушателей было разное число первых стартов.\n"
                     "Это доля людей с хотя бы одним таким случаем. На следующем слайде — основной результат H1 по событиям.")
    source_bars(ax, [(sample[source]["n_users_with_listen_plus"], sample[source]["n_users"]) for source in SOURCES])
    return fig


def h4():
    depth = data("postgres-demo-h1")["depth"]
    segments = ("lt120", "120_to_lt240", "ge240")
    groups = {(r["length_segment"], r["source"]): r for r in depth if r["period_key"] == "late"}
    matrix = [[groups[segment, source] for segment in segments] for source in SOURCES]
    labels = ["<120 с", "120–239 с", "≥240 с"]
    fig, (left, right) = figure("Длинные треки слушают больше секунд",
                               "H4 · доля Listen+ и медиана секунд на одних и тех же первых прослушиваниях",
                               "Медиана делит прослушивания пополам: половина длилась не дольше указанного времени.\n"
                               "Срезы описательные. Источник: PostgreSQL, analytics.first_listen_depth_by_length, позднее окно.", two=True)
    grouped(fig, left, labels, [[100 * r["n_listen_plus"] / r["n_events"] for r in s] for s in matrix], 92, "%")
    grouped(fig, right, labels, [[r["median_played_seconds_est"] for r in s] for s in matrix], 295, " с", legend=False)
    left.set_title("Слушали больше половины, %", loc="left", color=DARK, weight="bold", pad=14)
    right.set_title("Сколько секунд обычно слушали?", loc="left", color=DARK, weight="bold", pad=14)
    return fig


def h16():
    result = data("weekly-adaptation")["quality_by_artist_history"]
    estimate = result["paired_familiar_minus_other_pp"]
    lo, hi = result["ci95_pp"]
    fig, ax = figure("Ранее выбранных артистов слушали глубже",
                     "H16 · начатые рекомендации внутри одного слушателя и группы длины",
                     "Сравнение по всем событиям без сопоставления показывает обратный знак.\n"
                     "Здесь каждому слушателю дан равный вес. Источник: weekly-adaptation.json.")
    interval(ax, 0, estimate, [lo, hi])
    ax.text(estimate, .24, f"+{number(estimate, 2)} п. п.", ha="center", fontsize=28, weight="bold", color=BLUE)
    ax.text(estimate, -.27, f"95% интервал   +{number(lo, 2)} … +{number(hi, 2)} п. п.",
            ha="center", fontsize=13, color=MUTED)
    ax.axvline(0, color=MUTED, linestyle="--", linewidth=1)
    ax.set(xlim=(-.45, 4), ylim=(-.60, .65), yticks=[], xlabel="Разница Listen+, п. п.")
    ax.grid(axis="x", color=GRID)
    return fig


def h19():
    result = data("artist-slot")
    vals = [100 * result["policies"][key]["days_with_fresh_artist"] / result["days"]
            for key in ("length_baseline", "one_slot")]
    fig, (left, right) = figure("Один слот чаще включает недавно выбранного артиста",
                               "H19 · офлайн-пересборка топ-3 из записанных стартов · 21 400 пользовательских дней",
                               "На A/B измеряем старт другого трека этого артиста за 24 часа после самостоятельного выбора.\n"
                               "Офлайн-список не показывает реакцию на реальную выдачу. Источник: artist-slot.json.", two=True)
    bars = left.bar([0, 1], vals, width=.53, color=[MUTED, BLUE])
    left.bar_label(bars, [f"{number(v, 2)}%" for v in vals], padding=5, color=DARK, fontsize=14, weight="bold")
    left.set_xticks([0, 1], ["Базовый список", "Один слот"])
    left.set_ylim(0, 27)
    left.set_title("Дни со свежим артистом в топ-3", loc="left", color=DARK, weight="bold", pad=14)
    left.grid(axis="y", color=GRID)
    estimate, bounds = result["equal_user_delta_pp"], result["ci95_pp"]
    interval(right, 0, estimate, bounds)
    right.axvline(0, color=MUTED, linestyle="--", linewidth=1)
    right.text(estimate, .26, f"+{number(estimate, 3)} п. п.", ha="center", fontsize=16, color=BLUE, weight="bold")
    right.set(xlim=(-.15, .15), ylim=(-.72, .65), yticks=[], xlabel="Разница, п. п.")
    right.set_title("Изменение Listen+ · 95% интервал", loc="left", color=DARK, weight="bold", pad=14)
    right.grid(axis="x", color=GRID)
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for name, make_figure in (("01-eda", eda), ("02-h1", h1), ("03-h4", h4), ("04-h16", h16),
                              ("05-h19", h19), ("07-h1-people", user_reach)):
        chart = make_figure()
        chart.savefig(args.output / f"{name}.png", dpi=150, facecolor=BG)
        plt.close(chart)


if __name__ == "__main__":
    main()
