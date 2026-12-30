"""
KSY – rozdíly mezi lidmi, variantami AI a prompty (Python 3.10+)
================================================================
Instalace:
    python -m pip install numpy pandas openpyxl scipy scikit-learn matplotlib seaborn
Spuštění ve složce se soubory KSY_data.xlsx a volitelně text_AI.json:
    python parse_groups.py
    python parse_groups.py --data "KSY_data(1).xlsx" --json text_AI.json
    python parse_groups.py --light "Gemini Flash" --deep "Gemini Pro"

Vstup AI jako v parse_AI.py: model → podmínka → video → text s časy a popisky.
Light a Deep rozpoznáváme podle samostatných slov v názvu, jinak zadejte
přesný název pomocí --light nebo --deep (lze opakovat). Nezařazené modely
zůstanou v analýze promptů. Původní skripty nejsou potřeba.

Výstup: PNG a CSV v output/skupiny. Každý běh přepíše stejnojmenné soubory.
01: počet značek za minutu a časová shoda s ostatními (2s intervaly).
02: počty značek po videích a průzkumné rozdělení podle četnosti.
03: kvalita a stabilita rozdělení na 2 až 4 skupiny.
04: Light a Deep při stejné rodině, videu a promptu.
05: prompty u stejných kombinací modelu a videa.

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
from sklearn.metrics import adjusted_rand_score, silhouette_score

ROOT = Path(__file__).resolve().parent
BLUE, ORANGE, PURPLE, INK = "#2563eb", "#ea580c", "#7c3aed", "#17243b"
SHORT = ["Oběd", "Kavárna", "Fotbal", "Bar", "Trouba", "Čajovna", "Konverzace"]
sns.set_theme(style="whitegrid", context="notebook")
plt.rcParams.update({"axes.grid.axis":"y", "text.color":INK, "axes.labelcolor":INK,
                     "grid.color":"#e4e9f1", "font.size":12})

# Načtení, oprava pořadí a konsenzuální hranice převzaté z parse_data.py.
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



def consensus(df, v):
    """Stejný práh a vyhlazení jako v parse_data, jen pro pozorované osoby."""
    times = [s.to_numpy() for _, s in df[df.video_num == v].groupby("participant").ts_num]
    grid = np.linspace(0, VIDEO_DUR[v], 1000)
    density = np.mean([np.exp(-.5 * (grid[:, None] - t)**2).max(axis=1)
                       for t in times], axis=0)
    limit = chance_threshold(list(map(len, times)), VIDEO_DUR[v], grid[::4])
    peaks, _ = find_peaks(density, height=limit, distance=int(2 / grid[1]))
    return grid[peaks]


def chart(title, subtitle, size=(12, 6.75)):
    fig = plt.figure(figsize=size)
    fig.text(.055, .93, title, fontsize=21, weight="bold")
    fig.text(.055, .873, subtitle, fontsize=12, color="#475569")
    return fig


def save(fig, out, name, note):
    fig.text(.055, .035, note, fontsize=10.5, color="#475569")
    fig.savefig(out / (name + ".png"), dpi=180, facecolor="white")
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
    ax.scatter(rate, avg, s=90, c=PURPLE, edgecolor="white", alpha=.85, zorder=3)
    for i in set([rate.idxmin(), rate.idxmax(), avg.idxmax(), avg.idxmin()]):
        ax.annotate(i, (rate[i], avg[i]), xytext=(8, 4), textcoords="offset points")
    ax.margins(.12,.15)
    ax.set(xlabel="Počet značek za minutu sledovaného videa", ylabel="Průměrná shoda s ostatními (r)")
    sns.despine(ax=ax)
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
                cmap=sns.diverging_palette(250,28,as_cmap=True),center=0,vmin=-2.5,vmax=2.5,
                linewidths=.6,xticklabels=SHORT,yticklabels=[groups[i]+"   "+i for i in ids],
                cbar_ax=cb,cbar_kws={"label":"Odchylka (směrodatné odchylky)", "extend":"both"},ax=ax)
    ax.set(xlabel="",ylabel="")
    ax.tick_params(axis="both",labelrotation=0,labelsize=10,length=0,pad=6)
    ax.axhline(n,color=INK,lw=2)
    save(fig,out,"02_profily",f"Úplné záznamy má {len(full)} z {len(counts)} lidí. Wardova metoda rozdělí i plynulou škálu na dvě části. Přirozené skupiny tím nepotvrzuje.")
    fig = chart("Jak přesvědčivé je rozdělení respondentů?",
                "Vlevo je oddělenost skupin, vpravo stálost zařazení při vynechání jednoho videa.")
    ax = fig.add_axes([.09,.22,.33,.51])
    ax.bar(scores.k,scores.silueta,width=.55,color=BLUE)
    ax.set(xticks=[2,3,4],xlabel="Počet skupin",ylim=(min(0,scores.silueta.min()-.08),1.05))
    ax.set_title("Průměrná silueta",pad=16,weight="bold")
    for k,y in zip(scores.k,scores.silueta):
        ax.text(k,y+.03,f"{y:.2f}".replace(".",","),ha="center",weight="bold")
    sns.despine(ax=ax)
    ax = fig.add_axes([.60,.22,.34,.51])
    matrix = scores.iloc[:,3:].T.to_numpy()
    sns.heatmap(matrix,annot=np.array([[f"{x:.2f}".replace(".",",") for x in row] for row in matrix]),
                fmt="",xticklabels=scores.k,yticklabels=SHORT,cmap="RdBu",center=0,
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
    pattern = r'(?:^|,|\n)\s*(\d+:\d+(?:\.\d+)?|\d+(?:\.\d+)?)\s*,?\s*(?:"([^"]+)"|([^,\n]+))'
    marks = []
    matches = re.findall(pattern,answer)
    if not matches:
        raise ValueError(f"Nelze přečíst odpověď: {answer[:80]}")
    for stamp,quoted,plain in matches:
        t = sum(float(x)*60**i for i,x in enumerate(reversed(stamp.split(":"))))
        label = normalize_text(quoted or plain)
        if t==0 or label in ("end","konec"):
            continue
        if t>VIDEO_DUR[v]:
            print(f"Mimo délku videa {v}, vynechávám čas {t}.")
            continue
        marks.append((t,any(word in label for word in EN_CONTEXT_KEYWORDS)))
    return sorted(marks)


def f1(marks, peaks):
    """Každá značka i vrchol se smí spárovat jen jednou, tolerance ±1,5 s."""
    if not len(peaks):
        return np.nan
    i = hits = 0
    for t,_ in marks:
        while i<len(peaks) and peaks[i]<t-1.5:
            i += 1
        if i<len(peaks) and peaks[i]<=t+1.5:
            hits += 1
            i += 1
    return 200*hits/(len(marks)+len(peaks))


def level(name,args):
    if name in args.light:
        return "Light"
    if name in args.deep:
        return "Deep"
    tags = set(re.findall(r"(?<![a-z])(light|deep)(?![a-z])",name.lower()))
    return tags.pop().title() if len(tags)==1 else "Nezařazeno"


def paired(data, keys, category, levels, out, stem, title, subtitle):
    """Průměr přes varianty uvnitř buňky, pak stejná váha pro každý úplný blok."""
    if len(levels)<2 or data.empty:
        print(stem, "– chybějí porovnatelné podmínky.")
        return
    fig = chart(title,subtitle)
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
        ax.plot(x,wide.values.T,color="#94a3b8",alpha=.32,lw=1,marker="o",ms=3)
        means = wide.mean().values
        ax.plot(x,means,lw=3,marker="o",ms=9,color=[BLUE,PURPLE,ORANGE][j])
        for pos,val in enumerate(means):
            ax.annotate(f"{val:.1f}".replace(".",","),(pos,val),xytext=(0,10),
                        textcoords="offset points",ha="center",weight="bold",
                        bbox=dict(facecolor="white",alpha=.85,edgecolor="none",pad=1))
        ax.set_ylim(0,115 if j else max(1,wide.max().max()*1.25))
        ax.set_xlim(-.25,len(levels)-.75)
        ax.set_xticks(x,[s.replace(" EXAMPLE","\nEXAMPLE").replace(" OF BOTH","\nOF BOTH") for s in levels],
                      fontsize=9,rotation=25 if len(levels)>2 else 0,ha="right" if len(levels)>2 else "center")
        sns.despine(ax=ax)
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
    rows, reference = [], {}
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
                    reference[v] = consensus(df,v)
                marks = parse_marks(answer,v)
                context = 100*np.mean([flag for _,flag in marks]) if marks else np.nan
                rows.append([model,model_family(model),group,prompt,SHORT[v-1],len(marks),
                             60*len(marks)/VIDEO_DUR[v],f1(marks,reference[v]),context])
    if not rows:
        raise ValueError("JSON neobsahuje odpovědi.")
    ai = pd.DataFrame(rows,columns=["model","rodina","typ","prompt","video","znacek",*METRICS])
    csv(ai,out,"ai_detail")
    known = ai[(ai.rodina!="Jiné") & (ai.typ!="Nezařazeno")]
    paired(known,["rodina","video","prompt"],"typ",["Light","Deep"],out,"04_light_deep",
           "Liší se Light a Deep při stejném zadání?",
           "Každá dvojice porovnává stejnou rodinu modelů, video a prompt. Varianty stejného typu průměrujeme.")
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
