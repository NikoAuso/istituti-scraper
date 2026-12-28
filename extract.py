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
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

import osm
from cleaning import clean_name, clean_url
from export import has_point, to_csv, to_geojson

BASE = "https://dati.istruzione.it/opendata/opendata/catalogo/elements1"
AREA_URL = f"{BASE}/?area=Scuole"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
# Oltre questa soglia (~40 minuti) le strade si cercano solo se richiesto con --strade: la
# policy di Nominatim scoraggia il geocoding massivo e limita a 4 richieste al minuto gli
# script che durano più di un giorno.
MAX_NOMINATIM = 2000
DAY = 24 * 3600
SLOW_PAUSE = 15.0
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


# Anche con barra, spazio o senza punto: 'V. LE', 'C/DA', 'PZZA'.
STREET_ABBREV = [(re.compile(rf"\b{first}(?:[./]\s*)?{rest}\b\.?"), full) for first, rest, full in (
    ("V", "LE", "VIALE"), ("P", "ZZ?A", "PIAZZA"), ("P", "LE", "PIAZZALE"), ("P", "TTA", "PIAZZETTA"),
    ("C", "SO", "CORSO"), ("C", "DA", "CONTRADA"), ("L", "GO", "LARGO"))]


# Davanti a questi cognomi "S." è un'iniziale (Sandro Pertini). Altrove è un santo e va tenuta:
# Nominatim la capisce, mentre 'VIA VINCENZO' al posto di 'VIA S. VINCENZO' trova altre strade.
SURNAMES = r"PERTINI|ALLENDE|PELLICO|QUASIMODO|NITTI|SATTA|MATTARELLA|MICELI|MARTELLI|D'|D[EI]\b|LA\b"


def clean_street(indirizzo: str | None) -> str | None:
    """Indirizzo in una forma che Nominatim riconosce: 'VIA N. TOMMASEO N.5' -> 'VIA TOMMASEO 5',
    'VIA TACCARI26' -> 'VIA TACCARI 26', 'VIA ROMA SNC' -> 'VIA ROMA',
    'VIA S.VINCENZO' -> 'VIA S. VINCENZO'."""
    s = re.sub(r"\b(S\.?\s?N\.?\s?C|S\.\s?N)\b\.?", " ", (indirizzo or "").upper())
    for pattern, full in STREET_ABBREV:
        s = pattern.sub(full + " ", s)
    s = re.sub(r"\bSTR\.", "STRADA ", s)
    s = re.sub(r"^\s*V\.\s*(?=[A-Z])", "VIA ", s)
    s = re.sub(r"(?<=[A-Z]{3})(?=\d)", " ", s)               # civico attaccato alla via
    s = re.sub(r"\bN(?:\.|°|\s)\s*(?=\d)", " ", s)          # "N." prima del civico
    s = re.sub(r"\bS\.\s?S\.\s*(?=\d)", "SS ", s)           # strada statale
    s = re.sub(rf"\b(?:[A-RT-Z]\.(?:\s*S\.)?|S\.(?=\s*(?:{SURNAMES})))\s*(?=[A-Z])", " ", s)   # iniziali dei nomi
    s = re.sub(r"\bS\.\s*(?=[A-Z])", "S. ", s)
    return " ".join(s.replace(",", " ").split()) or None


def normalize(row: dict, paritaria: bool) -> dict:
    record = {field: clean(row.get(col)) for col, field in FIELD_MAP.items()}
    record["denominazione_estesa"] = clean_name(record["denominazione"])
    record["sito_web"] = clean_url(record["sito_web"])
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


def write_text(path: str | Path, text: str) -> None:
    """Scrittura UTF-8 atomica: un'interruzione non lascia un file a metà."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))   # in binario: su Windows non altera gli a capo
    os.replace(tmp, path)


def write_json(path: str | Path, value, indent: int | None = None) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=indent))


def write_output(path: str | Path, records: list[dict]) -> None:
    """Sceglie il formato dall'estensione: .csv, .geojson, altrimenti JSON."""
    ext = Path(path).suffix.lower()
    if ext == ".csv":
        write_text(path, to_csv(records))
    elif ext == ".geojson":
        write_text(path, to_geojson(records))
    else:
        write_json(path, records, indent=1)


def load_edits(path: str | Path) -> dict:
    """Modifiche manuali: {codice: {campo: valore}}."""
    return read_json(path) if Path(path).exists() else {}


def apply_edits(records: list[dict], edits: dict) -> int:
    """Riapplica le modifiche manuali ai record. Ritorna quante scuole ha toccato.
    Coordinate messe a mano hanno geo_precision `manual`, non quella del vecchio punto."""
    touched = 0
    for record in records:
        changes = edits.get(record.get("codice"))
        if changes:
            record.update(changes)
            if "lat" in changes or "lon" in changes:
                record["geo_precision"] = "manual" if has_point(record) else None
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


class Refused(Exception):
    """Nominatim limita o blocca questo client: insistere peggiora le cose."""


def _query(params: dict) -> list | None:
    """Ricerca Nominatim grezza (top 5, solo Italia). Ritorna la lista dei risultati;
    None su errore temporaneo, distinto da 'zero risultati' perché non va cachato."""
    p = {**params, "format": "jsonv2", "limit": "5", "countrycodes": "it"}
    try:
        return json.loads(_get(f"{NOMINATIM_URL}?{urllib.parse.urlencode(p)}", timeout=30))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            raise Refused(f"HTTP {exc.code}") from None
        return None
    except (OSError, ValueError, http.client.HTTPException):   # anche risposte interrotte a metà
        return None


class Nominatim:
    """Client con cache su disco, 1 richiesta al secondo, che si ferma se il servizio rifiuta."""
    MAX_FAILURES = 3
    # Per i giri lunghi: attese dopo ogni errore di fila, poi ci si ferma. Le prime sono brevi
    # perché il server risponde spesso con errori isolati (nelle prove dal 5 al 25% delle volte).
    LONG_RUN_WAITS = (1, 5, 10, 30, 60, 300, 900)

    def __init__(self, cache_path: str | Path, pause: float, log=print, waits=(0,) * (MAX_FAILURES - 1)):
        self.path, self.pause, self.log = Path(cache_path), pause, log
        self.waits = waits  # attese in più dopo ogni errore di fila; finite quelle, ci si ferma
        self.cache = read_json(self.path) if self.path.exists() else {}
        self.pending = self.failures = self.asked = self.unanswered = 0
        self.started = time.time()
        self.refused = False

    @property
    def stopped(self) -> bool:
        return self.refused or self.failures > len(self.waits)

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
        if self.stopped:
            return []
        try:
            result = _query(params)
        except Refused:
            self.refused, result = True, None
        self.asked += 1
        time.sleep(self.pause if time.time() - self.started < DAY else SLOW_PAUSE)
        if result is None:  # nessuna risposta: niente cache, si ritenta alla prossima run
            self.failures += 1
            self.unanswered += 1
            if not self.stopped:
                time.sleep(self.waits[self.failures - 1])
            else:                 # insistere porterebbe al blocco dell'IP
                self.log("ATTENZIONE: Nominatim non risponde o rifiuta le richieste, smetto di "
                         "interrogarlo. Rilancia più tardi: il lavoro già fatto è in cache.")
            return []
        self.failures = 0
        # si tengono solo le coordinate: con tutta Italia la cache intera peserebbe decine di MB
        result = self.cache[key] = [{"lat": r["lat"], "lon": r["lon"]} for r in result]
        self.pending += 1
        if self.pending >= 50:  # scrittura a lotti: evita di riserializzare tutto a ogni query
            self.flush()
        return result


def _duration(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def geocode(records: list[dict], cache_path: str = "geocache.json", osm_path: str = "osm.json",
            pause: float = 1.0, log=print, census: Counter | None = None,
            all_streets: bool = False) -> list[dict]:
    """Geocoding a cascata, con livello di precisione per punto:
      1. scuola OSM (codice, indirizzo o nome) -> school: coordinate dell'edificio + osm_id
      2. indirizzo via Nominatim               -> street, se le richieste sono poche o con all_streets
      3. centro del comune da OSM              -> comune
    I passi 1 e 3 usano un unico scaricamento da OpenStreetMap, senza richieste per scuola.
    Il passo 2 procede per provincia e salva via via in cache: interrotto, riprende da lì."""
    index = osm.Index(osm.load(osm_path, USER_AGENT, read_json, write_json, log), census)
    # un giro di ore non deve finire per un minuto senza rete
    nominatim = (Nominatim(cache_path, pause, log, Nominatim.LONG_RUN_WAITS) if all_streets
                 else Nominatim(cache_path, pause, log))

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
    ask = all_streets or len(to_ask) <= MAX_NOMINATIM
    if to_ask:
        log(f"  cerco {len(to_ask)} indirizzi su Nominatim (al massimo 1 al secondo)" if ask else
            f"  {len(to_ask)} indirizzi da cercare, troppi per Nominatim (massimo {MAX_NOMINATIM}): "
            "uso il centro del comune. Per avere le strade filtra per provincia, oppure usa "
            "--strade da riga di comando (richiede ore).")
    missing.sort(key=lambda r: r["provincia"] or "")   # non cambia l'ordine di records
    provinces = list(dict.fromkeys(r["provincia"] for r in missing))
    logged = 0
    try:
        for record in missing:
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
            if ask and nominatim.asked >= logged + 50 and not nominatim.stopped:
                logged = nominatim.asked
                each = (time.time() - nominatim.started) / logged
                log(f"  indirizzi: {logged}/{len(to_ask)} · provincia "
                    f"{provinces.index(record['provincia']) + 1}/{len(provinces)} ({record['provincia']})"
                    f" · {_duration((len(to_ask) - logged) * each)} alla fine")
    finally:
        nominatim.flush()  # su interruzione non si perde la cache dell'ultimo lotto
    if nominatim.unanswered and not nominatim.stopped:
        log(f"  {nominatim.unanswered} ricerche senza risposta: rilancia lo stesso comando per ritentarle")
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
        apply_edits(records, opts.get("edits") or {})   # si cerca l'indirizzo corretto a mano
        geocode(records, cache_path=opts.get("cache", "geocache.json"),
                osm_path=opts.get("osm", "osm.json"), log=log,
                census=census if statali and paritarie else None,  # il conteggio vale solo se completo
                all_streets=opts.get("strade", False))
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
    parser.add_argument("--strade", action="store_true",
                        help=f"con --geocode: cerca tutte le strade, anche oltre {MAX_NOMINATIM} "
                             "(tutta Italia richiede ore; si può interrompere e riprendere)")
    parser.add_argument("--cache", default="geocache.json", help="file cache degli indirizzi")
    parser.add_argument("--osm", default="osm.json",
                        help="file cache di scuole e comuni OpenStreetMap")
    parser.add_argument("--modifiche", default="modifiche.json",
                        help="file con le modifiche manuali da riapplicare")
    parser.add_argument("-o", "--output", default="istituti.json",
                        help="file di output; il formato segue l'estensione: .json, .csv o .geojson")
    args = parser.parse_args(argv)
    if args.strade and not args.geocode:
        parser.error("--strade richiede --geocode")

    # nessun flag di sorgente => entrambe
    statali = args.statali or not (args.statali or args.paritarie)
    paritarie = args.paritarie or not (args.statali or args.paritarie)

    edits = load_edits(args.modifiche)
    records = build({
        "statali": statali, "paritarie": paritarie,
        "regione": args.regione, "provincia": args.provincia,
        "grado": args.grado, "livello": args.livello,
        "geocode": args.geocode, "strade": args.strade, "cache": args.cache, "osm": args.osm,
        "edits": edits,
    })
    touched = apply_edits(records, edits)
    if touched:
        print(f"Riapplicate le modifiche manuali a {touched} scuole ({args.modifiche})")
    write_output(args.output, records)
    count = len(records)
    if str(args.output).lower().endswith(".geojson"):
        count = sum(map(has_point, records))
        if count < len(records):
            hint = "" if args.geocode else " (le coordinate si aggiungono con --geocode)"
            print(f"Esclusi {len(records) - count} istituti senza coordinate{hint}")
    print(f"Scritti {count} istituti in {args.output}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("\nInterrotto: il file di output non è stato scritto. Gli indirizzi già cercati "
                 "sono in cache: rilancia lo stesso comando per riprendere.")
