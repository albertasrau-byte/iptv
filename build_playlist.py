#!/usr/bin/env python3
# IPTV grojaraštis giminei – savaime atsinaujinantis.
# Autorius ir autoriaus teisės: Albertas Raulinaitis (c) 2026. Visos teisės saugomos.
#
# Ką daro: parsisiunčia viešus nemokamus kanalų sąrašus (iptv-org),
# atrenka lietuviškus, filmų rusų k., vaikų ir muzikos kanalus,
# patikrina, ar nuorodos gyvos, ir įrašo grojarastis.m3u.
#
# Paleidimas:  python3 build_playlist.py            (parsisiunčia viską pats)
#              python3 build_playlist.py --vietinis KATALOGAS   (jei iptv-org jau parsisiųstas)
#              --netikrinti  (praleisti nuorodų tikrinimą)

import argparse, csv, io, os, re, sys, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor

IPTV_ZIP = "https://codeload.github.com/iptv-org/iptv/zip/refs/heads/master"
DB = "https://raw.githubusercontent.com/iptv-org/database/master/data/"

# Grupės: pavadinimas, kategorija, leidžiamos kalbos
GRUPES = [
    ("Filmai rusų k.", "movies", {"rus"}),
    ("Vaikams", "kids", {"lit", "rus", "eng"}),
    ("Muzika", "music", {"lit", "rus"}),
]
# Vaikai giminėje – siaubo ir suaugusiųjų turinys išmetamas
DRAUDZIAMA = re.compile(r"horror|ужас|uzhas|страш|хоррор|scary|spoopy|zombie|monster|amoral|scream|shock|"
                        r"xxx|adult|18\+|эрот|erot|comedy central",
                        re.I)

NEREIKIA = re.compile(r"Asia|Arabia|Indonesia|Thailand|Vietnam|Espanol|Tecknat|Tegnefilm|"
                      r"Juniorklubben|Ungdomsserier|SvampBob|SvampeBob|Tortues|PBS Kids (Alaska|Hawaii|Mountain|Pacific)|USA|West|East")

def gauti(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()

def skaityti_csv(vardas, vietinis):
    if vietinis and os.path.exists(os.path.join(vietinis, vardas)):
        tekstas = open(os.path.join(vietinis, vardas), encoding="utf-8").read()
    else:
        tekstas = gauti(DB + vardas).decode("utf-8")
    return list(csv.DictReader(io.StringIO(tekstas)))

def srautu_failai(vietinis):
    """Grąžina (failo_vardas, turinys) visiems streams/*.m3u."""
    if vietinis and os.path.isdir(os.path.join(vietinis, "streams")):
        d = os.path.join(vietinis, "streams")
        for f in sorted(os.listdir(d)):
            if f.endswith(".m3u"):
                yield f, open(os.path.join(d, f), encoding="utf-8").read()
        return
    z = zipfile.ZipFile(io.BytesIO(gauti(IPTV_ZIP)))
    for n in sorted(z.namelist()):
        if "/streams/" in n and n.endswith(".m3u"):
            yield os.path.basename(n), z.read(n).decode("utf-8")

def isskaidyti(tekstas):
    """M3U -> sąrašas įrašų {tvg_id, vardas, url, papildomos}."""
    irasai, eil = [], tekstas.splitlines()
    i = 0
    while i < len(eil):
        e = eil[i].strip()
        if e.startswith("#EXTINF"):
            papild, j = [], i + 1
            while j < len(eil) and eil[j].strip().startswith("#"):
                papild.append(eil[j].strip()); j += 1
            if j < len(eil):
                m = re.search(r'tvg-id="([^"]*)"', e)
                irasai.append({"tvg_id": m.group(1) if m else "",
                               "vardas": e.split(",", 1)[-1].strip(),
                               "url": eil[j].strip(), "papild": papild})
            i = j
        i += 1
    return irasai

def gyvas(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status < 400
    except Exception as ex:
        # 403 dažnai reiškia geografinį ribojimą (pvz. LRT tik Lietuvoje) – paliekam
        return getattr(ex, "code", None) == 403

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vietinis")
    ap.add_argument("--netikrinti", action="store_true")
    ap.add_argument("--isvestis", default="grojarastis.m3u")
    a = ap.parse_args()

    kanalai = {c["id"]: c for c in skaityti_csv("channels.csv", a.vietinis)}
    kalbos = {}
    for f in skaityti_csv("feeds.csv", a.vietinis):
        kalbos[f["channel"] + "@" + f["id"]] = set(f["languages"].split(";"))

    pasirinkti, matyti = [], set()
    for failas, tekstas in srautu_failai(a.vietinis):
        for r in isskaidyti(tekstas):
            if "[Not 24/7]" in r["vardas"] or r["url"] in matyti:
                continue
            kid = r["tvg_id"].split("@")[0]
            ch = kanalai.get(kid, {})
            if ch.get("is_nsfw") == "TRUE" or ch.get("closed"):
                continue
            if DRAUDZIAMA.search(r["vardas"]) or DRAUDZIAMA.search(ch.get("name", "")):
                continue
            grupe = None
            if failas == "lt.m3u":
                grupe = "Lietuviški"
            else:
                kat = set(ch.get("categories", "").split(";"))
                kalb = kalbos.get(r["tvg_id"], set())
                for g, k, leid in GRUPES:
                    if k in kat and kalb & leid:
                        grupe = g; break
            if grupe:
                r["grupe"] = grupe
                pasirinkti.append(r); matyti.add(r["url"])

    if not a.netikrinti:
        with ThreadPoolExecutor(32) as ex:
            gyvi = list(ex.map(gyvas, [r["url"] for r in pasirinkti]))
        # Lietuviškus paliekam visada: GitHub serveriai JAV, o LRT rodo tik Lietuvoje
        pasirinkti = [r for r, g in zip(pasirinkti, gyvi) if g or r["grupe"] == "Lietuviški"]

    tvarka = {"Lietuviški": 0, "Filmai rusų k.": 1, "Vaikams": 2, "Muzika": 3}
    pasirinkti.sort(key=lambda r: (tvarka[r["grupe"]], r["vardas"].lower()))
    # Kitų šalių kartotinės versijos (arabų, azijos, ispanų ir pan.) nereikalingos
    pasirinkti = [r for r in pasirinkti if not NEREIKIA.search(r["vardas"])]
    # Vienas kanalas – viena eilutė (jei kelios kokybės, paliekam pirmą)
    galutiniai, vardai = [], set()
    for r in pasirinkti:
        raktas = (r["grupe"], re.sub(r"\s*[\(\[].*$", "", r["vardas"]).lower())
        if raktas not in vardai:
            vardai.add(raktas); galutiniai.append(r)

    with open(a.isvestis, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        f.write("# Grojaraštis giminei. (c) Albertas Raulinaitis. Atnaujinama kasdien.\n")
        for r in galutiniai:
            f.write(f'#EXTINF:-1 tvg-id="{r["tvg_id"]}" group-title="{r["grupe"]}",{r["vardas"]}\n')
            for p in r["papild"]:
                f.write(p + "\n")
            f.write(r["url"] + "\n")

    from collections import Counter
    sk = Counter(r["grupe"] for r in galutiniai)
    print(f"Iš viso: {len(galutiniai)}", dict(sk))

if __name__ == "__main__":
    main()
