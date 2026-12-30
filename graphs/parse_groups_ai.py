"""
KSY – rozdíly mezi lidmi, variantami AI a prompty (Python 3.10+)
================================================================
Instalace:
    python -m pip install numpy "pandas>=2.1" openpyxl scipy matplotlib seaborn
Spuštění ve složce se soubory KSY_data.xlsx a volitelně text_AI.json:
    python parse_groups_ai_v4.py
    python parse_groups_ai_v4.py --data "KSY_data(1).xlsx" --json text_AI.json
    python parse_groups_ai_v4.py --light "Gemini Flash" --deep "Gemini Pro"

Vstup AI jako v parse_AI.py: model → podmínka → video → text s časy a popisky.
Light = instant/low, Deep = high. Medium ponecháváme samostatně.
Párujeme jen stejný základní název včetně verze po odebrání stupně.
Pro vlastní přiřazení zadejte
přesný název pomocí --light nebo --deep (lze opakovat). Nezařazené modely
zůstanou v analýze promptů. Původní skripty nejsou potřeba.

Výstup: PNG a CSV v output/skupiny_v4. Každý běh přepíše stejnojmenné soubory.
01: počet značek za minutu a časová shoda s ostatními (2s intervaly).
02: počty značek po videích a průzkumné rozdělení podle četnosti.
03: kvalita a stabilita rozdělení na 2 až 4 skupiny.
04: Light a Deep při stejné řadě a verzi, videu a promptu.
05: prompty u stejných kombinací modelu a videa.
06: tři stupně po řadách modelů, pouze úplné trojice.
07: průměrná shoda modelů s lidmi a přehled po videích (PNG a CSV).
08: časové osy High pro každé video a prompt ve složce 08_casove_osy.
09: průměrná shoda Light, Medium a High po modelových řadách.
F1 = 2 × počet jedinečných shod / (počet značek AI + počet lidských vrcholů).
Vrchol je lokální maximum Gaussovy křivky (sigma 1 s) nad 95. percentilem
náhodného značení, odstup alespoň 2 s. Shodu počítáme do ±1,5 s.
Kontext je orientační podíl značek s anglickým klíčovým slovem.
Jednotkou porovnání je kombinace podmínek. Nejde o nezávislé replikace.
Všechny výsledky jsou popisné, grafy nevyjadřují kauzální účinky.

Záznamy bez platného času vynecháváme. Pokud člověk u videa nemá žádný
platný čas, nelze rozlišit neúčast a nulový počet značek. Do porovnání
profilů proto vstupují jen lidé s daty u všech sedmi videí. Wardova metoda
pracuje s počty standardizovanými zvlášť pro každé video. Každé rozdělení
je vynucené. Ani stabilní dělení nevylučuje plynulé rozdíly mezi lidmi.
"""
import argparse
import json
import re
import unicodedata
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from scipy.signal import find_peaks
from scipy.cluster.hierarchy import linkage, cut_tree
from scipy.spatial.distance import cdist


def adjusted_rand_score(first, second):
    """Upravený Randův index počítaný z počtů dvojic ve skupinách."""
    table = pd.crosstab(np.asarray(first), np.asarray(second)).to_numpy()

    def pairs(counts):
        return int(np.sum(counts * (counts - 1) // 2))

    total = pairs(table.sum())
    same = pairs(table)
    a, b = pairs(table.sum(axis=0)), pairs(table.sum(axis=1))
    denominator = (a + b) * total - 2 * a * b
    if denominator == 0:
        return 1.0
    return 2 * (same * total - a * b) / denominator


def silhouette_score(x, labels):
    """Průměrná silueta pro euklidovskou vzdálenost, singleton má skóre 0."""
    labels = np.asarray(labels)
    distances = cdist(x, x, metric="euclidean")
    groups = [labels == key for key in np.unique(labels)]
    scores = np.zeros(len(labels))
    for group in groups:
        size = group.sum()
        if size == 1:
            continue
        rows = distances[group]
        within = rows[:, group].sum(axis=1) / (size - 1)
        nearest = np.min([rows[:, other].mean(axis=1)
                          for other in groups if other is not group], axis=0)
        scale = np.maximum(within, nearest)
        scores[group] = np.divide(nearest - within, scale,
                                  out=np.zeros_like(scale), where=scale > 0)
    return float(scores.mean())



ROOT = Path(__file__).resolve().parent
BLUE, ORANGE, PURPLE, INK = "#2563eb", "#ea580c", "#7c3aed", "#17243b"
SHORT = ["Oběd", "Kavárna", "Fotbal", "Bar", "Trouba", "Čajovna", "Konverzace"]
sns.set_theme(style="whitegrid", context="notebook")
plt.rcParams.update({"axes.grid.axis":"y","figure.dpi":150})
RED = "#d62728"
GRAY = "#6b7280"
MODEL_COLORS = {"CHAT GPT 6.2 sol": BLUE, "CLAUDE OPUS 5.6": ORANGE,
                "CLAUDE HAIKU 5.5": "#334155"}

CUTOFF = pd.Timestamp("2026-11-19 23:36:17")
VIDEO_DUR = {1: 66.99, 2: 81.69, 3: 34.54, 4: 26.67, 5: 32.21, 6: 75.56, 7: 34.92}

VIDEO_NAMES = {
    1: "Uvaření obědu",
    2: "Objednávka v kavárně",
    3: "Fotbal",
    4: "Drinky v baru",
    5: "Trouba",
    6: "Objednávka v čajovně",
    7: "Intimní konverzace",
}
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



def consensus(df, v, curves):
    """Stejný práh a vyhlazení jako v parse_data, jen pro pozorované osoby."""
    times = [s.to_numpy() for _, s in df[df.video_num == v].groupby("participant").ts_num]
    grid = np.linspace(0, VIDEO_DUR[v], 1000)
    density = np.mean([np.exp(-.5 * (grid[:, None] - t)**2).max(axis=1)
                       for t in times], axis=0)
    limit = chance_threshold(list(map(len, times)), VIDEO_DUR[v], grid[::4])
    peaks, _ = find_peaks(density, height=limit, distance=int(2 / grid[1]))
    curves[v] = (grid, density*100, limit*100, times)
    return grid[peaks]


def chart(title, subtitle, size=(12, 6.75)):
    fig = plt.figure(figsize=size)
    fig.suptitle(title,fontsize=14,weight="bold",y=.975)
    fig.text(.5,.90,subtitle,fontsize=10.5,ha="center",color="#374151")
    return fig


def save(fig,out,name,note):
    fig.text(.5,.025,note,fontsize=9.5,ha="center",color="#4b5563")
    fig.savefig(out/(name+".png"),bbox_inches="tight",pad_inches=.16,facecolor="white")
    plt.close(fig)


def csv(table, out, name):
    table.to_csv(out / (name + ".csv"), index=False, encoding="utf-8-sig",
                 sep=";", decimal=",", float_format="%.5f")


def agreement(df):
    rows = []
    for v, sub in df.groupby("video_num"):
        bins = pd.crosstab(sub.participant, (sub.ts_num // 2).astype(int))
        x = bins.reindex(columns=range(int(np.ceil(VIDEO_DUR[v]/2))), fill_value=0)
        x = (x.to_numpy() > 0).astype(float)
        for p, marks in zip(bins.index, x):
            others = x.sum(axis=0) - marks
            r = np.corrcoef(marks, others)[0, 1] if marks.std() and others.std() else np.nan
            rows.append((p, v, r))
    return pd.DataFrame(rows, columns=["osoba", "video", "r"])


def human_analysis(df, out):
    counts = df.groupby(["participant", "video_num"]).size().unstack().reindex(columns=range(1,8))
    counts.index = [f"R{i:02}" for i in range(1, len(counts)+1)]
    corr = agreement(df)
    corr.osoba = corr.osoba.map(dict(zip(sorted(df.participant.unique()), counts.index)))
    csv(corr, out, "shoda")
    minutes = counts.notna().astype(float).dot(pd.Series(VIDEO_DUR)) / 60
    rate = counts.sum(axis=1) / minutes
    avg = corr.groupby("osoba").r.mean().reindex(counts.index)
    full = counts.dropna()
    print("Počet osob:", len(counts), "Se všemi videi:", len(full))
    print("Značky/min a shoda:", pd.concat([rate, avg],axis=1).describe())
    fig = chart("Jak často lidé značili a jak se shodovali v čase?",
                f"Každý bod představuje jednoho z {len(counts)} respondentů. Přerušované čáry ukazují mediány.")
    ax = fig.add_axes([.11,.20,.84,.60])
    ax.axhline(avg.median(), ls="--", color="#94a3b8")
    ax.axvline(rate.median(), ls="--", color="#94a3b8")
    ax.scatter(rate, avg, s=45, c=BLUE, edgecolor="black", linewidth=.5, alpha=.85, zorder=3)
    for i in set([rate.idxmin(), rate.idxmax(), avg.idxmax(), avg.idxmin()]):
        ax.annotate(i, (rate[i], avg[i]), xytext=(8, 4), textcoords="offset points")
    ax.margins(.12,.15)
    ax.set(xlabel="Počet značek za minutu sledovaného videa", ylabel="Průměrná shoda s ostatními (r)")
    sns.despine(ax=ax,left=True)
    save(fig,out,"01_lide","Shoda je průměr korelací za videa. V každém 2s intervalu porovnáváme značku člověka s podílem ostatních, kteří značili.")

    if len(full)<5:
        raise ValueError("Pro rozdělení na 2 až 4 skupiny chybí dostatek úplných profilů.")
    z = ((full-full.mean())/full.std(ddof=0)).fillna(0)
    def split(x,k):
        return cut_tree(linkage(x, method="ward"), n_clusters=k).ravel()
    checks = []
    for k in (2,3,4):
        labels = split(z,k)
        ari = [adjusted_rand_score(labels, split(z.drop(columns=v), k)) for v in z]
        checks.append([k,silhouette_score(z,labels),np.mean(ari),*ari])
    scores = pd.DataFrame(checks,columns=["k","silueta","ARI_prumer",*["bez_"+s for s in SHORT]])
    csv(scores,out,"stabilita")
    print(scores.round(3).to_string(index=False))
    labels = pd.Series(split(z,2),index=z.index)
    groups = labels.map(dict(zip(rate.groupby(labels).mean().sort_values().index, ["A","B"])))
    ids = rate.loc[full.index].sort_values().sort_index(key=lambda idx: groups.loc[idx],kind="stable").index
    n = (groups=="A").sum()
    print(rate.groupby(groups).agg(["size","mean","min","max"]))
    table = counts.set_axis(SHORT,axis=1).assign(znacek_min=rate,shoda=avg,skupina=groups)
    csv(table.rename_axis("osoba").reset_index(),out,"lide")
    fig = chart("Jak by vypadalo rozdělení na dvě skupiny?",
                f"A a B jsou vytvořené podle četnosti značek. Čísla udávají počet značek, barva odchylku od průměru videa.",
                (12,9.5))
    ax = fig.add_axes([.12,.11,.69,.72])
    cb = fig.add_axes([.85,.32,.017,.32])
    sns.heatmap(z.loc[ids], annot=full.loc[ids].astype(int).values,fmt="d",
                cmap=sns.blend_palette([BLUE,"#ffffff",ORANGE],as_cmap=True),center=0,vmin=-2.5,vmax=2.5,
                linewidths=.6,xticklabels=SHORT,yticklabels=[groups[i]+"   "+i for i in ids],
                cbar_ax=cb,cbar_kws={"label":"Odchylka (směrodatné odchylky)", "extend":"both"},ax=ax)
    ax.set(xlabel="",ylabel="")
    ax.tick_params(axis="both",labelrotation=0,labelsize=10,length=0,pad=6)
    ax.axhline(n,color=INK,lw=2)
    save(fig,out,"02_profily",f"Úplné záznamy má {len(full)} z {len(counts)} lidí. Wardova metoda rozdělí i plynulou škálu na dvě části. Přirozené skupiny tím nepotvrzuje.")
    fig = chart("Jak přesvědčivé je rozdělení respondentů?",
                "Vlevo je oddělenost skupin, vpravo stálost zařazení při vynechání jednoho videa.")
    ax = fig.add_axes([.09,.22,.33,.51])
    ax.bar(scores.k,scores.silueta,width=.55,color=BLUE,alpha=.8,edgecolor="black")
    ax.set(xticks=[2,3,4],xlabel="Počet skupin",ylim=(min(0,scores.silueta.min()-.08),1.05))
    ax.set_title("Průměrná silueta",pad=16,weight="bold")
    for k,y in zip(scores.k,scores.silueta):
        ax.text(k,y+.03,f"{y:.2f}".replace(".",","),ha="center",weight="bold")
    sns.despine(ax=ax,left=True)
    ax = fig.add_axes([.60,.22,.34,.51])
    matrix = scores.iloc[:,3:].T.to_numpy()
    sns.heatmap(matrix,annot=np.array([[f"{x:.2f}".replace(".",",") for x in row] for row in matrix]),
                fmt="",xticklabels=scores.k,yticklabels=SHORT,cmap=sns.blend_palette([ORANGE,"white",BLUE],as_cmap=True),center=0,
                vmin=-1,vmax=1,cbar=False,linewidths=1,ax=ax)
    ax.set_title("Shoda po vynechání videa (ARI)",pad=16,weight="bold")
    ax.set_xlabel("Počet skupin")
    ax.tick_params(labelrotation=0)
    save(fig,out,"03_stabilita","Silueta blízko 1 značí dobře oddělené skupiny. ARI = 1 znamená stejné rozdělení, ARI kolem 0 odpovídá náhodné shodě.")


# Slovník, rodiny a klíčová slova z parse_AI.py.
VIDEO_KEYS = {
    "uvareni obedu": 1, "obed": 1,
    "objednavka v kavarne": 2, "kavarna": 2,
    "fotbal": 3,
    "drinky v baru": 4, "bar": 4,
    "trouba": 5,
    "objednavka v cajovne": 6, "cajovna": 6,
    "intimni konverzace": 7,
}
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

METRICS = ["znacek_min","F1_pct","kontext_pct"]
TITLES = ["Značky za minutu","Shoda s lidmi (F1 v %)","Kontextové popisky (%)"]


def parse_marks(answer, v):
    """Časy v sekundách nebo mm:ss. Text může být v uvozovkách."""
    marks = []
    # Dělíme jen před časem, aby se neztratily čárky uvnitř popisků.
    for item in re.split(r"[,\n]\s*(?=\d)", answer.strip()):
        match = re.fullmatch(r'(\d+:\d+(?:\.\d+)?|\d+(?:\.\d+)?)s?\s*[:,]?\s*(.+)',item,re.S)
        if not match:
            raise ValueError(f"Nelze přečíst značku: {item}")
        stamp, desc = match.groups()
        t = sum(float(x)*60**i for i,x in enumerate(reversed(stamp.split(":"))))
        label = normalize_text(desc.strip().strip('", '))
        if t==0 or label in ("end","konec","end of video","end of the video"):
            continue
        if t>VIDEO_DUR[v]:
            print(f"Mimo délku videa {v}, vynechávám čas {t}.")
            continue
        marks.append((t,any(word in label for word in EN_CONTEXT_KEYWORDS)))
    return sorted(marks)


def hit_count(marks, peaks):
    """Každá značka i vrchol se smí spárovat jen jednou, tolerance ±1,5 s."""
    i = hits = 0
    for t,_ in marks:
        while i<len(peaks) and peaks[i]<t-1.5:
            i += 1
        if i<len(peaks) and peaks[i]<=t+1.5:
            hits += 1
            i += 1
    return hits


def f1(marks, peaks):
    if not len(peaks):
        return np.nan
    return 200*hit_count(marks,peaks)/(len(marks)+len(peaks))


def level(name,args):
    if name in args.light:
        return "Light"
    if name in args.deep:
        return "Deep"
    tags = re.findall(r"\b(light|deep|instant|low|medium|high)\b",name.lower())
    return {"instant":"Light","low":"Light","light":"Light","medium":"Medium",
            "deep":"Deep","high":"Deep"}.get(tags[-1] if tags else "", "Nezařazeno")


def series_name(name):
    base = re.sub(r"\b(light|deep|instant|low|medium|high)\b","",name,flags=re.I)
    return " ".join(base.strip(" -()").split())


def model_overview(ai, out):
    """Průměr F1 s rovnou váhou všech 36 kombinací v každé řadě."""
    prompts = ["NO KONTEXT EXAMPLE", "NO EXAMPLE", "KONTEXT EXAMPLE", "EXAMPLE OF BOTH"]
    levels = ["Light", "Medium", "Deep"]
    videos = ["Konverzace", "Trouba", "Čajovna"]
    grid = pd.MultiIndex.from_product([videos, prompts, levels], names=["video","prompt","typ"])
    wide = (ai.groupby(["rada","video","prompt","typ"]).F1_pct.mean()
            .unstack(["video","prompt","typ"]).reindex(columns=grid).dropna())
    if wide.empty:
        print("07: Žádná řada nemá všech 36 kombinací.")
        return
    results = wide.T.groupby(level="video").mean().T[videos]
    results.insert(0,"F1_pct",wide.mean(axis=1))
    results = results.sort_values("F1_pct",ascending=False)
    csv(results.reset_index(),out,"07_shoda_modelu")
    fig = chart("Segmentační shoda modelů s lidmi",
                "Každá řada zahrnuje 3 videa, 4 prompty a 3 úrovně přemýšlení. Hranice párujeme s tolerancí ±1,5 s.",
                (14,5.9))
    left = fig.add_axes([.065,.205,.35,.58])
    right = fig.add_axes([.505,.205,.47,.58])
    x = np.arange(len(results))
    names = [display_name(k) for k in results.index]
    left.bar(x,results.F1_pct,width=.56,alpha=.8,edgecolor="black",
             color=[MODEL_COLORS.get(k,BLUE) for k in results.index])
    for i,k in enumerate(results.index):
        vals = wide.loc[k].values
        left.scatter(i+np.random.default_rng(i).uniform(-.14,.14,len(vals)),vals,
                     s=14,alpha=.5,color="#111827",zorder=3)
        left.text(i,105,percent_label(results.loc[k,"F1_pct"]),ha="center",weight="bold",fontsize=10)
    for i,v in enumerate(videos):
        bars = right.bar(x+(i-1)*.27,results[v],width=.25,edgecolor="black",alpha=.85,
                         color=[BLUE,ORANGE,"#475569"][i],label=v)
        right.bar_label(bars,labels=[percent_label(t).split()[0] for t in results[v]],
                        padding=4,fontsize=9,weight="bold")
    right.legend(loc="upper center",ncol=3,fontsize=9,frameon=False)
    for ax,title in [(left,"Průměr za všechna videa"),(right,"Shoda podle jednotlivých videí")]:
        ax.set_title(title,fontsize=12,weight="bold",pad=10)
        ax.set_xticks(x,names,rotation=12,ha="right",fontsize=10)
        ax.set(ylabel="Shoda s lidmi (F1 v %)",ylim=(0,114),yticks=range(0,101,20))
        sns.despine(ax=ax,left=True)
    save(fig,out,"07_shoda_modelu","Vlevo představuje každý bod jednu odpověď modelu. Vpravo každý sloupec shrnuje 12 odpovědí na stejné video.")


def display_name(name):
    return {"CHAT GPT 6.2 sol":"ChatGPT 6.2", "CLAUDE OPUS 5.6":"Claude Opus 5.6",
            "CLAUDE HAIKU 5.5":"Claude Haiku 5.5"}.get(name,name)


def percent_label(value):
    return f"{value:.1f} %".replace(".",",") if np.isfinite(value) else "–"


def timeline_charts(records, reference, curves, out):
    """Lidská křivka a značky modelů sdílejí časovou osu."""
    target = out/"08_casove_osy"
    target.mkdir(exist_ok=True)
    rows = []
    for (v,prompt),models in sorted(records.items()):
        peaks = reference[v]
        grid,density,threshold,times = curves[v]
        n = len(models)
        fig = chart(f"{VIDEO_NAMES[v]} — segmentační hranice lidí a AI",
                    f"High   •   {prompt}   •   {len(times)} respondentů   •   {len(peaks)} konsenzuálních hranic",
                    (14,5.6+.5*n))
        top = fig.add_axes([.158,.54,.79,.27])
        ax = fig.add_axes([.158,.165,.79,.335],sharex=top)
        c = BLUE if v in [1,2,5,6] else ORANGE
        top.plot(grid,density,color=c,lw=2.2)
        top.fill_between(grid,0,density,color=c,alpha=.22)
        top.axhline(threshold,color=GRAY,lw=1.2,ls=":")
        top.text(1.006,threshold,f"{threshold:.0f} %",transform=top.get_yaxis_transform(),
                 va="center",fontsize=9,color=GRAY)
        stamps = np.concatenate(times)
        top.scatter(stamps,np.random.default_rng(v).uniform(-15,-3,len(stamps)),s=14,
                    marker="|",linewidths=1.4,color="#2c3e50",alpha=.45)
        top.set(ylim=(-18,117),yticks=[0,25,50,75,100],ylabel="Respondenti (%)")
        top.axhline(0,color="gray",lw=.8)
        top.tick_params(labelbottom=False)
        top.set_title("Shoda lidí v čase",loc="left",weight="bold",fontsize=11)
        top.set_title("STRUKTUROVANÉ" if c==BLUE else "MÉNĚ STRUKTUROVANÉ",
                      loc="right",weight="bold",color=c,fontsize=9)
        for t in peaks:
            y = np.interp(t,grid,density)
            top.axvline(t,ls="--",color=RED,alpha=.45,lw=1)
            top.plot(t,y,"o",color=RED,ms=5)
            top.annotate(f"{t:.1f} s".replace(".",","),(t,y),xytext=(0,6),textcoords="offset points",
                         ha="center",fontsize=8.5,weight="bold",color="#b01e1e")
            ax.axvspan(t-1.5,t+1.5,color="#94a3b8",alpha=.15,lw=0)
            ax.axvline(t,ls="--",color=RED,alpha=.45,lw=1)
        labels = []
        for i,(name,marks) in enumerate(models):
            base = series_name(name)
            hits = hit_count(marks,peaks)
            score = f1(marks,peaks)
            labels.append(display_name(base)+f"\n{len(marks)} značek  ·  {hits}/{len(peaks)} zásahů")
            ax.vlines([t for t,_ in marks],i-.25,i+.25,color=MODEL_COLORS.get(base,BLUE),lw=2.5)
            ax.text(1.009,i,percent_label(score),transform=ax.get_yaxis_transform(),va="center",fontsize=10,weight="bold")
            rows.append([SHORT[v-1],prompt,name,len(peaks),len(marks),hits,score])
        ax.text(1.009,1.01,"F1",transform=ax.transAxes,weight="bold",fontsize=10)
        ax.set(xlim=(0,VIDEO_DUR[v]),ylim=(n-.5,-.5),yticks=range(n))
        ax.set_yticklabels(labels,fontsize=9.5)
        ax.set_xlabel("Čas ve videu (sekundy)",weight="bold",fontsize=11)
        for line in (top,ax):
            sns.despine(ax=line,left=True)
        slug = re.sub(r"[^a-z0-9]+","_",normalize_text(prompt)).strip("_")
        save(fig,target,f"08_{normalize_text(SHORT[v-1])}_{slug}",
             "Tečkovaná čára ukazuje práh náhody. Červené čáry vyznačují lidské hranice, šedá pásma toleranci ±1,5 s. Každou hranici párujeme jen jednou.")
    if rows:
        csv(pd.DataFrame(rows,columns=["video","prompt","model","hranice_lidi","znacky_AI","zasahy","F1_pct"]),out,"08_casove_osy")


def level_chart(means,blocks,out):
    data = means["F1_pct"][["Light","Medium","Deep"]]
    fig = chart("Shoda modelů s lidmi podle úrovně přemýšlení",
                "Sloupce ukazují průměrné F1. Každý bod představuje jednu kombinaci videa a promptu.",(12,5.8))
    ax = fig.add_axes([.08,.17,.89,.59])
    x = np.arange(len(data))
    rng = np.random.default_rng(42)
    for j,(key,label,c) in enumerate(zip(data.columns,["Light","Medium","High"],[BLUE,"#94a3b8",ORANGE])):
        pos = x+(j-1)*.265
        ax.bar(pos,data[key],width=.24,color=c,edgecolor="black",alpha=.8,label=label)
        for i,name in enumerate(data.index):
            vals = blocks.loc[name,"F1_pct"][key].to_numpy()
            ax.scatter(pos[i]+rng.uniform(-.07,.07,len(vals)),vals,color="#111827",s=15,alpha=.6,zorder=3)
            ax.text(pos[i],105,percent_label(data.loc[name,key]),ha="center",weight="bold",fontsize=10)
    for i in x[1:]:
        ax.axvline(i-.5,color=GRAY,lw=1,ls="--")
    ax.set_xticks(x,[display_name(k) for k in data.index])
    ax.set(ylabel="Shoda s lidmi (F1 v %)",ylim=(0,114),yticks=range(0,101,20))
    ax.legend(loc="lower center",bbox_to_anchor=(.5,1.01),ncol=3,frameon=False,fontsize=10)
    sns.despine(ax=ax,left=True)
    save(fig,out,"09_nastaveni_modelu","Light odpovídá Instant u ChatGPT a Low u Claude. High odpovídá označení Deep v ostatních grafech. Tolerance je ±1,5 s.")


def by_series(ai, out):
    levels = ["Light","Medium","Deep"]
    keys = ["rada","video","prompt"]
    valid = ai[ai.typ.isin(levels)]
    if not set(levels).issubset(valid.typ):
        return
    blocks = valid.groupby(keys+["typ"])[METRICS].mean().unstack().dropna()
    if blocks.empty:
        return
    means = blocks.groupby(level="rada").mean()
    level_chart(means,blocks,out)
    result = means.stack(level="typ",future_stack=True).reset_index()
    result["n"] = result.rada.map(blocks.groupby(level="rada").size())
    csv(result,out,"06_rady")
    fig = chart("Jak se liší tři nastavení každého modelu?",
                "Každá čára ukazuje průměr za stejné kombinace videa a promptu. Zahrnuty jsou jen úplné trojice.")
    for j,key in enumerate(METRICS):
        ax = fig.add_axes([.065+j*.317,.29,.26,.43])
        for i,(name,row) in enumerate(means[key][levels].iterrows()):
            ax.plot(levels,row.values,marker="o",ms=7,lw=2.2,markeredgecolor="black",markeredgewidth=.5,color=MODEL_COLORS.get(name,BLUE),
                    label=f"{display_name(name)}  (n = {len(blocks.loc[name])})")
        ax.set_title(TITLES[j],pad=14,weight="bold",fontsize=13)
        ax.set_ylim(bottom=0,top=max(1,means[key].max().max()*1.16))
        ax.margins(x=.16)
        sns.despine(ax=ax,left=True)
    fig.legend(*ax.get_legend_handles_labels(),loc="lower center",bbox_to_anchor=(.5,.095),
               ncol=3,frameon=False,fontsize=10)
    save(fig,out,"06_rady","Light = Instant nebo Low, Deep = High. F1 měří shodu s lidskými hranicemi v toleranci ±1,5 s. Kontext je odhad podle klíčových slov.")


def paired(data, keys, category, levels, out, stem, title, subtitle):
    """Průměr přes varianty uvnitř buňky, pak stejná váha pro každý úplný blok."""
    if len(levels)<2 or data.empty:
        print(stem, "– chybějí porovnatelné podmínky.")
        return
    fig = chart(title,subtitle,(14,6))
    tables = []
    for j,metric in enumerate(METRICS):
        wide = data.groupby(keys+[category])[metric].mean().unstack().reindex(columns=levels).dropna()
        ax = fig.add_axes([.06+.318*j,.27,.273,.47])
        ax.set_title(TITLES[j]+f"\n(n = {len(wide)})",weight="bold",fontsize=13)
        if wide.empty:
            ax.text(.5,.5,"Bez úplných dvojic či sad",ha="center",transform=ax.transAxes,fontsize=10)
            ax.set_axis_off()
            continue
        tables.append(wide.assign(metrika=metric).reset_index())
        x = np.arange(len(levels))
        ax.plot(x,wide.values.T,color="#94a3b8",alpha=.45,lw=1.1)
        for pos in x:
            ax.scatter(np.full(len(wide),pos),wide.iloc[:,pos],s=22,color=BLUE if pos==0 else ORANGE if pos==len(x)-1 else "#64748b",
                       edgecolors="black",linewidths=.4,alpha=.65,zorder=2)
        means = wide.mean().values
        ax.plot(x,means,lw=3,marker="o",ms=9,color=[BLUE,"#334155",ORANGE][j],markeredgecolor="black",markeredgewidth=.5)
        for pos,val in enumerate(means):
            ax.annotate(f"{val:.1f}".replace(".",","),(pos,val),xytext=(0,10),
                        textcoords="offset points",ha="center",weight="bold",
                        bbox=dict(facecolor="white",alpha=.85,edgecolor="none",pad=1))
        ax.set_ylim(0,115 if j==1 else max(1,wide.max().max()*1.25))
        ax.set_xlim(-.25,len(levels)-.75)
        ax.set_xticks(x,[{"NO KONTEXT EXAMPLE":"Příklad bez\nkontextu","NO EXAMPLE":"Bez příkladu","KONTEXT EXAMPLE":"Kontextový\npříklad","EXAMPLE OF BOTH":"Oba typy\npříkladů"}.get(s,s) for s in levels],
                      fontsize=9,rotation=25 if len(levels)>2 else 0,ha="right" if len(levels)>2 else "center")
        sns.despine(ax=ax,left=True)
    if tables:
        csv(pd.concat(tables,ignore_index=True),out,stem)
        save(fig,out,stem,"Šedě jsou úplné sady, barevně jejich průměry. F1 používá toleranci ±1,5 s. Kontext odhadujeme podle anglických klíčových slov.")
    else:
        plt.close(fig)
        print(stem, "– žádné úplné sady.")


def ai_analysis(df,path,args,out):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if set(args.light)&set(args.deep) or (set(args.light+args.deep)-set(data)):
        raise ValueError("Zkontrolujte názvy a přiřazení modelů: "+str(list(data)))
    rows, reference, timelines, curves = [], {}, {}, {}
    for model,modes in data.items():
        group = level(model,args)
        print(model,group)
        for prompt,videos in modes.items():
            for video,answer in videos.items():
                if not answer or not answer.strip():
                    continue
                v = VIDEO_KEYS.get(normalize_text(video))
                if not v:
                    raise ValueError("Neznámé video: "+video)
                if v not in reference:
                    reference[v] = consensus(df,v,curves)
                marks = parse_marks(answer,v)
                if group == "Deep":
                    timelines.setdefault((v,prompt),[]).append((model,marks))
                context = 100*np.mean([flag for _,flag in marks]) if marks else np.nan
                rows.append([model,model_family(model),group,prompt,SHORT[v-1],len(marks),
                             60*len(marks)/VIDEO_DUR[v],f1(marks,reference[v]),context])
    if not rows:
        raise ValueError("JSON neobsahuje odpovědi.")
    ai = pd.DataFrame(rows,columns=["model","rodina","typ","prompt","video","znacek",*METRICS])
    ai["rada"] = ai.model.map(series_name)
    csv(ai,out,"ai_detail")
    timeline_charts(timelines,reference,curves,out)
    by_series(ai,out)
    model_overview(ai,out)
    known = ai[(ai.rodina!="Jiné") & (ai.typ!="Nezařazeno")]
    paired(known,["rada","video","prompt"],"typ",["Light","Deep"],out,"04_light_deep",
           "Liší se Light a Deep při stejném zadání?",
           "Light = Instant nebo Low, Deep = High. U každé dvojice se shoduje řada a verze modelu, video i prompt.")
    paired(ai,["model","video"],"prompt",list(ai.prompt.unique()),out,"05_prompty",
           "Jak se odpovědi liší podle promptu?",
           "V každé sadě odpovídal stejný model ke stejnému videu na všechny zobrazené prompty.")


def locate(stem,suffix):
    for folder in dict.fromkeys([Path.cwd(),ROOT,ROOT/"upload"]):
        default = folder/(stem+suffix)
        if default.is_file():
            return default
        matches = list(folder.glob(stem+"*"+suffix))
        if len(matches)==1:
            return matches[0]
        if len(matches)>1:
            raise ValueError(f"Více souborů {stem}. Zadejte cestu přes --data nebo --json.")
    return None


def main():
    parser = argparse.ArgumentParser(description="KSY – rozdíly mezi lidmi, modely a prompty")
    parser.add_argument("--data",type=Path,help="Excel nebo CSV se značkami lidí")
    parser.add_argument("--json",type=Path,help="Odpovědi modelů ve formátu parse_AI.py")
    parser.add_argument("--light",action="append",default=[],help="Přesný název lehčí varianty")
    parser.add_argument("--deep",action="append",default=[],help="Přesný název hlubší varianty")
    parser.add_argument("--out",type=Path,default=Path("output/skupiny"))
    args = parser.parse_args()
    source = args.data or locate("KSY_data",".xlsx")
    if not source:
        parser.error("Doplňte --data s cestou k Excelu.")
    args.out.mkdir(parents=True,exist_ok=True)
    df = load_and_clean_data(source)
    human_analysis(df,args.out)
    path = args.json or locate("text_AI",".json")
    if path:
        ai_analysis(df,path,args,args.out)
    else:
        print("Chybí text_AI.json – grafy AI se nevytvořily.")
    print("Výstup:",args.out.resolve())


if __name__=="__main__":
    main()
