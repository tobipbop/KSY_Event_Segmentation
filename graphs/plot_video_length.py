"""Intimní konverzace — počet segmentů podle délky ukázky.

Spuštění ze složky se skriptem a video_length.json:
    python plot_video_length.py
    python plot_video_length.py --json video_length.json --output graf.png

JSON: název modelu -> 10s, 20s, full -> původní odpověď na jednom řádku.
Každý čas s popiskem je jeden segment, včetně času 0. Chybějící začátek
nedoplňujeme. Samostatnou značku End/Konec nezapočítáváme.
"""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator

BASE = Path(__file__).resolve().parent
# Skutečná délka původního videa podle parse_data.py.
DURATIONS = {"10s": 10, "20s": 20, "full": 34.92}
STYLES = [("#3576d5", "-"), ("#078267", "--"), ("#8148bc", "-."), ("#c35a20", "-")]
ENTRY = re.compile(r'(\d+(?:\.\d+)?)\s*,?\s+(?:"([^"]+)"|(.+?))(?=,\s*\d+(?:\.\d+)?\s*,?\s+|$)')


def count_segments(response, duration):
    text = response.strip()
    count, previous, pos = 0, -1, 0
    while pos < len(text):
        match = ENTRY.match(text, pos)
        if not match:
            raise ValueError(f"Chybná odpověď u: {text[pos:pos+50]}")
        time = float(match[1])
        label = (match[2] or match[3]).strip()
        if not previous < time <= duration or not label:
            raise ValueError(f"Neplatná značka: {match[0]}")
        if label.casefold() not in ("end", "konec"):
            count += 1
        previous = time
        pos = match.end()
        if pos < len(text):
            pos = re.compile(r',\s*').match(text, pos).end()
    if not count:
        raise ValueError("Chybí segmenty.")
    return count


def plot(data, output):
    xs = list(DURATIONS.values())
    fig, ax = plt.subplots(figsize=(12, 6.3))
    fig.subplots_adjust(left=.085, right=.72, top=.84, bottom=.19)
    fig.text(.085, .93, "Intimní konverzace", fontsize=18, weight="bold", color="#182537")
    fig.text(.085, .875, "Počet segmentů podle délky ukázky", fontsize=13, color="#475569")
    points = defaultdict(list)
    print("Model | 10 s | 20 s | celé video")
    for i, (name, clips) in enumerate(data.items()):
        ys = [count_segments(clips[key], dur) for key, dur in DURATIONS.items()]
        print(name, *ys, sep=" | ")
        color, style = STYLES[i % len(STYLES)]
        ax.plot(xs, ys, color=color, ls=style, lw=2.6)
        for x, y in zip(xs, ys):
            points[x, y].append((name, color))

    for (x, y), group in points.items():
        color = group[0][1] if len(group) == 1 else "#26364a"
        ax.text(x, y, str(y), ha="center", va="center", weight="bold", color=color,
                fontsize=10, bbox=dict(boxstyle="circle,pad=.35", fc="white", ec=color, lw=1.6))
        if x == xs[-1]:
            for j, (name, ink) in enumerate(group):
                offset = 19 * ((len(group)-1)/2 - j)
                ax.annotate(name, (x, y), xytext=(36, offset), textcoords="offset points",
                            va="center", color=ink, fontsize=11, weight="bold",
                            arrowprops=dict(arrowstyle="-", color=ink, lw=1.6, shrinkB=13))
    ax.set_xlim(xs[0]-1.25, xs[-1]+.9)
    ax.set_ylim(0, max(y for x, y in points)+1.2)
    ax.set_xticks(xs, ["10 s", "20 s", "Celé video (34,92 s)"])
    ax.yaxis.set_major_locator(MaxNLocator(integer=True, nbins=14))
    ax.set_ylabel("Počet segmentů", weight="bold", labelpad=12)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#dce3ea", lw=.85)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(length=0, pad=9, colors="#344256", labelsize=10)
    fig.text(.085, .055, "Každý popsaný segment se počítá jednou, včetně začátku v čase 0. Tmavý kroužek označuje shodu více modelů.",
             fontsize=10, color="#475569")
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=180, bbox_inches="tight", pad_inches=.25)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", type=Path, default=BASE / "video_length.json")
    parser.add_argument("--output", type=Path, default=BASE / "output" / "video_length.png")
    args = parser.parse_args()
    plot(json.loads(args.json.read_text(encoding="utf-8-sig")), args.output)
    print(args.output.resolve())
