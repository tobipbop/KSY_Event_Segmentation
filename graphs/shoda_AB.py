"""
KSY – časová shoda uvnitř skupin a mezi nimi.
python -m pip install numpy pandas openpyxl scipy matplotlib
python shoda_AB.py
python shoda_AB.py --data "KSY_data(1).xlsx"

Stejné skupiny jako v parse_groups_ai.py (Ward podle standardizovaných
počtů za videa, jen úplné záznamy). Značky párujeme v každé dvojici lidí
a každém videu chronologicky jedna ku jedné. Nejdříve sečteme počty
za všechny dvojice a videa, až pak počítáme procenta. Videa s větším
počtem značek mají větší váhu. F1 = 2 × počet párů značek / součet počtů
značek obou stran. Náhodný základ je průměr po 500 nezávislých kruhových
posunech časů jednotlivých lidí v každém videu. Zachová počty i rozestupy
na kruhu. Jde o popisné srovnání, dvojice nejsou nezávislé.
"""
import argparse
from itertools import combinations, product
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import linkage, cut_tree

ROOT = Path(__file__).resolve().parent
BLUE, ORANGE, PURPLE, INK = "#2563eb", "#ce5108", "#763acc", "#17243b"
SHORT = ["Oběd", "Kavárna", "Fotbal", "Bar", "Trouba", "Čajovna", "Konverzace"]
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


def profiles(df):
    counts = df.groupby(["participant","video_num"]).size().unstack().reindex(columns=range(1,8))
    ids = {p:f"R{i:02}" for i,p in enumerate(counts.index,1)}
    full = counts.rename(index=ids).dropna()
    z = ((full-full.mean())/full.std(ddof=0)).fillna(0)
    labels = pd.Series(cut_tree(linkage(z,method="ward"),n_clusters=2).ravel(),index=z.index)
    total = full.sum(axis=1)
    groups = labels.map(dict(zip(total.groupby(labels).mean().sort_values().index,["A","B"])))
    people = [list(total[groups==g].sort_values().index) for g in "AB"]
    times = {(ids[p],v):np.sort(t.to_numpy()) for (p,v),t in df.groupby(["participant","video_num"]).ts_num}
    return people,times


def matches(a,b,tol=1.5):
    i = j = n = 0
    while i<len(a) and j<len(b):
        if a[i] < b[j]-tol:
            i += 1
        elif b[j] < a[i]-tol:
            j += 1
        else:
            n += 1
            i += 1
            j += 1
    return n


def compare(people,times,out):
    a,b = people
    pairs = {"A–A":list(combinations(a,2)), "A–B":list(product(a,b)), "B–B":list(combinations(b,2))}
    rng = np.random.default_rng(42)
    rows = []
    for v,duration in VIDEO_DUR.items():
        obs = {p:times[p,v].tolist() for p in a+b}
        def score(t,ps):
            return sum(matches(t[i],t[j]) for i,j in ps)
        baseline = {k:0 for k in pairs}
        for _ in range(500):
            shifted = {p:sorted((x+rng_shift)%duration for x in obs[p])
                       for p,rng_shift in zip(a+b,rng.uniform(0,duration,len(a+b)).tolist())}
            for k,ps in pairs.items():
                baseline[k] += score(shifted,ps)/500
        for k,ps in pairs.items():
            n1 = sum(len(obs[i]) for i,j in ps)
            n2 = sum(len(obs[j]) for i,j in ps)
            rows.append([SHORT[v-1],k,n1,n2,score(obs,ps),baseline[k]])
    tab = pd.DataFrame(rows,columns=["video","dvojice","n1","n2","shody","nahoda"])
    overall = tab.groupby("dvojice",as_index=False).sum(numeric_only=True).assign(video="Celkem")
    tab = pd.concat([tab,overall],ignore_index=True)
    for col,name in [("shody","F1"),("nahoda","F1_nahoda")]:
        tab[name] = 200*tab[col]/(tab.n1+tab.n2)
        for group in "AB":
            tab[group+"_"+col] = (100*tab[col]/tab["n1" if group=="A" else "n2"]).where(tab.dvojice=="A–B")
    csv(tab,out,"shoda_AB")
    print(tab[(tab.video=="Celkem")|(tab.dvojice=="A–B")].round(2).to_string(index=False))
    return tab


def pct(n):
    return f"{n:.1f} %".replace(".",",")


def timeline(people,times,out,v=1):
    a,b = people
    fig = chart(VIDEO_NAMES[v]+"  |  Kdy lidé označili hranici?",
                "Každý řádek představuje jednoho člověka. Každá svislá čárka je jedna značka.",(13,7.6))
    ax = fig.add_axes([.12,.16,.835,.58])
    for offset,g,color in [(0,a,BLUE),(len(a)+1,b,ORANGE)]:
        for i,p in enumerate(g):
            y = offset+i
            ax.hlines(y,0,VIDEO_DUR[v],color="#e7ebf1",lw=.8,zorder=0)
            ax.vlines(times[p,v],y-.39,y+.39,color=color,lw=2.1)
        ax.text(-.09,offset+(len(g)-1)/2,"A" if not offset else "B",
                transform=ax.get_yaxis_transform(),ha="center",va="center",color=color,fontsize=19,weight="bold")
    if v==1:
        for lo,hi,tx in [(2,5,.0),(29,32,.406)]:
            counts = [sum(np.any((times[p,v]>=lo)&(times[p,v]<=hi)) for p in g) for g in people]
            ax.axvspan(lo,hi,color="#ffe6a3",alpha=.65,zorder=-1)
            ax.text(tx,1.055,f"{lo}–{hi} s     A  {counts[0]} z {len(a)}     B  {counts[1]} z {len(b)}",
                    transform=ax.transAxes,weight="bold",fontsize=13)
    ax.set(xlim=(0,VIDEO_DUR[v]),ylim=(len(a+b)+.6,-.65),xlabel="Čas od začátku videa (s)",
           yticks=list(range(len(a)))+list(range(len(a)+1,len(a+b)+1)),yticklabels=a+b)
    ax.tick_params(axis="y",labelsize=8,length=0)
    ax.spines[:].set_visible(False)
    save(fig,out,f"cas_{v}","A = méně značek, B = více značek za všech sedm videí. V popisku zvýrazněného úseku se každý člověk počítá nejvýše jednou." if v==1 else "A = méně značek, B = více značek za všech sedm videí.")


def summary(tab,out):
    total = tab[tab.video=="Celkem"].set_index("dvojice")
    cross = total.loc["A–B"]
    fig = chart("Jak často se lidé trefili do stejného okamžiku?",
                "Porovnáváme vždy dva lidi u stejného videa. Značky mohou být od sebe nejvýše 1,5 sekundy.",(13,7))
    for j in range(2):
        ax = fig.add_axes([.075+j*.49,.24,.385,.48])
        if j==0:
            values = [cross.A_shody,cross.B_shody]
            chance = [cross.A_nahoda,cross.B_nahoda]
            labels = ["Značky A se\nshodou v B","Značky B se\nshodou v A"]
            colors = [BLUE,ORANGE]
        else:
            values = total.F1.tolist()
            chance = total.F1_nahoda.tolist()
            labels = list(total.index)
            colors = [BLUE,PURPLE,ORANGE]
        ax.set_title(["Jaká část značek měla protějšek?","Celková shoda dvojic (F1)"][j],weight="bold",pad=16,fontsize=14)
        ax.bar(range(len(values)),values,color=colors,width=.6)
        for i,(val,base) in enumerate(zip(values,chance)):
            ax.text(i,val+2,pct(val),ha="center",weight="bold",fontsize=14)
            ax.hlines(base,i-.32,i+.32,color=INK,lw=2.2)
            ax.text(i,base-5,pct(base),color="white",ha="center",fontsize=11,weight="bold")
        ax.set(ylim=(0,85),xticks=range(len(values)),xticklabels=labels,yticks=range(0,81,20))
        ax.set_yticklabels([str(i)+" %" for i in range(0,81,20)])
        ax.spines[:].set_visible(False)
        ax.grid(axis="y",color="#e6ebf0")
        ax.set_axisbelow(True)
    fig.text(.055,.096,"Černá čára a bílé číslo ukazují průměr po 500 náhodných posunech časů. Počet značek každého člověka zůstává stejný.",fontsize=11)
    save(fig,out,"shoda_skupin","Každou značku párujeme nejvýše jednou v dané dvojici. F1 je podíl spárovaných značek z celkového počtu značek obou stran.")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description="Časová shoda skupin A a B")
    parser.add_argument("--data",type=Path)
    parser.add_argument("--out",type=Path,default=Path("output/shoda_AB"))
    args = parser.parse_args()
    source = args.data or locate("KSY_data",".xlsx")
    if not source:
        parser.error("Zadejte cestu k Excelu pomocí --data.")
    args.out.mkdir(exist_ok=True,parents=True)
    people,times = profiles(load_and_clean_data(source))
    tab = compare(people,times,args.out)
    summary(tab,args.out)
    for v in VIDEO_DUR:
        timeline(people,times,args.out,v)
