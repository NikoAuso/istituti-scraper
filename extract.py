#!/usr/bin/env python3
"""Estrattore dell'anagrafe delle scuole italiane dai dati aperti ufficiali MIUR.

Sorgente: Portale Unico dei Dati della Scuola (https://dati.istruzione.it) —
dataset "Anagrafe scuole statali" e "Anagrafe scuole paritarie", nazionali e delle
province autonome (Aosta, Trento, Bolzano), licenza IODL 2.0.
Nessuno scraping: si scaricano i CSV ufficiali e si normalizzano in un JSON pulito.
Solo libreria standard, nessuna dipendenza esterna.
"""

from __future__ import annotations

import argparse
import io
import csv
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

import osm

BASE = "https://dati.istruzione.it/opendata/opendata/catalogo/elements1"
AREA_URL = f"{BASE}/?area=Scuole"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
# Oltre questa soglia (~35 minuti a 1 req/s) le strade non si cercano: la policy di Nominatim
# scoraggia il geocoding massivo e limita a 4 req/min gli script più lunghi di un giorno.
MAX_NOMINATIM = 2000
USER_AGENT = "istituti-scraper/2.0 (+https://github.com/NikoAuso/istituti-scraper)"

# (prefisso del file, paritaria, righe minime). Il minimo è circa metà del dato 2026/27:
# sotto quella soglia il file è troncato o sbagliato, non un vero calo di scuole.
SOURCES = [
    ("SCUANAGRAFESTAT", False, 25000),
    ("SCUANAAUTSTAT", False, 500),      # Aosta, Trento, Bolzano
    ("SCUANAGRAFEPAR", True, 5000),
    ("SCUANAAUTPAR", True, 30),         # Aosta, Trento, Bolzano
]

# Il MIUR usa "Non Disponibile" (e stringa vuota) come valore nullo.
NULL_TOKENS = {"", "non disponibile", "-"}

# Colonna CSV MIUR -> campo del JSON normalizzato. Le paritarie hanno uno schema
# ridotto: le colonne assenti diventano semplicemente null (row.get()).
FIELD_MAP = {
    "CODICESCUOLA": "codice",
    "DENOMINAZIONESCUOLA": "denominazione",
    "INDIRIZZOSCUOLA": "indirizzo",
    "CAPSCUOLA": "cap",
    "CODICECOMUNESCUOLA": "codice_comune",
    "DESCRIZIONECOMUNE": "comune",
    "PROVINCIA": "provincia",
    "REGIONE": "regione",
    "AREAGEOGRAFICA": "area",
    "DESCRIZIONETIPOLOGIAGRADOISTRUZIONESCUOLA": "grado",
    "DESCRIZIONECARATTERISTICASCUOLA": "caratteristica",
    "CODICEISTITUTORIFERIMENTO": "codice_istituto_riferimento",
    "DENOMINAZIONEISTITUTORIFERIMENTO": "istituto_riferimento",
    "INDIRIZZOEMAILSCUOLA": "email",
    "INDIRIZZOPECSCUOLA": "pec",
    "SITOWEBSCUOLA": "sito_web",
    "ANNOSCOLASTICO": "anno_scolastico",
}

# Senza queste colonne (presenti in tutti i dataset) il file non è un'anagrafe utilizzabile.
REQUIRED_COLUMNS = {
    "CODICESCUOLA", "DENOMINAZIONESCUOLA", "INDIRIZZOSCUOLA", "DESCRIZIONECOMUNE",
    "PROVINCIA", "REGIONE", "DESCRIZIONETIPOLOGIAGRADOISTRUZIONESCUOLA",
}

# Campi che si possono correggere a mano; `codice` identifica la scuola e non si tocca.
EDITABLE_FIELDS = (set(FIELD_MAP.values()) - {"codice"}) | {
    "denominazione_estesa", "livello", "lat", "lon", "osm_id"}


# --- pure (testabili senza rete) ------------------------------------------

def clean(value: str | None) -> str | None:
    """Normalizza un campo: strip e conversione dei placeholder nulli MIUR."""
    if value is None:
        return None
    value = value.strip()
    return None if value.lower() in NULL_TOKENS else value


LIVELLI = ("infanzia", "primaria", "secondaria-i", "secondaria-ii", "comprensivo", "altro")


def livello(grado: str | None) -> str | None:
    """Riconduce le ~45 etichette grezze MIUR a un livello sintetico e filtrabile.
    Il campo grado mescola livelli reali (SCUOLA PRIMARIA) e tipi di istituto
    (LICEO SCIENTIFICO, IST PROF...), tutti riconducibili alla secondaria di II grado."""
    g = (grado or "").upper()
    if not g:
        return None
    if "INFANZIA" in g:
        return "infanzia"
    if "PRIMARIA" in g:
        return "primaria"
    if "PRIMO GRADO" in g:
        return "secondaria-i"
    if "SECONDO GRADO" in g:
        return "secondaria-ii"
    if "COMPRENSIVO" in g:
        return "comprensivo"
    if any(k in g for k in ("LICEO", "SUPERIORE", "TECNICO", "IST TEC", "PROF",
                            "MAGISTRALE", "D'ARTE")):
        return "secondaria-ii"
    return "altro"  # CENTRO TERRITORIALE (CPIA), CONVITTO, EDUCANDATO...


# Espansione delle sigle MIUR ricorrenti: rende il nome leggibile e più vicino
# alla grafia usata in OpenStreetMap (migliora il match del geocoding per nome).
NAME_ABBREV = {
    "I.C.": "Istituto Comprensivo", "IST.": "Istituto", "ISTIT.": "Istituto",
    "I.I.S.": "Istituto Istruzione Superiore",
    "I.I.S.S.": "Istituto Istruzione Secondaria Superiore",
    "I.S.I.S.": "Istituto Statale Istruzione Superiore",
    "I.S.I.S.S.": "Istituto Statale Istruzione Secondaria Superiore",
    "I.T.": "Istituto Tecnico", "I.T.C.": "Istituto Tecnico Commerciale",
    "I.T.C.G.": "Istituto Tecnico Commerciale e Geometri",
    "I.T.G.": "Istituto Tecnico Geometri", "I.T.I.": "Istituto Tecnico Industriale",
    "I.T.I.S.": "Istituto Tecnico Industriale", "I.T.E.": "Istituto Tecnico Economico",
    "I.T.T.": "Istituto Tecnico Tecnologico", "I.P.": "Istituto Professionale",
    "I.P.S.": "Istituto Professionale",
    "I.P.S.I.A.": "Istituto Professionale Industria e Artigianato",
    "I.P.S.E.O.A.": "Istituto Professionale Enogastronomia e Ospitalità",
    "I.P.S.S.": "Istituto Professionale Servizi Sociali",
    "L.S.": "Liceo Scientifico", "L.C.": "Liceo Classico", "L.A.": "Liceo Artistico",
    "L.S.U.": "Liceo Scienze Umane", "S.M.S.": "Scuola Media Statale", "S.M.": "Scuola Media",
    "D.D.": "Direzione Didattica", "C.D.": "Circolo Didattico",
    "C.P.I.A.": "Centro Provinciale Istruzione Adulti",
    "PROF.": "Professionale", "SEC.": "Secondaria", "NAZ.": "Nazionale", "STAT.": "Statale",
    "OMNICOMPR.": "Omnicomprensivo", "COMPR.": "Comprensivo", "CONV.": "Convitto",
}
# stesse sigle senza punti (IC, ITIS, ISIS...); si escludono le 2-lettere ambigue
# (LA articolo, LC/LS/SM/IT/IP troppo corte) per non espandere parole comuni.
_AMBIGUOUS_NODOT = {"LA", "LC", "LS", "LSU", "SM", "IT", "IP"}
NAME_ABBREV_NODOT = {k.replace(".", ""): v for k, v in NAME_ABBREV.items()
                     if k.replace(".", "") not in _AMBIGUOUS_NODOT}
# particelle che restano minuscole nel title-case italiano
_LOWER = {"di", "del", "della", "dei", "delle", "dello", "degli", "e", "da", "in", "a", "per"}


_ROMAN = re.compile(r"X{0,3}(IX|IV|V?I{0,3})")


def _is_roman(w: str) -> bool:
    u = w.upper()
    return bool(u) and set(u) <= {"I", "V", "X"} and _ROMAN.fullmatch(u) is not None


def _titlecase_it(s: str) -> str:
    out = []
    for i, w in enumerate(s.split(" ")):
        if not w:
            out.append(w)
        elif _is_roman(w):
            out.append(w.upper())                         # numeri romani: 'II', non 'Ii'
        elif i and w.lower() in _LOWER:
            out.append(w.lower())
        else:
            t = w[:1].upper() + w[1:].lower()
            # maiuscola dopo l'apostrofo: D'Annunzio, Sant'Elpidio, Dell'Aquila
            out.append(re.sub(r"'(\w)", lambda m: "'" + m.group(1).upper(), t))
    return " ".join(out)


def clean_name(den: str | None) -> str | None:
    """Nome leggibile e normalizzato: toglie virgolette, espande le sigle, separa le
    iniziali attaccate ('M.PAGANO' -> 'M. Pagano'), title-case."""
    if not den:
        return None
    s = re.sub(r'["“”]', " ", den.strip())
    # "L." davanti al tipo di liceo = Liceo (le iniziali di nome proprio restano intatte)
    s = re.sub(r"\bL\.?\s*(?=(?:SCIENTIF|CLASSIC|ARTISTIC|LINGUISTIC|MUSICAL|COREUTIC|SCIENZE))",
               "Liceo ", s, flags=re.I)
    s = " ".join(NAME_ABBREV.get(t.upper(), NAME_ABBREV_NODOT.get(t.upper(), t))
                 for t in s.split())                                  # espandi sigle (con/senza punti)
    s = re.sub(r"\b([A-Za-z])\.(?=[A-Za-z])", r"\1. ", s)             # "M.PAGANO" -> "M. PAGANO"
    return _titlecase_it(re.sub(r"\s+", " ", s).strip())


STREET_ABBREV = {"V.LE": "VIALE", "P.ZZA": "PIAZZA", "P.LE": "PIAZZALE", "C.SO": "CORSO",
                 "C.DA": "CONTRADA", "L.GO": "LARGO", "STR.": "STRADA"}


def clean_street(indirizzo: str | None) -> str | None:
    """Indirizzo in una forma che Nominatim riconosce: 'VIA N. TOMMASEO N.5' -> 'VIA TOMMASEO 5',
    'VIA TACCARI26' -> 'VIA TACCARI 26', 'VIA ROMA SNC' -> 'VIA ROMA'."""
    s = re.sub(r"\b(S\.?\s?N\.?\s?C|S\.\s?N)\b\.?", " ", (indirizzo or "").upper())
    s = " ".join(STREET_ABBREV.get(w, w) for w in s.split())
    s = re.sub(r"(?<=[A-Z]{3})(?=\d)", " ", s)               # civico attaccato alla via
    s = re.sub(r"\bN(?:\.|°|\s)\s*(?=\d)", " ", s)          # "N." prima del civico
    s = re.sub(r"\b[A-Z]\.\s*(?=[A-Z])", " ", s)            # iniziali dei nomi propri
    return " ".join(s.replace(",", " ").split()) or None


def normalize(row: dict, paritaria: bool) -> dict:
    record = {field: clean(row.get(col)) for col, field in FIELD_MAP.items()}
    record["denominazione_estesa"] = clean_name(record["denominazione"])
    record["livello"] = livello(record["grado"])
    record["paritaria"] = paritaria
    record["lat"] = None  # geo sempre presenti; valorizzati da geocode()
    record["lon"] = None
    record["osm_id"] = None
    record["geo_precision"] = None  # school | street | comune | None
    return record


def _norm(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def _loose(value: str | None, needle: str) -> bool:
    """Match tollerante alle grafie MIUR: 'FRIULI VENEZIA GIULIA' ~ 'FRIULI-VENEZIA G.',
    'PESARO' ~ 'PESARO E URBINO'. Il confronto parte sempre dall'inizio di una parola,
    altrimenti 'ENNA' troverebbe anche 'RAVENNA'."""
    a, b = _norm(value), _norm(needle)
    if not a or len(b) < 3:
        return False
    words = re.findall(r"[A-Z0-9]+", (value or "").upper())
    return b.startswith(a) or any("".join(words[i:]).startswith(b) for i in range(len(words)))


def matches(record: dict, regione: str | None, provincia: str | None,
            grado: str | None, liv: str | None = None) -> bool:
    if regione and not _loose(record.get("regione"), regione):
        return False
    if provincia and not _loose(record.get("provincia"), provincia):
        return False
    if grado and grado.upper() not in (record.get("grado") or "").upper():
        return False
    if liv and record.get("livello") != liv:
        return False
    return True


def parse_csv(text: str, paritaria: bool) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text))
    missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
    if missing:
        raise RuntimeError("il file scaricato non è un'anagrafe valida, colonne mancanti: "
                           + ", ".join(sorted(missing)))
    return [normalize(row, paritaria) for row in reader]


def latest_filename(html: str, prefix: str) -> str | None:
    """Il nome file più recente per un prefisso. Il formato a larghezza fissa
    (annoscolastico + data generazione) rende l'ordine lessicale == cronologico."""
    names = re.findall(rf"{prefix}\d+\.csv", html)
    return max(names) if names else None


# --- file -----------------------------------------------------------------

def read_json(path: str | Path):
    data = Path(path).read_bytes()
    try:
        return json.loads(data.decode("utf-8"))
    except UnicodeDecodeError:  # file scritto su Windows da una versione precedente
        return json.loads(data.decode("cp1252"))


def write_json(path: str | Path, value, indent: int | None = None) -> None:
    """Scrittura UTF-8 atomica: un'interruzione non lascia un file a metà."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=indent), encoding="utf-8")
    os.replace(tmp, path)


def load_edits(path: str | Path) -> dict:
    """Modifiche manuali: {codice: {campo: valore}}."""
    return read_json(path) if Path(path).exists() else {}


def apply_edits(records: list[dict], edits: dict) -> int:
    """Riapplica le modifiche manuali ai record. Ritorna quante scuole ha toccato."""
    touched = 0
    for record in records:
        changes = edits.get(record.get("codice"))
        if changes:
            record.update(changes)
            touched += 1
    return touched


# --- rete -----------------------------------------------------------------

def _get(url: str, timeout: int = 90) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        # utf-8-sig: identico a utf-8 ma immune a un eventuale BOM nei CSV MIUR
        return response.read().decode("utf-8-sig", errors="replace")


def resolve_sources(statali: bool, paritarie: bool) -> list[tuple[str, bool, int]]:
    """(url, paritaria, righe minime) del file più recente di ogni dataset richiesto."""
    wanted = [s for s in SOURCES if (paritarie if s[1] else statali)]
    if not wanted:
        raise ValueError("nessuna sorgente selezionata: abilitare statali e/o paritarie")
    catalog = _get(AREA_URL)
    out = []
    for prefix, paritaria, min_rows in wanted:
        name = latest_filename(catalog, prefix)
        if not name:
            raise RuntimeError(f"nessun file {prefix} trovato nel catalogo MIUR")
        out.append((f"{BASE}/{name}", paritaria, min_rows))
    return out


def load(statali: bool = True, paritarie: bool = True, regione: str | None = None,
         provincia: str | None = None, grado: str | None = None,
         liv: str | None = None, log=print, census: Counter | None = None) -> list[dict]:
    """Se `census` è dato, conta le scuole per (codice_comune, livello) prima dei filtri."""
    if provincia and len(_norm(provincia)) < 3:
        raise ValueError("provincia troppo corta: usare il nome esteso (es. ANCONA, non AN)")
    records: list[dict] = []
    for url, paritaria, min_rows in resolve_sources(statali, paritarie):
        name = url.rsplit("/", 1)[-1]
        log(f"Scarico {name}")
        rows = parse_csv(_get(url), paritaria)
        if len(rows) < min_rows:
            raise RuntimeError(f"{name} contiene solo {len(rows)} scuole (attese almeno "
                               f"{min_rows}): file incompleto, estrazione annullata")
        if census is not None:
            census.update((r["codice_comune"], r["livello"]) for r in rows)
        kept = [r for r in rows if matches(r, regione, provincia, grado, liv)]
        log(f"  {len(kept)}/{len(rows)} scuole dopo i filtri")
        records.extend(kept)
    return records


def _query(params: dict) -> list | None:
    """Ricerca Nominatim grezza (top 5, solo Italia). Ritorna la lista dei risultati;
    None su errore di rete, distinto da 'zero risultati' perché non va cachato."""
    p = {**params, "format": "jsonv2", "limit": "5", "countrycodes": "it"}
    try:
        return json.loads(_get(f"{NOMINATIM_URL}?{urllib.parse.urlencode(p)}", timeout=30))
    except (OSError, ValueError):
        return None


class Nominatim:
    """Client con cache su disco, 1 richiesta al secondo, che si ferma se il servizio rifiuta."""
    MAX_FAILURES = 3

    def __init__(self, cache_path: str | Path, pause: float, log=print):
        self.path, self.pause, self.log = Path(cache_path), pause, log
        self.cache = read_json(self.path) if self.path.exists() else {}
        self.pending = self.failures = 0

    @staticmethod
    def _key(params: dict) -> str:
        return json.dumps(params, sort_keys=True, ensure_ascii=False)

    def known(self, params: dict) -> bool:
        return self._key(params) in self.cache

    def flush(self) -> None:
        if self.pending:
            write_json(self.path, self.cache)
            self.pending = 0

    def search(self, params: dict) -> list:
        key = self._key(params)
        if key in self.cache:
            return self.cache[key]
        if self.failures >= self.MAX_FAILURES:
            return []
        result = _query(params)
        time.sleep(self.pause)
        if result is None:  # errore di rete: niente cache, si ritenta alla prossima run
            self.failures += 1
            if self.failures == self.MAX_FAILURES:  # insistere porterebbe al blocco dell'IP
                self.log("ATTENZIONE: Nominatim non risponde o rifiuta le richieste, smetto di "
                         "interrogarlo. Rilancia più tardi: il lavoro già fatto è in cache.")
            return []
        self.failures = 0
        self.cache[key] = result
        self.pending += 1
        if self.pending >= 50:  # scrittura a lotti: evita di riserializzare tutto a ogni query
            self.flush()
        return result


def geocode(records: list[dict], cache_path: str = "geocache.json", osm_path: str = "osm.json",
            pause: float = 1.0, log=print, census: Counter | None = None) -> list[dict]:
    """Geocoding a cascata, con livello di precisione per punto:
      1. scuola OSM (codice, indirizzo o nome) -> school: coordinate dell'edificio + osm_id
      2. indirizzo via Nominatim               -> street, se le richieste sono poche
      3. centro del comune da OSM              -> comune
    I passi 1 e 3 usano un unico scaricamento da OpenStreetMap, senza richieste per scuola."""
    index = osm.Index(osm.load(osm_path, USER_AGENT, read_json, write_json, log), census)
    nominatim = Nominatim(cache_path, pause, log)

    def place(record, lat, lon, precision, osm_id=None):
        record["lat"], record["lon"] = float(lat), float(lon)
        record["osm_id"], record["geo_precision"] = osm_id, precision

    def street_params(record):
        return {"street": clean_street(record["indirizzo"]), "city": record["comune"], "country": "Italia"}

    missing = []
    for record in records:
        record["lat"] = record["lon"] = record["osm_id"] = record["geo_precision"] = None
        found = index.find(record)
        if found:
            place(record, found["lat"], found["lon"], "school", found["id"])
        else:
            missing.append(record)
    log(f"  {len(records) - len(missing)}/{len(records)} scuole trovate in OpenStreetMap")

    to_ask = {Nominatim._key(p) for p in map(street_params, missing)
              if p["street"] and not nominatim.known(p)}
    ask = len(to_ask) <= MAX_NOMINATIM
    if to_ask:
        log(f"  cerco {len(to_ask)} indirizzi su Nominatim (1 al secondo)" if ask else
            f"  {len(to_ask)} indirizzi da cercare, troppi per Nominatim (massimo {MAX_NOMINATIM}): "
            "uso il centro del comune. Filtra per provincia per avere le strade.")
    try:
        for i, record in enumerate(missing, 1):
            comune, params = record["codice_comune"], street_params(record)
            if params["street"] and (ask or nominatim.known(params)):
                # scarta le strade omonime fuori dal comune
                hit = next((r for r in nominatim.search(params)
                            if index.inside(comune, float(r["lat"]), float(r["lon"]))), None)
                if hit:
                    place(record, hit["lat"], hit["lon"], "street")
            if record["lat"] is None:
                center = index.center(comune)
                if center:
                    place(record, *center, "comune")
                elif record["comune"]:
                    hits = nominatim.search({"q": f"{record['comune']}, Italia"})
                    hit = next((r for r in hits
                                if index.inside(comune, float(r["lat"]), float(r["lon"]))), None)
                    if hit:
                        place(record, hit["lat"], hit["lon"], "comune")
            if ask and to_ask and i % 50 == 0:
                log(f"  indirizzi: {i}/{len(missing)}")
    finally:
        nominatim.flush()  # su interruzione non si perde la cache dell'ultimo lotto
    return records


def build(opts: dict, log=print) -> list[dict]:
    statali, paritarie = opts.get("statali", True), opts.get("paritarie", True)
    census = Counter()
    records = load(
        statali=statali,
        paritarie=paritarie,
        census=census,
        regione=opts.get("regione"),
        provincia=opts.get("provincia"),
        grado=opts.get("grado"),
        liv=opts.get("livello"),
        log=log,
    )
    if opts.get("geocode"):
        geocode(records, cache_path=opts.get("cache", "geocache.json"),
                osm_path=opts.get("osm", "osm.json"), log=log,
                census=census if statali and paritarie else None)  # il conteggio vale solo se completo
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--statali", action="store_true", help="solo scuole statali")
    parser.add_argument("--paritarie", action="store_true", help="solo scuole paritarie")
    parser.add_argument("--regione", help="filtra per regione (es. MARCHE)")
    parser.add_argument("--provincia", help="filtra per provincia, nome esteso (es. ANCONA)")
    parser.add_argument("--livello", choices=LIVELLI, help="filtra per livello sintetico")
    parser.add_argument("--grado", help="filtra per etichetta grado grezza (match parziale)")
    parser.add_argument("--geocode", action="store_true", help="aggiungi lat/lon da OpenStreetMap")
    parser.add_argument("--cache", default="geocache.json", help="file cache degli indirizzi")
    parser.add_argument("--osm", default="osm.json",
                        help="file cache di scuole e comuni OpenStreetMap")
    parser.add_argument("--modifiche", default="modifiche.json",
                        help="file con le modifiche manuali da riapplicare")
    parser.add_argument("-o", "--output", default="istituti.json", help="file JSON di output")
    args = parser.parse_args(argv)

    # nessun flag di sorgente => entrambe
    statali = args.statali or not (args.statali or args.paritarie)
    paritarie = args.paritarie or not (args.statali or args.paritarie)

    records = build({
        "statali": statali, "paritarie": paritarie,
        "regione": args.regione, "provincia": args.provincia,
        "grado": args.grado, "livello": args.livello,
        "geocode": args.geocode, "cache": args.cache, "osm": args.osm,
    })
    touched = apply_edits(records, load_edits(args.modifiche))
    if touched:
        print(f"Riapplicate le modifiche manuali a {touched} scuole ({args.modifiche})")
    write_json(args.output, records, indent=1)
    print(f"Scritti {len(records)} istituti in {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
