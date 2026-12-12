import re
import unicodedata
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from scipy.signal import find_peaks

# ---------------------------------------------------------------------------
# 1. Konfigurace a vstupní data z AI modelů
# ---------------------------------------------------------------------------
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

plt.rcParams["figure.dpi"] = 150
sns.set_theme(style="whitegrid", context="notebook")

RAW_AI_DATA = """
CHAT GPT (FREE VERSION)
Intimni konverzace: 0.0, "A man and woman sitting at a bar talking", 5.0, "The woman adjusts her hair while listening", 9.5, "The man reaches for his drink", 12.5, "The man lifts his glass and drinks", 16.5, "The man lowers and sets down his glass", 17.5, "The two continue their conversation", 26.0, "The man raises his hand to his face and looks down", 29.0, "The man looks back at the woman and continues talking"

GEMINI HYDROGEN:
Intimni konverzace: 4.0 Man talking to woman, 6.5 Woman adjusting hair and talking, 8.5 Man and woman talking, 12.0 Man reaching for his glass, 16.0 Man drinking from his glass, 18.5 Man putting down his glass, 25.0 Man and woman talking, 28.0 Man gesturing and looking down, 31.0 Woman touching man's chest and talking, 34.5 Man talking to woman

GEMINI AUTO:
Intimni konverzace: 3.5 Man talking to woman, 6.5 Woman touching face and talking, 9.0 Man gesturing and talking, 11.5 Man reaching for glass, 16.5 Man drinking from glass, 18.0 Man putting glass down, 25.0 Man and woman talking, 28.0 Man looking down, 31.0 Woman touching man's chest and talking, 34.5 Man talking to woman

CHAT GPT PRO HIGH THINK LEVEL:
Intimni konverzace: 0.0 "Man and woman talking at a nightclub table", 4.0 "Woman gestures and brushes her hair back", 6.5 "Couple continues talking", 8.0 "Man raises his hand while speaking", 9.0 "Man reaches for his glass", 11.5 "Man lifts his glass", 12.5 "Man drinks while the woman watches", 16.0 "Man lowers his glass", 17.5 "Man places the glass on the table and resumes talking", 25.0 "Man gestures and looks down at the table", 28.0 "Woman reaches toward the man's chest while speaking", 30.5 "Couple continues their conversation"

CHAT GPT instant:
Intimni konverzace: 0.0 "Man and woman talking at a bar", 8.5 "Man looks down and reaches for his drink", 11.5 "Man lifts his glass", 13.0 "Man takes a sip while the woman watches", 16.0 "Man lowers his glass onto the table", 18.5 "Man and woman resume their conversation", 25.0 "Man raises his hand and gestures while speaking", 27.5 "Man lowers his hand and looks down", 29.5 "Man looks back at the woman and continues talking"

CHAT GPT medium:
Intimni konverzace: 0.00 "Man and woman talking face-to-face at a bar", 8.00 "Man looks down and reaches for his drink", 10.00 "Man picks up his glass", 12.80 "Man raises the glass to his mouth", 14.00 "Man drinks while the woman watches", 16.40 "Man lowers his glass", 18.00 "Man places the glass back on the bar", 19.20 "Man and woman resume their conversation", 25.00 "Man raises his hand while speaking", 27.20 "Man lowers his hand and looks down", 29.00 "Man gestures toward his chest while talking", 31.00 "Woman responds as the man listens"
"""


def normalize_text(text: str) -> str:
    """Převede text na malá písmena bez diakritiky pro klasifikaci klíčových slov."""
    return "".join(
        c for c in unicodedata.normalize("NFD", str(text))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def parse_ai_data(raw_text: str) -> pd.DataFrame:
    """Rozparsuje textové výstupy AI modelů do strukturovaného DataFrame."""
    rows = []
    current_model = None

    for line in raw_text.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        if not line.startswith("Intimni konverzace:"):
            current_model = line.rstrip(":")
        else:
            content = line.replace("Intimni konverzace:", "").strip()
            matches = re.findall(r'(\d+\.\d+)\s*,?\s*(?:"([^"]+)"|([^,]+))', content)
            for ts, quoted_desc, unquoted_desc in matches:
                desc = quoted_desc if quoted_desc else unquoted_desc.strip()
                rows.append({
                    "model": current_model,
                    "video_name": "Intimní konverzace",
                    "ts_num": float(ts),
                    "label": desc,
                })

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# 2. Graf 1: Distribuce a shlukování segmentačních hranic napříč AI modely
# ---------------------------------------------------------------------------
def compute_ai_kde_and_peaks(df: pd.DataFrame, sigma: float = 1.0):
    """
    Vypočítá jádrový odhad hustoty (KDE se šířkou pásma sigma v sekundách)
    a detekuje konsenzuální vrcholy segmentace napříč AI modely.
    """
    ts = df["ts_num"].values
    n_models = df["model"].nunique()
    max_t = ts.max()

    grid = np.linspace(0, max_t + 2, 1000)
    density = (
        np.sum(np.exp(-0.5 * ((grid[:, None] - ts[None, :]) / sigma) ** 2), axis=1)
        / n_models
    )

    # Detekce konsenzuálních vrcholů (min. hustota 25 %, rozestup >= 2.0 s)
    min_dist_idx = int(2.0 / (grid[1] - grid[0]))
    peaks, _ = find_peaks(density, height=0.25, distance=min_dist_idx)
    peak_times = grid[peaks]
    peak_heights = density[peaks]

    summary = {
        "Video": "Intimní konverzace",
        "Počet modelů": n_models,
        "Celkem zastavení": len(ts),
        "Průměr zastavení / model": round(len(ts) / n_models, 2),
        "Konsenzuální vrcholy": len(peak_times),
    }
    return (grid, density, peak_times, peak_heights, ts), pd.DataFrame([summary])


def plot_ai_timestamp_distribution(df: pd.DataFrame, kde_tuple: tuple, summary_df: pd.DataFrame):
    """Vykreslí křivku hustoty shody, konsenzuální vrcholy a jednotlivé značky AI modelů."""
    grid, density, peak_times, peak_heights, ts = kde_tuple
    models = list(df["model"].unique())
    palette = sns.color_palette("Set2", len(models))

    fig, (ax_kde, ax_models) = plt.subplots(
        2, 1, figsize=(13, 7.5), sharex=True, gridspec_kw={"height_ratios": [2.2, 1.3]}
    )

    color_main = "#2a9d8f"
    ax_kde.plot(grid, density * 100, color=color_main, lw=2.4)
    ax_kde.fill_between(grid, 0, density * 100, color=color_main, alpha=0.22)

    for pt, ph in zip(peak_times, peak_heights):
        ax_kde.axvline(pt, color="#d62728", linestyle="--", alpha=0.55, lw=1.1)
        ax_kde.plot(pt, ph * 100, "o", color="#d62728", markersize=5.5)
        ax_kde.annotate(
            f"{pt:.1f}s\n({ph * 100:.0f}%)",
            (pt, ph * 100),
            textcoords="offset points",
            xytext=(0, 6),
            ha="center",
            fontsize=8,
            fontweight="bold",
            color="#b01e1e",
        )

    row = summary_df.iloc[0]
    ax_kde.set_title(
        f"Intimní konverzace (AI modely, n={row['Počet modelů']}) — "
        f"Celkem {row['Celkem zastavení']} značek (Ø {row['Průměr zastavení / model']} / model) | "
        f"{row['Konsenzuální vrcholy']} konsenzuálních vrcholů",
        fontsize=11.5,
        fontweight="bold",
        loc="left",
        pad=8,
    )
    ax_kde.set_ylabel("Hustota shody (%)", fontsize=10, fontweight="bold")
    ax_kde.set_ylim(0, max(115, np.max(density * 100) + 22))
    ax_kde.axhline(25, color="gray", linestyle=":", lw=0.9, label="Práh konsenzu (25 %)")
    ax_kde.legend(loc="upper right", fontsize=8.5, frameon=True)

    for idx, model_name in enumerate(reversed(models)):
        sub = df[df["model"] == model_name]
        ax_models.scatter(
            sub["ts_num"],
            np.full(len(sub), idx),
            color=palette[idx % len(palette)],
            edgecolors="black",
            linewidths=0.7,
            s=65,
            zorder=3,
        )
        ax_models.hlines(idx, 0, max(ts) + 2, color="#e5e7eb", lw=1, zorder=1)
        for pt in peak_times:
            ax_models.axvline(pt, color="#d62728", linestyle="--", alpha=0.25, lw=1)

    ax_models.set_yticks(range(len(models)))
    ax_models.set_yticklabels(list(reversed(models)), fontsize=9, fontweight="bold")
    ax_models.set_ylim(-0.6, len(models) - 0.4)
    ax_models.set_xlim(-0.5, max(ts) + 2)
    ax_models.set_xlabel("Čas ve videu: Intimní konverzace (sekundy)", fontsize=11, fontweight="bold")
    ax_models.set_ylabel("AI Model", fontsize=10, fontweight="bold")

    fig.suptitle(
        "Distribuce segmentačních hranic napříč AI modely (Graf 1)",
        fontsize=14,
        fontweight="bold",
        y=0.99,
    )
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / "ai_chart1_timestamp_clustering.png", bbox_inches="tight")
    plt.close()


# ---------------------------------------------------------------------------
# 3. Graf 2: Fyzický/pozorovatelný děj vs. kontextuální/interpretační popisky
# ---------------------------------------------------------------------------
# Pouze skutečné sociální, emoční a interpretační významy (nikoli neutrální "talking", "listening", "watching")
EN_CONTEXT_KEYWORDS = [
    # 1. Nesouhlas, odmítnutí, odpor, obrana, hádka, spor, utnutí konverzace, popíchnutí
    "refus", "reject", "disagre", "resist", "defend", "justif", "interrupt", "cut off",
    "teas", "argu", "talk back", "dispute", "attack", "disbeliev", "doesn't believe",
    # 2. Přesvědčování, naléhání, omluva, vysvětlování, souhlas, návrh, smíření
    "persuad", "convinc", "insist", "apologiz", "explain", "not buying",
    "no means no", "won't let", "agree", "propos", "suggest", "reconcil", "make up",
    # 3. Emoce, vnitřní stavy a vztahová interpretace
    "angry", "upset", "annoy", "doesn't care", "done with", "wants him back",
    "nervous", "awkward", "uncomfort", "flirt", "intim",
    # 4. Sociální role a kontext obsluhy
    "customer", "client", "guest", "service", "serv",
]


def classify_ai_label(text: str) -> str:
    clean = normalize_text(text)
    for kw in EN_CONTEXT_KEYWORDS:
        if kw in clean:
            return "Kontextuální / interpretační"
    return "Fyzický / pozorovatelný děj"


def plot_ai_semantic_analysis(df: pd.DataFrame):
    """Porovná podíl fyzických a kontextuálních popisků (celkově i po modelech) a vykreslí časovou osu."""
    df = df.copy()
    df["category"] = df["label"].apply(classify_ai_label)

    model_summary = df.groupby(["model", "category"]).size().unstack(fill_value=0)
    for col in ["Fyzický / pozorovatelný děj", "Kontextuální / interpretační"]:
        if col not in model_summary.columns:
            model_summary[col] = 0

    totals = pd.DataFrame(model_summary.sum(axis=0)).T
    totals.index = ["CELKEM (AI modely)"]
    full_summary = pd.concat([totals, model_summary])

    full_summary["Celkem"] = full_summary.sum(axis=1)
    full_summary["Fyzický %"] = full_summary["Fyzický / pozorovatelný děj"] / full_summary["Celkem"] * 100
    full_summary["Kontextuální %"] = full_summary["Kontextuální / interpretační"] / full_summary["Celkem"] * 100

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6), gridspec_kw={"width_ratios": [1.15, 1.45]})

    # Levý panel: Skládaný sloupcový graf
    pct_df = full_summary[["Fyzický %", "Kontextuální %"]]
    pct_df.plot(
        kind="bar",
        stacked=True,
        ax=ax1,
        color=["#3b82f6", "#ef4444"],
        edgecolor="black",
        width=0.58,
    )
    ax1.set_title("Fyzické vs. kontextuální popisky\n(Podíl odpovědí AI modelů)", fontsize=11.5, fontweight="bold")
    ax1.set_xlabel("")
    ax1.set_ylabel("Podíl popisků (%)", fontsize=10, fontweight="bold")
    ax1.set_ylim(0, 108)
    ax1.set_xticklabels(
        [f"{name}\n(n={int(full_summary.loc[name, 'Celkem'])})" for name in full_summary.index],
        rotation=25,
        ha="right",
        fontsize=8.5,
    )
    ax1.legend(["Fyzický / pozorovatelný děj", "Kontextuální / interpretační"], loc="lower right", fontsize=8.5)

    for idx, name in enumerate(full_summary.index):
        phys = pct_df.loc[name, "Fyzický %"]
        ctx = pct_df.loc[name, "Kontextuální %"]
        if phys > 6:
            ax1.text(idx, phys / 2, f"{phys:.1f}%", ha="center", va="center", color="white", fontweight="bold", fontsize=8.5)
        if ctx > 6:
            ax1.text(idx, phys + ctx / 2, f"{ctx:.1f}%", ha="center", va="center", color="white", fontweight="bold", fontsize=8.5)

    # Pravý panel: Časová osa pro Intimní konverzaci podle kategorie
    models_order = list(df["model"].unique())
    df["y_pos"] = df["model"].apply(lambda m: models_order.index(m))

    for cat, color, marker in [
        ("Fyzický / pozorovatelný děj", "#3b82f6", "o"),
        ("Kontextuální / interpretační", "#ef4444", "D"),
    ]:
        sub_c = df[df["category"] == cat]
        ax2.scatter(
            sub_c["ts_num"],
            sub_c["y_pos"],
            c=color,
            label=cat,
            s=58,
            marker=marker,
            alpha=0.9,
            edgecolors="black",
            linewidths=0.6,
        )

    ax2.set_yticks(range(len(models_order)))
    ax2.set_yticklabels(models_order, fontsize=8.5, fontweight="bold")
    ax2.invert_yaxis()
    ax2.set_xlabel("Čas ve videu: Intimní konverzace (sekundy)", fontsize=10, fontweight="bold")
    ax2.set_title("Intimní konverzace: Fyzické akce vs. sociální/kontextuální interpretace", fontsize=11.5, fontweight="bold")
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, 1.01), ncol=2, fontsize=8.5, frameon=True)

    annotations = [
        (5.0, "Úprava vlasů\n(fyzické)"),
        (12.5, "Pití ze sklenice\n(fyzické)"),
        (18.5, "Akt mluvení\n(fyzické)"),
        (29.5, "Gesto / dotek hrudi\n(fyzické)"),
    ]
    for t_ann, label_ann in annotations:
        ax2.axvline(t_ann, color="gray", linestyle=":", alpha=0.6)
        ax2.text(t_ann, -0.65, label_ann, fontsize=7.5, ha="center", color="#374151", fontweight="bold")

    ax2.set_ylim(len(models_order) - 0.3, -1.4)
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / "ai_chart2_hypothesis2_semantics.png", bbox_inches="tight")
    plt.close()

    return full_summary


# ---------------------------------------------------------------------------
# 4. Spuštění analýzy
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    df_ai = parse_ai_data(RAW_AI_DATA)
    kde_res, summary_table = compute_ai_kde_and_peaks(df_ai, sigma=1.0)

    print("=== Souhrnné metriky AI modelů (Intimní konverzace) ===")
    print(summary_table.to_string(index=False))

    plot_ai_timestamp_distribution(df_ai, kde_res, summary_table)
    semantic_table = plot_ai_semantic_analysis(df_ai)

    print("\n=== Hypotéza 2: Rozdělení fyzických vs. kontextuálních popisků ===")
    print(semantic_table.round(1).to_string())
    print(f"\nGrafy uloženy do složky: {OUTPUT_DIR.resolve()}")