"""
parse_AI.py – analýza odpovědí AI modelů a srovnání s lidmi (hlavně hypotéza H2)
================================================================================

CO SKRIPT DĚLÁ
--------------
Vezme textové odpovědi AI chatbotů (RAW_AI_DATA níže), převede je na časy
a popisky, vyhodnotí je stejně jako lidská data a porovná je s lidmi,
zvlášť pro každé video, ke kterému máme odpovědi AI.
Spuštění:  python parse_AI.py
Potřebuje ve stejné složce parse_data.py a KSY_data.xlsx (bere z nich lidská
data, délky videí a výpočet úrovně náhody).

JAK PŘIDAT ODPOVĚĎ
------------------
V RAW_AI_DATA je název modelu na samostatném řádku (končí dvojtečkou) a pod ním
pro každé video jeden řádek "Název videa: čas popis, čas popis, ...", např.
    CLAUDE OPUS 5.5 HIGH:
    Trouba: 3.0 "Picking up the oven glove", 6.0 "Opening the oven door", ...
    Intimni konverzace: 4.0 "Woman touches her hair", ...
Názvy videí: viz VIDEO_KEYS (bez diakritiky i s ní, velikost písmen nevadí).
Časy mohou být celá čísla, desetinná čísla i ve formátu mm:ss,
popisky v uvozovkách i bez nich (bez uvozovek nesmí popisek obsahovat čárku).
Rodina modelu (ChatGPT / Gemini / Claude / Grok) se pozná z názvu
(model_family); modely se podle ní automaticky seřadí a obarví.

DŮLEŽITÁ ROZHODNUTÍ (a proč)
----------------------------
1) Značky v čase 0 a popisky "End"/"Konec" se ignorují – jsou to začátek/konec
   videa, ne hranice mezi událostmi.
2) Křivka hustoty = PODÍL MODELŮ se značkou do cca ±1 s (každý model max. 1×),
   stejně jako u lidí v parse_data.py.
3) Konsenzuální hranice AI = vrchol nad úrovní náhody (95. percentil náhodného
   klikání se stejným počtem značek na model), min. 2 s od sousedního vrcholu.
4) Modely nejsou nezávislí respondenti (varianty jedné rodiny si budou podobné),
   proto je prezentujeme po rodinách a neděláme na nich statistické testy.
5) Srovnání hranic s lidmi (compare_with_humans), tolerance ±1,5 s:
   - Zásah %    = kolik lidských konsenzuálních hranic model trefil,
   - Náhoda %   = kolik by v průměru trefil model, který klikne náhodně se stejným
                  počtem značek (10 000 simulací) – bez toho nejde říct, zda je
                  zásah vysoký, protože víc značek = víc náhodných zásahů,
   - Přesnost % = kolik značek modelu leží u nějaké lidské hranice.
6) Popisky AI se klasifikují podle anglických klíčových slov (EN_CONTEXT_KEYWORDS),
   která odpovídají českým klíčovým slovům u lidí (parse_data.CONTEXT_KEYWORDS).
   Kontextové = interpretace záměru, emocí, vztahu nebo sociální role
   (např. "refuses", "customer", "serve"). Klasifikace je orientační.

VÝSTUPY (output/)
-----------------
ai_chart1_<video>.png              – kde AI modely dělí dané video + značky modelů
ai_chart2_hypothesis2_semantics.png– typ popisků: lidé vs. rodiny AI, po videích (H2)
ai_chart3_human_vs_ai.png          – lidé vs. AI: křivky hranic, jeden řádek = jedno video
ai_vs_human_boundaries.csv         – zásah / náhoda / přesnost pro každý model a video
ai_semantics.csv                   – podíl kontextových popisků pro každý model a video
"""
import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from matplotlib.patches import Patch
from scipy.signal import find_peaks

import parse_data as human

# ---------------------------------------------------------------------------
# 1. Konfigurace a vstupní data z AI modelů
# ---------------------------------------------------------------------------
OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)

plt.rcParams["figure.dpi"] = 150
sns.set_theme(style="whitegrid", context="notebook")
plt.rcParams["axes.grid.axis"] = "y"  # jen vodorovná mřížka, svislé šedé čáry vypnuté

# Názvy videí v RAW_AI_DATA (bez diakritiky, malými písmeny) -> číslo videa
VIDEO_KEYS = {
    "uvareni obedu": 1, "obed": 1,
    "objednavka v kavarne": 2, "kavarna": 2,
    "fotbal": 3,
    "drinky v baru": 4, "bar": 4,
    "trouba": 5,
    "objednavka v cajovne": 6, "cajovna": 6,
    "intimni konverzace": 7,
}

RAW_AI_DATA = """
CHAT GPT (FREE VERSION):
Intimni konverzace: 0.0, "A man and woman sitting at a bar talking", 5.0, "The woman adjusts her hair while listening", 9.5, "The man reaches for his drink", 12.5, "The man lifts his glass and drinks", 16.5, "The man lowers and sets down his glass", 17.5, "The two continue their conversation", 26.0, "The man raises his hand to his face and looks down", 29.0, "The man looks back at the woman and continues talking"
Cajovna: 0, Rinsing a spoon under running water, 9, Washing tea glasses under the tap, 19, Placing prepared glasses and spoons on the counter, 24, Pouring hot water from a kettle into tea glasses, 36, Stirring and preparing the tea, 41, Lifting and checking the brewed tea, 49, Setting tea glasses onto saucers, 57, Arranging tea glasses and saucers for serving, 60, Picking up and presenting the prepared tea
Trouba: 0.0, Looking around the kitchen, 2.8, Reaching for and handling food on the countertop, 5.5, Opening the oven door, 7.0, Reaching into the oven and handling the baking tray, 12.5, Removing a tray of baked food from the oven, 14.5, Setting the tray aside, 15.5, Reaching back into the oven, 17.5, Removing another baking tray, 20.5, Taking the tray out of the oven, 21.5, Returning to the oven and adjusting the food trays, 24.5, Closing the oven door, 25.5, Adjusting the oven controls, 29.5, Moving away from the oven and turning toward the kitchen, 31.0, Looking down toward the floor

CHAT GPT high:
Intimni konverzace: 0.0 "Man and woman talking at a nightclub table", 4.0 "Woman gestures and brushes her hair back", 6.5 "Couple continues talking", 8.0 "Man raises his hand while speaking", 9.0 "Man reaches for his glass", 11.5 "Man lifts his glass", 12.5 "Man drinks while the woman watches", 16.0 "Man lowers his glass", 17.5 "Man places the glass on the table and resumes talking", 25.0 "Man gestures and looks down at the table", 28.0 "Woman reaches toward the man's chest while speaking", 30.5 "Couple continues their conversation"
Trouba: 0.0 "Walking toward the oven", 2.8 "Pressing the oven control button", 4.1 "Picking up and putting on an oven mitt", 6.2 "Opening the oven door", 7.7 "Reaching inside and pulling out the first baking tray", 13.3 "Removing the first tray and placing it on the countertop", 15.3 "Reaching inside and pulling out the second baking tray", 19.3 "Inspecting the food on the second tray", 20.3 "Sliding the second tray back into the oven", 21.7 "Picking up the first baking tray from the countertop", 22.8 "Returning the first tray to the oven", 24.7 "Closing the oven door", 25.8 "Adjusting the oven timer", 29.4 "Removing and putting down the oven mitt", 30.8 "Walking away from the oven"
Cajovna: 0.0 "Positioning tea glasses beneath the tap", 1.6 "Opening the tap and filling the glasses with hot water", 8.5 "Turning off the tap", 9.5 "Rinsing and emptying the tea glasses", 16.5 "Arranging the empty glasses", 17.5 "Collecting teaspoons", 20.0 "Placing teaspoons inside the glasses", 23.8 "Picking up the teapot", 25.0 "Pouring tea into the first glass", 28.5 "Pouring tea into the second glass", 32.2 "Putting the teapot aside", 34.8 "Opening the hot water tap", 36.5 "Adding hot water to the first glass of tea", 41.5 "Adding hot water to the second glass of tea", 44.5 "Closing the tap", 45.7 "Setting the filled glasses on the counter", 47.5 "Picking up both glasses", 50.2 "Placing the tea glasses on saucers", 52.2 "Stepping away from the counter", 57.5 "Placing sugar portions on the saucers", 60.5 "Picking up the tea glasses and saucers", 65.5 "Carrying both servings of tea away"

CHAT GPT instant:
Intimni konverzace: 0.0 "Man and woman talking at a bar", 8.5 "Man looks down and reaches for his drink", 11.5 "Man lifts his glass", 13.0 "Man takes a sip while the woman watches", 16.0 "Man lowers his glass onto the table", 18.5 "Man and woman resume their conversation", 25.0 "Man raises his hand and gestures while speaking", 27.5 "Man lowers his hand and looks down", 29.5 "Man looks back at the woman and continues talking"
Cajovna: 0.00 "Rinsing tea glasses under the dispenser tap", 9.00 "Emptying and arranging the rinsed glasses", 17.00 "Placing teaspoons into the glasses", 23.00 "Picking up the metal teapot", 26.00 "Pouring concentrated tea into the glasses", 33.00 "Setting the teapot aside", 37.00 "Adding hot water to the first glass", 41.00 "Adding hot water to the second glass", 46.00 "Removing the filled tea glasses from the dispenser", 51.00 "Placing the tea glasses onto saucers", 57.00 "Arranging the saucers and preparing the tea for serving", 63.00 "Picking up both servings of tea", 67.00 "Carrying the tea away from the counter"
Trouba: 0.00 "Walking toward the oven", 3.50 "Picking up and putting on an oven mitt", 6.50 "Opening the oven door", 8.00 "Reaching inside the oven", 12.00 "Removing the first muffin tray", 14.50 "Placing the first tray on the countertop", 16.00 "Reaching for the second muffin tray", 18.00 "Removing the second muffin tray", 21.00 "Rotating the second muffin tray", 23.00 "Returning the second tray to the oven", 25.00 "Closing the oven door", 26.00 "Adjusting the oven controls", 29.00 "Removing and putting down the oven mitt", 31.00 "Walking away from the oven"

CHAT GPT medium:
Intimni konverzace: 0.00 "Man and woman talking face-to-face at a bar", 8.00 "Man looks down and reaches for his drink", 10.00 "Man picks up his glass", 12.80 "Man raises the glass to his mouth", 14.00 "Man drinks while the woman watches", 16.40 "Man lowers his glass", 18.00 "Man places the glass back on the bar", 19.20 "Man and woman resume their conversation", 25.00 "Man raises his hand while speaking", 27.20 "Man lowers his hand and looks down", 29.00 "Man gestures toward his chest while talking", 31.00 "Woman responds as the man listens"
Trouba: 0.0 "Approaching the oven", 3.5 "Picking up the oven mitt", 6.5 "Opening the oven door", 8.0 "Pulling out the upper baking tray", 12.5 "Removing the upper baking tray", 15.5 "Pulling out the lower baking tray", 19.5 "Repositioning the lower baking tray", 22.0 "Returning the first baking tray to the oven", 25.0 "Closing the oven door", 26.5 "Adjusting the oven controls", 29.5 "Putting down the oven mitt", 31.0 "Walking away from the oven"
Cajovna: 0.0 "Rinsing tea glasses under the tap", 9.0 "Arranging the rinsed tea glasses", 17.0 "Placing teaspoons into the glasses", 21.0 "Retrieving the kettle", 24.0 "Pouring tea into the glasses", 32.0 "Putting the kettle away", 35.0 "Opening the hot water tap", 37.0 "Adding hot water to the first glass", 42.0 "Adding hot water to the second glass", 46.0 "Gathering the filled tea glasses", 48.0 "Moving the glasses to the serving counter", 51.0 "Placing the tea glasses onto saucers", 55.0 "Retrieving sugar", 59.0 "Placing sugar beside the glasses", 63.0 "Picking up the tea and saucers", 66.0 "Carrying the tea away"

GEMINI 4 HYDROGEN:
Intimni konverzace: 4.0 Man talking to woman, 6.5 Woman adjusting hair and talking, 8.5 Man and woman talking, 12.0 Man reaching for his glass, 16.0 Man drinking from his glass, 18.5 Man putting down his glass, 25.0 Man and woman talking, 28.0 Man gesturing and looking down, 31.0 Woman touching man's chest and talking, 34.5 Man talking to woman
Cajovna: 0 "Rinsing glasses and spoons with hot water", 16 "Placing spoons in the glasses", 23 "Pouring tea concentrate into the glasses", 35 "Topping up the glasses with hot water", 47 "Placing the tea glasses on saucers", 56 "Adding sugar cubes to the saucers", 62 "Picking up and carrying the glasses of tea"
Trouba: 00:00 "Approaching the oven", 00:03 "Putting on an oven mitt", 00:06 "Opening the oven door", 00:08 "Removing the upper baking tray", 00:15 "Checking the lower baking tray", 00:21 "Putting the upper baking tray back into the oven", 00:25 "Closing the oven door", 00:26 "Setting the oven timer", 00:29 "Taking off the oven mitt and walking away"

GEMINI AUTO:
Intimni konverzace: 3.5 Man talking to woman, 6.5 Woman touching face and talking, 9.0 Man gesturing and talking, 11.5 Man reaching for glass, 16.5 Man drinking from glass, 18.0 Man putting glass down, 25.0 Man and woman talking, 28.0 Man looking down, 31.0 Woman touching man's chest and talking, 34.5 Man talking to woman
Cajovna: 0 "Rinsing tea glasses with water", 24 "Pouring tea from a teapot", 36 "Adding hot water from the tap", 51 "Placing glasses on saucers", 58 "Adding sugar to saucers", 63 "Carrying the prepared glasses of tea"
Trouba: 0 "Walking toward the kitchen and oven", 4 "Putting on an oven mitt", 6 "Opening the oven door", 10 "Taking out a baking tray of pastries", 15 "Pulling out an oven rack", 18 "Checking a baking tray of pastries", 21 "Pushing the oven rack back in", 25 "Closing the oven door", 26 "Setting the oven timer", 29 "Turning away and placing the oven mitt on the counter"

GEMINI 4 NEON:
Intimni konverzace: 0 "Man and woman talking", 4 "Woman adjusting her hair", 7 "Man gesturing with his hand", 9 "Man reaching for his glass", 12 "Man drinking from his glass", 17 "Man setting the glass down", 19 "Man and woman talking", 25 "Man looking down", 28 "Woman touching the man's chest", 31 "Man and woman talking"
Cajovna: 0 "Rinsing tea glasses with hot water", 16 "Placing spoons in the glasses", 23 "Pouring tea from the teapot", 36 "Adding hot water to the glasses", 47 "Placing tea glasses onto saucers", 56 "Adding sugar cubes to the saucers", 62 "Carrying the tea to serve"
Trouba: 0 "Walking to the oven", 3 "Putting on an oven mitt", 6 "Opening the oven door", 8 "Removing the top baking tray and placing it on the stove", 15 "Moving the bottom baking tray to the top rack", 22 "Placing the first baking tray on the bottom rack", 25 "Closing the oven door", 26 "Setting the oven timer", 29 "Putting down the oven mitt and walking away"

CLAUDE OPUS 5.5 HIGH:
Intimni konverzace: 0.0 "Couple talking at the bar", 4.0 "Woman touches her hair while talking", 6.0 "Woman gestures while speaking", 8.0 "Man gestures in reply", 9.5 "Man picks up his glass", 11.5 "Man drinks", 16.5 "Man lowers the glass back to the bar", 19.0 "Couple continues talking", 25.5 "Man gestures and reaches toward the glass", 26.5 "Couple leans in close and looks down", 28.0 "Woman speaks to the man", 29.0 "Man gestures toward his chest while talking", 31.0 "Conversation continues", 34.9 "End"
Trouba: 0.0 "Walking into the kitchen", 3.0 "Picking up the oven glove", 6.0 "Opening the oven door", 8.0 "Taking the top tray of buns out of the oven", 15.0 "Pulling out the lower tray and checking the buns", 21.0 "Moving the lower tray up to the top shelf", 22.5 "Putting the first tray back on the lower shelf", 24.5 "Closing the oven door", 26.0 "Setting the oven timer", 29.0 "Putting the oven glove down on the counter", 31.0 "Turning away from the stove"

CLAUDE HAIKU 5.5 HIGH:
Intimni konverzace: 0.0 "Man speaks to woman across the bar", 4.0 "Woman responds, touching her hair", 8.0 "Man gestures while talking", 9.0 "Man reaches for glass", 10.0 "Man lifts glass with both hands", 12.5 "Man drinks", 16.5 "Man lowers glass, hands on bar", 18.0 "Man talks and gestures", 21.5 "Woman speaks", 24.0 "Man gestures toward woman", 26.0 "Man reaches toward glass", 28.0 "Man leans in and talks", 29.5 "Man hand on chest", 31.0 "Conversation continues", 34.0 "Woman turns away"
Cajovna: 0 "Rinsing glasses and spoons under the tap", 11 "Emptying rinse water from glasses", 17 "Arranging glasses and spoons on the counter", 24 "Pouring tea from the pot into glasses", 33 "Moving glasses after pouring", 36 "Topping up glasses with hot water from the tap", 48 "Walking to the serving counter", 57 "Placing paper napkins on saucers", 60 "Lifting tea glasses on saucers", 66 "Carrying tea to a customer"

GROK FAST:
Intimni konverzace: 0 Intense conversation at bar, 4 Woman touches face, 8 Man gestures with hand, 10 Man reaches for glass, 12 Man lifts glass and drinks, 17 Man lowers glass and resumes talking, 25 Man gestures while speaking, 26 Man looks down briefly, 28 Eye contact and conversation continues
Cajovna: 0.00 Filling glass with water from tap, 8.40 Adding spoon and handling glasses, 16.79 Placing spoons in glass, 20.99 Pouring concentrated tea from kettle into glasses, 35.68 Rinsing/diluting tea glasses under running water, 46.18 Placing prepared tea glasses on counter, 50.37 Arranging tea glasses on saucers with spoons, 58.77 Adding sugar packets and finalizing tray, 65.07 Carrying tray of two teas away
Trouba: 0 Kitchen overview, 3 Pointing at oven, 4 Picking up oven mitt, 6 Opening oven door, 8 Reaching into oven, 10 Removing baking tray, 14 Holding tray of food, 17 Adjusting tray inside oven, 19 Inspecting full tray, 22 Returning tray to oven, 25 Closing oven door, 26 Setting oven controls, 30 Placing mitt on counter
"""

FAMILY_COLORS = {"ChatGPT": "#10a37f", "Gemini": "#4285f4", "Claude": "#d97757",
                 "Grok": "#111827", "Jiné": "#6b7280"}
HUMAN_COLOR = "#7c3aed"
TOLERANCE_S = 1.5  # tolerance pro "trefení" lidské hranice
CTX = "Kontextuální / interpretační"
PHYS = "Fyzický / pozorovatelný děj"


def normalize_text(text: str) -> str:
    """Převede text na malá písmena bez diakritiky."""
    return "".join(
        c for c in unicodedata.normalize("NFD", str(text))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def model_family(name: str) -> str:
    n = name.upper()
    for key, fam in [("GPT", "ChatGPT"), ("GEMINI", "Gemini"), ("CLAUDE", "Claude"), ("GROK", "Grok")]:
        if key in n:
            return fam
    return "Jiné"


def slug(video_num: int) -> str:
    return normalize_text(human.VIDEO_NAMES[video_num]).replace(" ", "_")


def _to_seconds(ts: str) -> float:
    if ":" in ts:
        mm, ss = ts.split(":")
        return int(mm) * 60 + float(ss)
    return float(ts)


def parse_ai_data(raw_text: str) -> pd.DataFrame:
    """Rozparsuje textové výstupy AI modelů do tabulky (model, video, čas, popisek)."""
    rows = []
    current_model = None
    pattern = re.compile(r'(?:^|,)\s*(\d+:\d+(?:\.\d+)?|\d+(?:\.\d+)?)\s*,?\s*(?:"([^"]+)"|([^,]+))')

    for line in raw_text.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        head, _, rest = line.partition(":")
        video_num = VIDEO_KEYS.get(normalize_text(head))
        if video_num is None:               # řádek s názvem modelu
            current_model = line.rstrip(":").strip()
            continue
        for ts, quoted, unquoted in pattern.findall(rest):
            desc = (quoted or unquoted).strip()
            t = _to_seconds(ts)
            # 0 = začátek videa, "End" = konec videa -> nejsou to hranice
            if t == 0.0 or desc.lower() in {"end", "konec"}:
                continue
            rows.append({"model": current_model, "video_num": video_num,
                         "video_name": human.VIDEO_NAMES[video_num], "ts_num": t, "label": desc})

    df = pd.DataFrame(rows)
    # Seřadit modely podle rodiny (ChatGPT, Gemini, Claude, Grok, ostatní), pak podle názvu
    fam_order = {f: i for i, f in enumerate(FAMILY_COLORS)}
    df["family"] = df["model"].map(model_family)
    df["_fam"] = df["family"].map(fam_order)
    df = df.sort_values(["_fam", "model", "video_num", "ts_num"], kind="stable").drop(columns="_fam")
    return df.reset_index(drop=True)


# ---------------------------------------------------------------------------
# 2. Hranice: křivka shody AI modelů pro jedno video
# ---------------------------------------------------------------------------
def boundary_curve(df_v: pd.DataFrame, dur: float, sigma: float = 1.0):
    """Křivka = podíl modelů se značkou v okolí; vrcholy nad úrovní náhody."""
    grid = np.linspace(0, dur, 1000)
    models = list(df_v["model"].unique())
    per_model = []
    for m in models:
        pts = df_v.loc[df_v["model"] == m, "ts_num"].values
        per_model.append(np.exp(-0.5 * ((grid[:, None] - pts[None, :]) / sigma) ** 2).max(axis=1))
    density = np.mean(per_model, axis=0)

    counts = [int((df_v["model"] == m).sum()) for m in models]
    thr = human.chance_threshold(counts, dur, grid[::4], sigma)
    min_dist_idx = int(2.0 / (grid[1] - grid[0]))
    peaks, _ = find_peaks(density, height=thr, distance=min_dist_idx)
    return grid, density, grid[peaks], density[peaks], thr


def plot_ai_timestamp_distribution(df_v: pd.DataFrame, curve: tuple, video_num: int):
    """Křivka shody AI modelů + značky jednotlivých modelů pro jedno video."""
    grid, density, peak_times, peak_heights, thr = curve
    models = list(df_v["model"].unique())
    dur = human.VIDEO_DUR[video_num]
    name = human.VIDEO_NAMES[video_num]

    fig, (ax_kde, ax_models) = plt.subplots(
        2, 1, figsize=(13, 4.2 + 0.3 * len(models)), sharex=True,
        gridspec_kw={"height_ratios": [2.2, 0.25 * len(models) + 0.3]})

    ax_kde.plot(grid, density * 100, color="#2a9d8f", lw=2.4)
    ax_kde.fill_between(grid, 0, density * 100, color="#2a9d8f", alpha=0.22)
    ax_kde.axhline(thr * 100, color="gray", ls=":", lw=1)
    ax_kde.text(dur * 0.995, thr * 100 - 2, f"úroveň náhody {thr * 100:.0f} %", ha="right", va="top",
                fontsize=8, color="#4b5563")
    for pt, ph in zip(peak_times, peak_heights):
        ax_kde.axvline(pt, color="#d62728", ls="--", alpha=0.55, lw=1.1)
        ax_kde.plot(pt, ph * 100, "o", color="#d62728", markersize=5.5)
        ax_kde.annotate(f"{pt:.1f}s\n({ph * 100:.0f}%)", (pt, ph * 100), textcoords="offset points",
                        xytext=(0, 6), ha="center", fontsize=8, fontweight="bold", color="#b01e1e")
    ax_kde.set_ylim(0, 118)
    ax_kde.set_ylabel("Modely se značkou v okolí (%)", fontsize=10, fontweight="bold")
    ax_kde.set_title(f"{name} (AI modely, n={len(models)}) — {len(df_v)} značek | "
                     f"{len(peak_times)} konsenzuálních vrcholů",
                     fontsize=11.5, fontweight="bold", loc="left")

    for idx, m in enumerate(reversed(models)):
        sub = df_v[df_v["model"] == m]
        ax_models.hlines(idx, 0, dur, color="#e5e7eb", lw=1, zorder=1)
        ax_models.scatter(sub["ts_num"], np.full(len(sub), idx), color=FAMILY_COLORS[model_family(m)],
                          edgecolors="black", linewidths=0.7, s=60, zorder=3)
    for pt in peak_times:
        ax_models.axvline(pt, color="#d62728", ls="--", alpha=0.3, lw=1)
    ax_models.set_yticks(range(len(models)))
    ax_models.set_yticklabels(list(reversed(models)), fontsize=8.5, fontweight="bold")
    ax_models.set_ylim(-0.6, len(models) - 0.4)
    ax_models.set_xlim(0, dur)
    ax_models.set_xlabel(f"Čas ve videu: {name} (sekundy)", fontsize=11, fontweight="bold")
    fams = list(dict.fromkeys(model_family(m) for m in models))
    ax_models.legend(handles=[Patch(color=FAMILY_COLORS[f], label=f) for f in fams],
                     loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8,
                     title="Rodina modelů", title_fontsize=8)

    fig.suptitle(f"Segmentační hranice AI modelů — {name}", fontsize=14, fontweight="bold")
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / f"ai_chart1_{slug(video_num)}.png", bbox_inches="tight")
    plt.close()


# ---------------------------------------------------------------------------
# 3. Popisky: fyzický vs. kontextuální děj
# ---------------------------------------------------------------------------
# Pouze skutečné sociální, emoční a interpretační významy
# (nikoli neutrální "talking", "listening", "watching").
EN_CONTEXT_KEYWORDS = [
    # 1. Nesouhlas, odmítnutí, odpor, obrana, hádka, spor, utnutí konverzace, popíchnutí
    "refus", "reject", "disagre", "resist", "defend", "justif", "interrupt", "cut off",
    "tease", "teasing", "argu", "talk back", "dispute", "attack", "disbeliev", "doesn't believe",
    # 2. Přesvědčování, naléhání, omluva, vysvětlování, souhlas, návrh, smíření
    "persuad", "convinc", "insist", "apologiz", "explain", "not buying",
    "no means no", "won't let", "agree", "propos", "suggest", "reconcil", "make up",
    # 3. Emoce, vnitřní stavy a vztahová interpretace
    "angry", "upset", "annoy", "doesn't care", "done with", "wants him back",
    "nervous", "awkward", "uncomfort", "flirt", "intim",
    # 4. Sociální role a kontext obsluhy (odpovídá českému "zákazník", "servírovat")
    "customer", "client", "guest", "serve", "serving",
]
# Pozn.: "tease" místo "teas" (to by chytalo i "teaspoon"), "serve/serving"
# místo "serv" (to by chytalo i "observe").


def classify_ai_label(text: str) -> str:
    clean = normalize_text(text)
    return CTX if any(kw in clean for kw in EN_CONTEXT_KEYWORDS) else PHYS


def human_semantics(df_h: pd.DataFrame, video_num: int):
    """Podíl kontextových popisků u lidí (jen videa s pojmenováním)."""
    lab = df_h[(df_h["event_type"] == "naming") & (df_h["video_num"] == video_num)]["label"]
    if lab.empty:
        return None, 0
    return lab.apply(human.classify_label).str.startswith("Kontext").mean() * 100, len(lab)


def plot_semantics_overview(df_ai: pd.DataFrame, df_h: pd.DataFrame, videos: list):
    """Typ popisků: lidé vs. jednotlivé rodiny AI, vedle sebe pro každé video (H2)."""
    fams = list(dict.fromkeys(df_ai["family"]))
    groups = ["Lidé"] + fams
    colors = [HUMAN_COLOR] + [FAMILY_COLORS[f] for f in fams]

    fig, axes = plt.subplots(1, len(videos), figsize=(4.6 * len(videos), 5.4), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, v in zip(axes, videos):
        h_ctx, h_n = human_semantics(df_h, v)
        vals, ns = [h_ctx], [h_n]
        for f in fams:
            sub = df_ai[(df_ai["video_num"] == v) & (df_ai["family"] == f)]
            vals.append(sub["label"].map(classify_ai_label).eq(CTX).mean() * 100 if len(sub) else None)
            ns.append(len(sub))
        x = np.arange(len(groups))
        for i, (val, n) in enumerate(zip(vals, ns)):
            if val is None:
                ax.text(i, 3, "bez dat", ha="center", fontsize=8, color="gray", rotation=90, va="bottom")
                continue
            ax.bar(i, 100 - val, color="#3b82f6", edgecolor=colors[i], linewidth=2.2, width=0.7)
            ax.bar(i, val, bottom=100 - val, color="#ef4444", edgecolor=colors[i], linewidth=2.2, width=0.7)
            if val >= 5:
                ax.text(i, 100 - val / 2, f"{val:.0f}%", ha="center", va="center",
                        color="white", fontweight="bold", fontsize=9)
        ax.set_xticks(x)
        ax.set_xticklabels([f"{g}\n(n={n})" for g, n in zip(groups, ns)], fontsize=8.5)
        for tick, c in zip(ax.get_xticklabels(), colors):
            tick.set_color(c)
            tick.set_fontweight("bold")
        ax.set_ylim(0, 105)
        ax.set_title(human.VIDEO_NAMES[v], fontsize=12, fontweight="bold")
    axes[0].set_ylabel("Podíl popisků (%)")
    fig.legend(handles=[Patch(color="#3b82f6", label=PHYS), Patch(color="#ef4444", label=CTX)],
               loc="lower center", ncol=2, fontsize=9.5, frameon=False, bbox_to_anchor=(0.5, -0.04))
    fig.suptitle("Jak lidé a AI pojmenovávají segmenty (Hypotéza 2)\n"
                 "červená = kontextový / interpretační popisek; číslo = jeho podíl",
                 fontsize=13, fontweight="bold")
    plt.tight_layout(rect=(0, 0.04, 1, 1))
    plt.savefig(OUTPUT_DIR / "ai_chart2_hypothesis2_semantics.png", bbox_inches="tight")
    plt.close()


# ---------------------------------------------------------------------------
# 4. Srovnání hranic s lidmi
# ---------------------------------------------------------------------------
def _matched(a, b, tol):
    """Kolik bodů z a má nějaký bod z b do vzdálenosti tol."""
    if len(a) == 0 or len(b) == 0:
        return 0
    return int((np.abs(np.asarray(a)[:, None] - np.asarray(b)[None, :]) <= tol).any(axis=1).sum())


def compare_with_humans(df_v: pd.DataFrame, human_peaks: np.ndarray, video_dur: float,
                        n_sim: int = 10000) -> pd.DataFrame:
    """Zásah / náhoda / přesnost pro každý model u jednoho videa (viz hlavička souboru)."""
    rng = np.random.default_rng(42)
    rows = []
    for m in df_v["model"].unique():
        pts = df_v.loc[df_v["model"] == m, "ts_num"].values
        hit = _matched(human_peaks, pts, TOLERANCE_S)
        prec = _matched(pts, human_peaks, TOLERANCE_S)
        sims = rng.uniform(0, video_dur, size=(n_sim, len(pts)))
        rand_hits = (np.abs(human_peaks[None, :, None] - sims[:, None, :]) <= TOLERANCE_S).any(axis=2).sum(axis=1)
        rows.append({
            "Video": human.VIDEO_NAMES[int(df_v["video_num"].iloc[0])],
            "Model": m,
            "Rodina": model_family(m),
            "Značek": len(pts),
            "Zásah lidských hranic": f"{hit}/{len(human_peaks)}",
            "Zásah %": round(hit / len(human_peaks) * 100, 1),
            "Náhoda %": round(rand_hits.mean() / len(human_peaks) * 100, 1),
            "Přesnost %": round(prec / len(pts) * 100, 1),
        })
    return pd.DataFrame(rows)


def plot_human_vs_ai(human_kde: dict, ai_curves: dict, n_humans: int, n_models: dict):
    """Lidská vs. AI křivka hranic; jeden řádek = jedno video."""
    videos = list(ai_curves)
    fig, axes = plt.subplots(len(videos), 1, figsize=(14, 3.3 * len(videos)), squeeze=False)
    for ax, v in zip(axes[:, 0], videos):
        h_grid, h_dens, h_peaks, _, _ = human_kde[v]
        a_grid, a_dens, a_peaks, a_heights, _ = ai_curves[v]
        ax.plot(h_grid, h_dens * 100, color=HUMAN_COLOR, lw=2.4, label=f"Lidé (n={n_humans})")
        ax.fill_between(h_grid, 0, h_dens * 100, color=HUMAN_COLOR, alpha=0.15)
        ax.plot(a_grid, a_dens * 100, color="#f59e0b", lw=2.2, ls="--", label="AI modely")
        for pt in h_peaks:
            ax.axvline(pt, color=HUMAN_COLOR, lw=0.9, alpha=0.4)
            ax.text(pt, 104, f"{pt:.1f}s", ha="center", fontsize=7.5, color="#5b21b6", fontweight="bold")
        ax.plot(a_peaks, a_heights * 100, "v", color="#d97706", markersize=7, markeredgecolor="black",
                label="Konsenzuální hranice AI")
        ax.set_xlim(0, human.VIDEO_DUR[v])
        ax.set_ylim(0, 114)
        ax.set_ylabel("Se značkou ±1 s (%)")
        ax.set_title(f"{human.VIDEO_NAMES[v]}  (AI modelů: {n_models[v]}; svislé čáry = lidské konsenzuální hranice)",
                     fontsize=11.5, fontweight="bold", loc="left")
    axes[-1, 0].set_xlabel("Čas ve videu (sekundy)")
    axes[0, 0].legend(loc="upper center", bbox_to_anchor=(0.5, 1.32), ncol=3, fontsize=9, frameon=False)
    fig.suptitle("Kde lidé a AI kladou hranice", fontsize=14, fontweight="bold", y=1.0)
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / "ai_chart3_human_vs_ai.png", bbox_inches="tight")
    plt.close()


# ---------------------------------------------------------------------------
# 5. Spuštění analýzy
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    df_ai = parse_ai_data(RAW_AI_DATA)
    videos = sorted(df_ai["video_num"].unique(), key=lambda v: (v != 7, v))  # konverzace první

    df_h = human.load_and_clean_data(human.DATA_PATH)
    h_kde, _ = human.compute_kde_and_peaks(df_h, sigma=1.0)
    n_humans = len(human.participants_of(df_h))

    print("=== Odpovědi AI podle videa ===")
    print(df_ai.pivot_table(index="model", columns="video_name", values="ts_num", aggfunc="count",
                            sort=False).reindex(df_ai["model"].unique()).fillna(0).astype(int).to_string())

    ai_curves, comps, sem_rows, n_models = {}, [], [], {}
    for v in videos:
        df_v = df_ai[df_ai["video_num"] == v]
        dur = human.VIDEO_DUR[v]
        curve = boundary_curve(df_v, dur)
        ai_curves[v] = curve
        n_models[v] = df_v["model"].nunique()
        plot_ai_timestamp_distribution(df_v, curve, v)
        comps.append(compare_with_humans(df_v, h_kde[v][2], dur))

        for m in df_v["model"].unique():
            labs = df_v.loc[df_v["model"] == m, "label"].map(classify_ai_label)
            sem_rows.append({"Video": human.VIDEO_NAMES[v], "Model": m, "Rodina": model_family(m),
                             "Popisků": len(labs), "Kontextuální %": round(labs.eq(CTX).mean() * 100, 1)})

    plot_semantics_overview(df_ai, df_h, videos)
    plot_human_vs_ai(h_kde, ai_curves, n_humans, n_models)

    comp = pd.concat(comps, ignore_index=True)
    sem = pd.DataFrame(sem_rows)

    print(f"\n=== Hypotéza 2: podíl kontextových / interpretačních popisků ===")
    for v in videos:
        h_ctx, _ = human_semantics(df_h, v)
        ai_v = df_ai[df_ai["video_num"] == v]
        ai_ctx = ai_v["label"].map(classify_ai_label).eq(CTX).mean() * 100
        h_txt = f"{h_ctx:.1f} %" if h_ctx is not None else "bez popisků"
        print(f"{human.VIDEO_NAMES[v]:<22} lidé {h_txt:>11} | AI {ai_ctx:5.1f} %")
        ctx_labels = ai_v.loc[ai_v["label"].map(classify_ai_label).eq(CTX), ["model", "label"]]
        for _, r in ctx_labels.iterrows():
            print(f"    kontextový popisek AI: {r['model']}: \"{r['label']}\"")

    print(f"\n=== Srovnání hranic s lidmi (tolerance ±{TOLERANCE_S} s) ===")
    for v in videos:
        name = human.VIDEO_NAMES[v]
        print(f"\n{name} – lidské hranice: " + ", ".join(f"{p:.1f}s" for p in h_kde[v][2])
              + f" | hranice AI: " + ", ".join(f"{p:.1f}s" for p in ai_curves[v][2]))
        c = comp[comp["Video"] == name]
        print(c.drop(columns="Video").to_string(index=False))
        print(f"  průměr: zásah {c['Zásah %'].mean():.0f} % vs. náhoda {c['Náhoda %'].mean():.0f} %, "
              f"přesnost {c['Přesnost %'].mean():.0f} %")
    print("\nZásah % = kolik lidských hranic model trefil; Náhoda % = kolik by trefil náhodně klikající model; "
          "Přesnost % = kolik značek modelu leží u lidské hranice")

    comp.to_csv(OUTPUT_DIR / "ai_vs_human_boundaries.csv", index=False, encoding="utf-8-sig")
    sem.to_csv(OUTPUT_DIR / "ai_semantics.csv", index=False, encoding="utf-8-sig")
    print(f"\nGrafy uloženy do složky: {OUTPUT_DIR.resolve()}")