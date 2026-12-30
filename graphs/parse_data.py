"""
parse_data.py – analýza lidských dat z experimentu KSY „Event segmentation in video“
=====================================================================================

CO SKRIPT DĚLÁ
--------------
Načte KSY_data.xlsx (export z Google Sheets, bez hlavičky; funguje i .csv),
vyhodnotí hypotézy H1 a H2 pro lidské respondenty a uloží grafy do output/.
Spuštění:  python parse_data.py   (soubor KSY_data.xlsx musí být ve stejné složce)

HYPOTÉZY
--------
H1: U více segmentovaných videí (viditelné jednotlivé kroky) bude rozptyl
    segmentačních hranic mezi respondenty menší (= vyšší shoda).
    Více segmentovaná: 1 Oběd, 2 Kavárna, 5 Trouba, 6 Čajovna
    Méně segmentovaná: 3 Fotbal, 4 Bar, 7 Intimní konverzace
H2: AI popisuje segmenty hlavně fyzicky, lidé více kontextově/interpretačně.
    (Lidská strana je zde, AI strana v parse_AI.py.)

DŮLEŽITÁ ROZHODNUTÍ (a proč)
----------------------------
1) Před 19. 11. 2026 23:36:17 měla aplikace prohozená videa 1 a 2.
   U starších záznamů proto zaměníme čísla 1 a 2 a zachováme respondenty.
2) VIDEO_DUR – skutečné délky videí (změřeno ffprobe), ne poslední klik.
3) Křivka hustoty (graf 1) = PODÍL RESPONDENTŮ, kteří mají značku do cca ±1 s
   (Gaussovo jádro, sigma = 1 s). Každý respondent přispívá max. 1,
   takže křivka nepřesáhne 100 % (dřívější verze sčítala kliky a šla přes 100 %).
4) Konsenzuální hranice = vrchol křivky, který je
     a) vyšší než ÚROVEŇ NÁHODY (95. percentil křivek z náhodného klikání,
        kde každý respondent dá stejný počet značek na náhodná místa) –
        počítá se zvlášť pro každé video, viz chance_threshold();
     b) aspoň 2 s od sousedního vrcholu.
   Dřívější pevný práh 25 % byl příliš nízký – překročilo by ho i náhodné klikání.
5) Shoda (graf 4, H1) = leave-one-out korelace podle Zackse et al.:
   video se rozdělí na biny (1 s nebo 2 s), každý respondent má vektor 0/1
   (klikl v binu?) a koreluje se s průměrem všech ostatních. Vyšší r = větší shoda.
   Shoda nezávisí na prahu z bodu 4.
6) Statistika:
   - Friedmanův test: liší se shoda mezi 7 videi? (opakovaná měření, neparametrický)
   - Wilcoxonův párový test: je shoda u více segmentovaných videí vyšší než
     u méně segmentovaných? (každý respondent porovnán sám se sebou)
     Počítá se pro toleranci 1 s i 2 s; 2 s se dá obhájit reakční dobou (~0,5–1 s).
7) Klasifikace popisků (H2) je automatická podle klíčových slov (CONTEXT_KEYWORDS),
   proto jen orientační. Kontextové = interpretace záměru, emocí, vztahu nebo
   sociální role ("odmítá", "přesvědčuje", "zákazník"). Neutrální "mluví muž"
   se počítá jako fyzický/pozorovatelný děj. Pro přesnější výsledky lze vyplnit
   ruční kódování v output/labels_for_coding.csv.

VÝSTUPY (output/)
-----------------
chart1_timestamp_clustering.png – křivky shody v čase + konsenzuální hranice (H1)
chart2_individual_stops.png     – počet značek na osobu a za minutu
chart3_hypothesis2_semantics.png– fyzické vs. kontextové popisky, videa 5–7 (H2)
chart4_agreement.png            – shoda respondentů podle videa (strukturovaná vs. méně)
chart5_h1_structured_vs_less.png– hlavní graf k H1: párové srovnání pro každého respondenta
summary.csv                     – číselné shrnutí po videích
labels_for_coding.csv           – všechny popisky + prázdný sloupec pro ruční kódování

LIMITACE
--------
7 videí, dvě varianty pořadí prvních dvou videí (pojmenování vždy
až u videí 5–7), automatická klasifikace popisků.
"""
import unicodedata
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from scipy.signal import find_peaks
from scipy.stats import friedmanchisquare, wilcoxon

# ---------------------------------------------------------------------------
# 1. Konfigurace
# ---------------------------------------------------------------------------
DATA_PATH = Path("KSY_data.xlsx")  # funguje i s .csv exportem
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

# Data před tímto časem pocházejí ze staré verze experimentu (jiné pořadí videí)
CUTOFF = pd.Timestamp("2026-11-19 23:36:17")

VIDEO_NAMES = {
    1: "Uvaření obědu",
    2: "Objednávka v kavárně",
    3: "Fotbal",
    4: "Drinky v baru",
    5: "Trouba",
    6: "Objednávka v čajovně",
    7: "Intimní konverzace",
}
# H1: více segmentovaná videa (viditelné jednotlivé kroky) vs. méně segmentovaná
MORE_SEGMENTED = [1, 2, 5, 6]   # Oběd, Kavárna, Trouba, Čajovna
LESS_SEGMENTED = [3, 4, 7]      # Fotbal, Bar, Intimní konverzace
# Pořadí videí v grafech: nejdřív strukturovaná, pak méně strukturovaná
VIDEO_ORDER = MORE_SEGMENTED + LESS_SEGMENTED
GROUP_NAME = {v: "Strukturované" for v in MORE_SEGMENTED} | {v: "Méně strukturované" for v in LESS_SEGMENTED}
GROUP_COLOR = {"Strukturované": "#2563eb", "Méně strukturované": "#ea580c"}

# Skutečné délky videí v sekundách (ffprobe)
VIDEO_DUR = {1: 66.99, 2: 81.69, 3: 34.54, 4: 26.67, 5: 32.21, 6: 75.56, 7: 34.92}

plt.rcParams["figure.dpi"] = 150
sns.set_theme(style="whitegrid", context="notebook")
plt.rcParams["axes.grid.axis"] = "y"  # jen vodorovná mřížka, svislé šedé čáry vypnuté


def strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(text))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def load_and_clean_data(filepath: Path) -> pd.DataFrame:
    names = ["log_time", "participant", "video_task", "event_type",
             "timestamp_sec", "timestamp_fmt", "label", "unused_col", "notes"]
    if filepath.suffix.lower() == ".csv":
        df = pd.read_csv(filepath, header=None, dtype=str, encoding="utf-8")
        df.columns = names[:df.shape[1]]
        df["log_time"] = pd.to_datetime(df["log_time"], dayfirst=True)
        # Export z Google Sheets rozbil desetinné čárky ve sloupci sekund
        # (např. "3322" místo 3,322) -> sekundy počítáme z formátu mm:ss.cc
        mmss = df["timestamp_fmt"].str.extract(r"(\d+):(\d+(?:\.\d+)?)")
        df["timestamp_sec"] = mmss[0].astype(float) * 60 + mmss[1].astype(float)
    else:
        df = pd.read_excel(filepath, sheet_name="List 1", header=None)
        df.columns = names[:df.shape[1]]
        df["log_time"] = pd.to_datetime(df["log_time"])

    df["video_num"] = df["video_task"].str.extract(r"Video (\d+)").astype(int)
    # Původní video_task zůstává pro kontrolu. Analýza používá video_num.
    old = df["log_time"] < CUTOFF
    swap = old & df["video_num"].isin([1, 2])
    df.loc[swap, "video_num"] = df.loc[swap, "video_num"].map({1: 2, 2: 1})

    df["ts_num"] = pd.to_numeric(df["timestamp_sec"], errors="coerce")
    clean_df = df[df["ts_num"].notna()].copy()
    clean_df["video_name"] = clean_df["video_num"].map(VIDEO_NAMES)
    print(f"Načteno řádků: {len(df)}, ze staré verze: {old.sum()}, "
          f"z toho s prohozeným číslem videa: {swap.sum()}.")
    print(f"Řádků bez platného času značky: {len(df) - len(clean_df)}.")
    # všichni účastníci obou verzí (i ti, kdo u některého videa nedali žádnou značku)
    clean_df.attrs["participants"] = sorted(df["participant"].unique())
    return clean_df


def participants_of(clean_df):
    return clean_df.attrs.get("participants", sorted(clean_df["participant"].unique()))


# ---------------------------------------------------------------------------
# 2. Hypotéza 1: shoda segmentačních hranic
# ---------------------------------------------------------------------------
def chance_threshold(counts, dur: float, grid: np.ndarray, sigma: float = 1.0,
                     n_sim: int = 300, q: float = 95, seed: int = 42) -> float:
    """
    Práh konsenzu odvozený z náhody: kolik by ukazovala křivka, kdyby každý
    respondent dal stejný počet značek, ale na náhodná místa ve videu.
    Vrací q-tý percentil hodnot náhodných křivek (výchozí 95 %).
    """
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n_sim):
        dens = np.zeros_like(grid)
        for c in counts:
            if c:
                pts = rng.uniform(0, dur, c)
                dens += np.exp(-0.5 * ((grid[:, None] - pts[None, :]) / sigma) ** 2).max(axis=1)
        vals.append(dens / len(counts))
    return float(np.percentile(np.concatenate(vals), q))


THRESHOLDS = {}  # video_num -> práh konsenzu (0–1), naplní compute_kde_and_peaks


def compute_kde_and_peaks(clean_df: pd.DataFrame, sigma: float = 1.0):
    """
    Křivka = podíl respondentů, kteří mají značku v okolí času t.
    Příspěvek každého respondenta je omezen na max. 1 (více kliků jedné osoby
    blízko sebe už nenafukuje hustotu nad 100 %).
    """
    kde_results, rows = {}, []
    participants = participants_of(clean_df)
    n_p = len(participants)

    for v in range(1, 8):
        sub = clean_df[clean_df["video_num"] == v]
        ts = sub["ts_num"].values
        dur = VIDEO_DUR[v]
        grid = np.linspace(0, dur, 1000)

        per_person = np.zeros((n_p, len(grid)))
        for i, p in enumerate(participants):
            pts = sub.loc[sub["participant"] == p, "ts_num"].values
            if len(pts):
                g = np.exp(-0.5 * ((grid[:, None] - pts[None, :]) / sigma) ** 2)
                per_person[i] = g.max(axis=1)
        density = per_person.mean(axis=0)

        # Práh = co by vzniklo náhodným klikáním (95. percentil), viz chance_threshold
        counts = [int((sub["participant"] == p).sum()) for p in participants]
        thr = chance_threshold(counts, dur, grid[::4], sigma)
        THRESHOLDS[v] = thr

        min_dist_idx = int(2.0 / (grid[1] - grid[0]))
        peaks, _ = find_peaks(density, height=thr, distance=min_dist_idx)
        kde_results[v] = (grid, density, grid[peaks], density[peaks], ts)

        rows.append({
            "Video": VIDEO_NAMES[v],
            "Úloha": "Značkování" if v <= 4 else "Značkování + pojmenování",
            "Délka (s)": round(dur, 1),
            "Celkem zastavení": len(ts),
            "Zastavení / osoba": round(len(ts) / n_p, 1),
            "Zastavení / min": round(len(ts) / n_p / dur * 60, 1),
            "Práh konsenzu (%)": round(thr * 100),
            "Konsenzuální vrcholy": len(peaks),
        })
    return kde_results, pd.DataFrame(rows)


def compute_agreement(clean_df: pd.DataFrame, bin_s: float = 1.0) -> pd.DataFrame:
    """
    Segmentační shoda (Zacks et al.): pro každého respondenta korelace jeho
    binárního vektoru značek (biny po bin_s s) s průměrem ostatních (leave-one-out).
    """
    participants = participants_of(clean_df)
    out = []
    for v in range(1, 8):
        sub = clean_df[clean_df["video_num"] == v]
        nb = int(np.ceil(VIDEO_DUR[v] / bin_s))
        M = np.zeros((len(participants), nb))
        for i, p in enumerate(participants):
            for t in sub.loc[sub["participant"] == p, "ts_num"]:
                M[i, min(int(t // bin_s), nb - 1)] = 1
        for i, p in enumerate(participants):
            if M[i].sum() == 0:
                r = np.nan
            else:
                r = np.corrcoef(M[i], np.delete(M, i, 0).mean(axis=0))[0, 1]
            out.append({"video_num": v, "participant": p, "r": r})
    return pd.DataFrame(out)


def plot_timestamp_clustering(kde_results: dict, summary_df: pd.DataFrame, n_p: int):
    fig, axes = plt.subplots(7, 1, figsize=(13, 16.5))
    shades = {"Strukturované": sns.color_palette("Blues_d", 4),
              "Méně strukturované": sns.color_palette("Oranges_d", 3)}
    palette = [shades[GROUP_NAME[v]][(MORE_SEGMENTED + LESS_SEGMENTED).index(v) % 4
               if v in MORE_SEGMENTED else LESS_SEGMENTED.index(v)] for v in VIDEO_ORDER]
    rng = np.random.RandomState(42)

    for idx, v in enumerate(VIDEO_ORDER):
        ax = axes[idx]
        grid, density, peak_times, peak_heights, ts = kde_results[v]
        ax.plot(grid, density * 100, color=palette[idx], lw=2.2)
        ax.fill_between(grid, 0, density * 100, color=palette[idx], alpha=0.22)
        ax.axhline(THRESHOLDS[v] * 100, color="#6b7280", lw=1, ls=":")
        ax.text(VIDEO_DUR[v], THRESHOLDS[v] * 100 - 3, f"náhoda {THRESHOLDS[v] * 100:.0f} %",
                ha="right", va="top", fontsize=7.5, color="#4b5563")

        y_jitter = rng.uniform(-14, -3, size=len(ts))
        ax.scatter(ts, y_jitter, color="#2c3e50", alpha=0.45, s=14, marker="|", linewidths=1.5)

        for pt, ph in zip(peak_times, peak_heights):
            ax.axvline(pt, color="#d62728", linestyle="--", alpha=0.45, lw=1)
            ax.plot(pt, ph * 100, "o", color="#d62728", markersize=5)
            ax.annotate(f"{pt:.1f}s", (pt, ph * 100), textcoords="offset points",
                        xytext=(0, 5), ha="center", fontsize=8, fontweight="bold", color="#b01e1e")

        row = summary_df[summary_df["Video"] == VIDEO_NAMES[v]].iloc[0]
        ax.set_title(
            f"{row['Video']} ({row['Úloha']}) — {row['Celkem zastavení']} značek | "
            f"{row['Konsenzuální vrcholy']} konsenzuálních vrcholů",
            fontsize=10.5, fontweight="bold", loc="left", pad=4)
        ax.set_title(GROUP_NAME[v].upper(), fontsize=9, fontweight="bold", loc="right", pad=4,
                     color=GROUP_COLOR[GROUP_NAME[v]])
        ax.set_ylabel("Respondenti (%)", fontsize=9)
        ax.set_ylim(-17, 118)
        ax.set_xlim(0, VIDEO_DUR[v])
        ax.axhline(0, color="gray", lw=0.8)

    axes[-1].set_xlabel("Čas ve videu (sekundy)", fontsize=11, fontweight="bold")
    fig.suptitle(
        f"Shlukování segmentačních hranic (Hypotéza 1) — n = {n_p} respondentů\n"
        "Křivka = podíl respondentů se značkou v okolí ±1 s; vrchol = nad úrovní náhodného klikání (tečkovaná čára)",
        fontsize=13, fontweight="bold", y=0.998)
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / "chart1_timestamp_clustering.png", bbox_inches="tight")
    plt.close()


def plot_individual_stops(clean_df: pd.DataFrame):
    participants = participants_of(clean_df)
    grid = pd.MultiIndex.from_product([range(1, 8), participants],
                                      names=["video_num", "participant"]).to_frame(index=False)
    p_counts = grid.merge(
        clean_df.groupby(["video_num", "participant"]).size().reset_index(name="stops"),
        on=["video_num", "participant"], how="left").fillna({"stops": 0})
    p_counts["per_min"] = p_counts["stops"] / p_counts["video_num"].map(VIDEO_DUR) * 60

    fig, axes = plt.subplots(1, 2, figsize=(15, 5.8))
    for ax, col, title, ylab in [
        (axes[0], "stops", "Počet značek na respondenta", "Značek na osobu"),
        (axes[1], "per_min", "Značek za minutu videa (normalizováno délkou)", "Značek / min"),
    ]:
        box_pal = {v: GROUP_COLOR[GROUP_NAME[v]] for v in VIDEO_ORDER}
        sns.boxplot(data=p_counts, x="video_num", y=col, ax=ax, hue="video_num", order=VIDEO_ORDER,
                    palette=box_pal, width=0.5, fliersize=0, legend=False, boxprops={"alpha": 0.45})
        sns.stripplot(data=p_counts, x="video_num", y=col, ax=ax, color="#1f2937", order=VIDEO_ORDER,
                      size=5.5, jitter=0.16, alpha=0.75)
        means = p_counts.groupby("video_num")[col].mean().reindex(VIDEO_ORDER)
        top = p_counts[col].max()
        for i, m in enumerate(means):
            ax.text(i, top * 1.06, f"μ = {m:.1f}", ha="center", fontsize=9, fontweight="bold")
        ax.set_ylim(-0.5, top * 1.15)
        ax.set_title(title, fontsize=12, fontweight="bold")
        ax.set_xlabel("")
        ax.set_ylabel(ylab)
        ax.set_xticks(range(7))
        ax.set_xticklabels([VIDEO_NAMES[i] + (" *" if i >= 5 else "") for i in VIDEO_ORDER],
                           rotation=20, ha="right", fontsize=9)
        ax.axvline(3.5, color="#6b7280", lw=1, ls="--")
        ax.text(1.5, top * 1.12, "Strukturované", ha="center", fontsize=9.5, fontweight="bold",
                color=GROUP_COLOR["Strukturované"])
        ax.text(5, top * 1.12, "Méně strukturované", ha="center", fontsize=9.5, fontweight="bold",
                color=GROUP_COLOR["Méně strukturované"])
        ax.set_ylim(-0.5, top * 1.2)
    fig.suptitle("* = úloha značkování + pojmenování (videa 5–7); ostatní pouze značkování",
                 fontsize=10.5, y=0.02)
    sns.despine(left=True)
    plt.tight_layout(rect=(0, 0.04, 1, 1))
    plt.savefig(OUTPUT_DIR / "chart2_individual_stops.png", bbox_inches="tight")
    plt.close()


def plot_agreement(agree_df: pd.DataFrame, n_p: int):
    fig, ax = plt.subplots(figsize=(11, 5.5))
    df = agree_df.copy()
    df["Video"] = df["video_num"].map(VIDEO_NAMES)
    order = [VIDEO_NAMES[v] for v in VIDEO_ORDER]
    task_color = {VIDEO_NAMES[v]: GROUP_COLOR[GROUP_NAME[v]] for v in VIDEO_ORDER}

    means = df.groupby("Video")["r"].mean().reindex(order)
    sems = df.groupby("Video")["r"].sem().reindex(order)
    ax.bar(range(len(order)), means, yerr=sems, capsize=4,
           color=[task_color[o] for o in order], alpha=0.8, edgecolor="black", width=0.6)
    for i, o in enumerate(order):
        vals = df.loc[df["Video"] == o, "r"].dropna()
        ax.scatter(np.full(len(vals), i) + np.random.RandomState(i).uniform(-0.15, 0.15, len(vals)),
                   vals, color="#111827", s=14, alpha=0.6, zorder=3)
        ax.text(i, -0.12, f"{means[o]:.2f}", ha="center", fontsize=10, fontweight="bold")
    ax.set_xticks(range(len(order)))
    ax.set_xticklabels(order, rotation=15, ha="right")
    ax.axvline(3.5, color="#6b7280", lw=1, ls="--")
    for grp, xs in [("Strukturované", range(0, 4)), ("Méně strukturované", range(4, 7))]:
        m = df[df["video_num"].isin([VIDEO_ORDER[i] for i in xs])].groupby("participant")["r"].mean().mean()
        ax.hlines(m, xs[0] - 0.4, xs[-1] + 0.4, color=GROUP_COLOR[grp], lw=2, ls="--")
        ax.text((xs[0] + xs[-1]) / 2, 0.92, f"{grp}\nprůměr r = {m:.2f}", ha="center", va="top",
                fontsize=9.5, fontweight="bold", color=GROUP_COLOR[grp])
    ax.set_ylabel("Shoda s ostatními (korelace r)")
    ax.set_ylim(-0.18, 1.0)
    ax.axhline(0, color="gray", lw=0.8)
    ax.set_title(f"Segmentační shoda podle videa (Hypotéza 1) — n = {n_p}\n"
                 "Korelace značek každého respondenta s průměrem ostatních (biny 2 s); sloupec = průměr ± SE",
                 fontsize=11.5, fontweight="bold")
    sns.despine(left=True)
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / "chart4_agreement.png", bbox_inches="tight")
    plt.close()


def plot_h1_paired(clean_df: pd.DataFrame, bin_s: float = 2.0):
    """
    Graf k H1: pro každého respondenta průměrná shoda u strukturovaných a u méně
    strukturovaných videí, spojené čárou. Zelená čára = vyšší shoda u strukturovaných.
    Vpravo výsledek párového Wilcoxonova testu.
    """
    w = compute_agreement(clean_df, bin_s=bin_s).pivot(index="participant", columns="video_num", values="r")
    more, less = w[MORE_SEGMENTED].mean(axis=1), w[LESS_SEGMENTED].mean(axis=1)
    ok = more.notna() & less.notna()
    more, less = more[ok], less[ok]
    res = wilcoxon(more, less)
    up = (more > less).sum()

    fig, ax = plt.subplots(figsize=(7.5, 6))
    for p in more.index:
        c = "#16a34a" if more[p] > less[p] else "#9ca3af"
        ax.plot([0, 1], [more[p], less[p]], color=c, lw=1.4, alpha=0.8, zorder=2)
    ax.scatter(np.zeros(len(more)), more, color=GROUP_COLOR["Strukturované"], s=40, zorder=3, edgecolor="black", lw=0.5)
    ax.scatter(np.ones(len(less)), less, color=GROUP_COLOR["Méně strukturované"], s=40, zorder=3, edgecolor="black", lw=0.5)
    for x, vals, grp in [(0, more, "Strukturované"), (1, less, "Méně strukturované")]:
        ax.hlines(vals.mean(), x - 0.18, x + 0.18, color=GROUP_COLOR[grp], lw=4, zorder=4)
        ax.text(x + (-0.22 if x == 0 else 0.22), vals.mean(), f"průměr\n{vals.mean():.2f}",
                ha="right" if x == 0 else "left", va="center", fontsize=10, fontweight="bold",
                color=GROUP_COLOR[grp])
    ax.set_xticks([0, 1])
    ax.set_xticklabels(["Strukturovaná videa\n(Oběd, Kavárna, Trouba, Čajovna)",
                        "Méně strukturovaná videa\n(Fotbal, Bar, Intimní konverzace)"], fontsize=9.5)
    ax.set_xlim(-0.6, 1.6)
    ax.set_ylabel(f"Shoda s ostatními (korelace r, tolerance {bin_s:.0f} s)")
    ax.set_title("Hypotéza 1: shodují se lidé víc u strukturovaných videí?\n"
                 f"Vyšší shoda u strukturovaných: {up} z {len(more)} respondentů "
                 f"(zelené čáry) | Wilcoxon p = {res.pvalue:.3f}",
                 fontsize=11.5, fontweight="bold")
    ax.grid(axis="x", visible=False)
    sns.despine(left=True)
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / "chart5_h1_structured_vs_less.png", bbox_inches="tight")
    plt.close()


# ---------------------------------------------------------------------------
# 3. Hypotéza 2: fyzický pohyb vs. kontextuální popisky
# ---------------------------------------------------------------------------
# Pozn.: automatická klasifikace podle klíčových slov je jen orientační,
# pro finální výsledky doporučujeme ruční kódování (viz labels_for_coding.csv).
# Počítají se jen skutečné interpretace (záměr, emoce, vztah, sociální role),
# nikoli neutrální popis mluvení ("mluví muž").
CONTEXT_KEYWORDS = [
    # 1. Nesouhlas, odmítnutí, odpor, obrana, hádka, spor, utnutí konverzace, popíchnutí
    "odmit", "zamit", "nesouhlas", "odpor", "se brani", "obhaj", "utne", "utnuti",
    "popich", "hadk", "odmlouv", "do utoku", "neveri", "spor ",  # mezera: nechytat "sporák"
    # 2. Přesvědčování, naléhání, omluva, vysvětlování, souhlas, návrh, smíření
    "presvedc", "naleh", "omlouv", "omluv", "vysvetl", "nebere",
    "ne znamena ne", "nenecha", "ji ne", "souhlas", "navrh", "smiren",
    # 3. Emoce, vnitřní stavy a vztahová interpretace
    "nastvan", "je to jedno", "skoncil s ni", "chce zpatky", "zlobi",
    "nervoz", "rozpak", "flirt", "intim",
    # 4. Sociální role a kontext obsluhy (Video 6 – Objednávka v čajovně)
    "zakaznik", "host", "servis", "naservirov", "servir",
]


def classify_label(text: str) -> str:
    clean = strip_accents(text) + " "
    for kw in CONTEXT_KEYWORDS:
        if kw in clean:
            return "Kontextuální / komunikační / cíl"
    return "Fyzický / motorický pohyb"


def plot_semantic_analysis(clean_df: pd.DataFrame, kde_results: dict):
    naming_df = clean_df[clean_df["event_type"] == "naming"].copy()
    naming_df["category"] = naming_df["label"].apply(classify_label)
    naming_df[["participant", "video_name", "ts_num", "label", "category"]].assign(
        manual_category="").to_csv(OUTPUT_DIR / "labels_for_coding.csv", index=False, encoding="utf-8-sig")

    cat_summary = naming_df.groupby(["video_num", "category"]).size().unstack(fill_value=0)
    for c in ["Fyzický / motorický pohyb", "Kontextuální / komunikační / cíl"]:
        if c not in cat_summary:
            cat_summary[c] = 0
    cat_summary["Celkem"] = cat_summary[["Fyzický / motorický pohyb", "Kontextuální / komunikační / cíl"]].sum(axis=1)
    cat_summary["Fyzický %"] = cat_summary["Fyzický / motorický pohyb"] / cat_summary["Celkem"] * 100
    cat_summary["Kontextuální %"] = cat_summary["Kontextuální / komunikační / cíl"] / cat_summary["Celkem"] * 100
    cat_summary.index = [VIDEO_NAMES[v] for v in cat_summary.index]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6.2), gridspec_kw={"width_ratios": [1, 1.7]})

    pct_df = cat_summary[["Fyzický %", "Kontextuální %"]]
    pct_df.plot(kind="bar", stacked=True, ax=ax1, color=["#3b82f6", "#ef4444"],
                edgecolor="black", width=0.55, legend=False)
    ax1.set_title("Fyzické vs. kontextuální popisky\n(videa 5–7, automatická klasifikace)",
                  fontsize=11.5, fontweight="bold")
    ax1.set_xlabel("")
    ax1.set_ylabel("Podíl popisků (%)")
    ax1.set_ylim(0, 112)
    ax1.set_xticklabels([f"{n}\n(n={cat_summary.loc[n, 'Celkem']})" for n in cat_summary.index], rotation=0, fontsize=9)
    for idx, name in enumerate(cat_summary.index):
        phys, ctx = pct_df.loc[name, "Fyzický %"], pct_df.loc[name, "Kontextuální %"]
        ax1.text(idx, phys / 2, f"{phys:.0f} %", ha="center", va="center", color="white", fontweight="bold")
        if ctx > 6:
            ax1.text(idx, phys + ctx / 2, f"{ctx:.0f} %", ha="center", va="center", color="white", fontweight="bold")
    ax1.legend(["Fyzický / motorický pohyb", "Kontextuální / komunikační"],
               loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=1, fontsize=9, frameon=False)

    # Pravý panel: Intimní konverzace, respondenti × čas, vrcholy z KDE
    v7 = naming_df[naming_df["video_num"] == 7].copy()
    people = participants_of(clean_df)
    ypos = {p: i for i, p in enumerate(people)}
    v7["y_pos"] = v7["participant"].map(ypos)
    _, _, peak_times, _, _ = kde_results[7]
    for pt in peak_times:
        ax2.axvline(pt, color="#9ca3af", ls="--", lw=1, zorder=0)
        ax2.text(pt, len(people) - 0.3, f"{pt:.1f}s", ha="center", fontsize=8, color="#4b5563", fontweight="bold")
    for cat, color, marker in [("Fyzický / motorický pohyb", "#3b82f6", "o"),
                               ("Kontextuální / komunikační / cíl", "#ef4444", "D")]:
        s = v7[v7["category"] == cat]
        ax2.scatter(s["ts_num"], s["y_pos"], c=color, label=cat.replace(" / cíl", ""), s=46, marker=marker,
                    alpha=0.9, edgecolors="black", linewidths=0.5, zorder=3)
    ax2.set_yticks(range(len(people)))
    ax2.set_yticklabels(people, fontsize=8.5)
    ax2.set_ylim(-0.8, len(people) + 0.4)
    ax2.set_xlim(0, VIDEO_DUR[7])
    ax2.set_xlabel("Čas ve videu (sekundy)")
    ax2.set_title("Intimní konverzace: popisky jednotlivých respondentů\n(přerušované čáry = konsenzuální hranice)",
                  fontsize=11.5, fontweight="bold")
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2, fontsize=9, frameon=False)
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / "chart3_hypothesis2_semantics.png", bbox_inches="tight")
    plt.close()
    return cat_summary


# ---------------------------------------------------------------------------
# 4. Spuštění
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    df_clean = load_and_clean_data(DATA_PATH)
    n_p = len(participants_of(df_clean))
    print(f"Respondentů celkem: {n_p}, značek: {len(df_clean)}")

    kde_res, summary_table = compute_kde_and_peaks(df_clean, sigma=1.0)
    agree = compute_agreement(df_clean, bin_s=2.0)
    summary_table["Shoda r (průměr)"] = agree.groupby("video_num")["r"].mean().round(2).values
    summary_table["Shoda r (SD)"] = agree.groupby("video_num")["r"].std().round(2).values

    print("\n=== Souhrnné metriky podle videa ===")
    print(summary_table.to_string(index=False))
    summary_table.to_csv(OUTPUT_DIR / "summary.csv", index=False, encoding="utf-8-sig")

    wide = agree.pivot(index="participant", columns="video_num", values="r").dropna()
    stat, p = friedmanchisquare(*[wide[c] for c in wide.columns])
    print(f"\nFriedmanův test (liší se shoda mezi videi?): χ²={stat:.2f}, p={p:.4f}, n={len(wide)}")

    # H1: více vs. méně segmentovaná videa (párový Wilcoxonův test přes respondenty)
    print("\n=== H1: více vs. méně segmentovaná videa ===")
    for b in [1.0, 2.0]:
        w = compute_agreement(df_clean, bin_s=b).pivot(index="participant", columns="video_num", values="r")
        more, less = w[MORE_SEGMENTED].mean(axis=1), w[LESS_SEGMENTED].mean(axis=1)
        ok = more.notna() & less.notna()
        res = wilcoxon(more[ok], less[ok])
        print(f"Tolerance {b:.0f} s: více segm. r={more[ok].mean():.2f}, méně segm. r={less[ok].mean():.2f}, "
              f"vyšší u více segm.: {(more[ok] > less[ok]).sum()}/{ok.sum()} lidí, Wilcoxon p={res.pvalue:.4f}")

    plot_timestamp_clustering(kde_res, summary_table, n_p)
    plot_individual_stops(df_clean)
    plot_agreement(agree, n_p)
    plot_h1_paired(df_clean, bin_s=2.0)
    semantic_table = plot_semantic_analysis(df_clean, kde_res)

    print("\n=== Hypotéza 2: Rozdělení popisků ===")
    print(semantic_table.round(1).to_string())
    print(f"\nGrafy uloženy do složky: {OUTPUT_DIR.resolve()}")
