"""Render the main offline one-slot result from the published aggregate."""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


ROOT = Path(__file__).resolve().parents[1]


def main():
    source = ROOT / "reports/experiments/artist-slot.json"
    result = json.loads(source.read_text(encoding="utf-8"))
    controls = result["policies"]
    percentages = [
        100 * controls[key]["days_with_fresh_artist"] / result["days"]
        for key in ("length_baseline", "one_slot")
    ]
    delta = result["equal_user_delta_pp"]
    lower, upper = result["ci95_pp"]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 12})
    figure, (coverage, depth) = plt.subplots(1, 2, figsize=(14, 5.6), dpi=150)
    figure.patch.set_facecolor("#f6f3ec")
    for axis in (coverage, depth):
        axis.set_facecolor("#f6f3ec")
        axis.spines[["top", "right"]].set_visible(False)
        axis.grid(axis="y", color="#ddd7ca", zorder=0)
    figure.suptitle("Один ранний слот меняет состав списка", fontsize=19, fontweight="bold", y=0.98)
    coverage.bar([0, 1], percentages, width=0.55, color=["#8b918d", "#526c57"], zorder=3)
    coverage.set_xticks([0, 1], ["Базовый список", "Один слот"])
    coverage.set_ylim(0, 29)
    coverage.set_ylabel("Дни со свежим артистом в топ-3, %")
    coverage.set_title("Артист чаще появляется в списке", fontsize=14, pad=16)
    for index, value in enumerate(percentages):
        coverage.text(index, value + 0.8, f"{value:.2f}%".replace(".", ","),
                      ha="center", fontsize=17, fontweight="bold")
    depth.grid(False)
    depth.spines[["left", "top", "right"]].set_visible(False)
    depth.axvline(0, color="#8b918d", linestyle="--", linewidth=1.2)
    depth.errorbar(delta, 0, xerr=[[delta - lower], [upper - delta]],
                   color="#526c57", fmt="o", markersize=9, capsize=8, linewidth=3)
    depth.set_xlim(-0.15, 0.15)
    depth.set_ylim(-0.6, 0.6)
    depth.set_yticks([])
    depth.set_xlabel("Изменение исторической доли Listen+, п. п.")
    depth.set_title("Прирост глубины не установлен", fontsize=14, pad=16)
    depth.text(delta, 0.22, f"{delta:+.3f}".replace(".", ",") + " п. п.",
               ha="center", fontsize=18, fontweight="bold", color="#526c57")
    depth.text(0, -0.26, "95% интервал включает ноль", ha="center", color="#5a615d")
    figure.text(0.07, 0.055,
                f"Офлайн-перестановка записанных стартов · {result['days']:,} дней · "
                f"{result['users']:,} слушателей".replace(",", " "), fontsize=11)
    figure.text(0.07, 0.015,
                "Реальную долю участников с глубоким продолжением за 24 часа измерит A/B-тест. "
                "Источник — artist-slot.json.", fontsize=10, color="#5a615d")
    figure.subplots_adjust(left=0.07, right=0.97, top=0.80, bottom=0.24, wspace=0.35)
    figure.savefig(ROOT / "reports/experiments/main-hypothesis-summary.png")
    plt.close(figure)


if __name__ == "__main__":
    main()
