"""Scuole e comuni italiani da OpenStreetMap, per il geocoding senza una richiesta a scuola.

Due sole interrogazioni a un server Overpass scaricano tutte le scuole mappate e tutti i
comuni d'Italia; l'abbinamento con l'anagrafe MIUR avviene poi in locale.
Dati © OpenStreetMap contributors, licenza ODbL. Solo libreria standard.
"""

from __future__ import annotations

import http.client
import json
import math
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

OVERPASS_URL = "https://overpass.private.coffee/api/interpreter"
MAX_AGE_DAYS = 30
_ITALIA = '[out:json][timeout:240];area["ISO3166-1"="IT"][admin_level=2]->.i;'
QUERY_COMUNI = _ITALIA + "rel[boundary=administrative][admin_level=8](area.i);out tags bb qt;"
QUERY_SCUOLE = _ITALIA + ('nwr[amenity~"^(school|kindergarten|college)$"](area.i);out tags center qt;'
                          'node[place~"^(city|town|village)$"](area.i);out tags center qt;')

# Parole che descrivono il tipo di scuola o l'indirizzo: non distinguono una scuola dall'altra.
GENERIC = set("""
SCUOLA SCUOLE ISTITUTO ISTITUTI STATALE STATALI PARITARIA PARITARIO PARIFICATA COMUNALE PRIVATA
PUBBLICA PRIMARIA PRIMARIE ELEMENTARE ELEMENTARI MATERNA MATERNE INFANZIA ASILO MEDIA MEDIE
SECONDARIA PRIMO SECONDO GRADO SUPERIORE SUPERIORI ISTRUZIONE COMPRENSIVO OMNICOMPRENSIVO LICEO
SCIENTIFICO CLASSICO ARTISTICO LINGUISTICO MUSICALE TECNICO TECNICA PROFESSIONALE COMMERCIALE
INDUSTRIALE GEOMETRI ECONOMICO TECNOLOGICO AGRARIO ALBERGHIERO SERVIZI SOCIALI CIRCOLO DIDATTICO
DIREZIONE DIDATTICA PLESSO SEDE SUCCURSALE CENTRALE CENTRO CAPOLUOGO SEZIONE STACCATA ASSOCIATA
CORSO SERALE FRAZIONE FRAZ LOC LOCALITA VIA VIALE PIAZZA DEL DELLA DEI DELLE DELLO DEGLI DAL DALLA
ALLA DELL DALL ALL NELL NELLA SUL SULLA PER CON GLI NIDO POLO SCOLASTICO PRIM INF SEC ELEM MAT IST COMPR STAT PROV PROVINCIALE CPIA
ADULTI SCIENZE UMANE APPLICATE ENOGASTRONOMIA OSPITALITA ARTIGIANATO INDUSTRIA III SMS IIS ISIS
ITIS ITC ITG IPSIA IPSSAR SANTO NAZIONALE CONVITTO NON
MONSIGNOR MONS PROF TERRITORIALE PERMANENTE COOPERATIVA ALBERGHIERI RISTORAZIONE AGRICOLTURA
AMBIENTE SVILUPPO RURALE SRL
""".split())
# Da sole non bastano: "Santa Maria" non è per forza "Santa Maria Goretti".
WEAK = set("""
SAN SANTA SANTI SANT DON SUOR PADRE MADRE MARIA GIUSEPPE ANTONIO MARCO PIO LUCIA NICOLA FRANCESCO
PAOLO GIOVANNI ANNA FILIPPO UMBERTO LUIGI PIETRO CARLO MICHELE VITO MARTINO LORENZO TERESA RITA
""".split())
STREET_TYPES = {"VIA", "VIALE", "PIAZZA", "PIAZZALE", "CORSO", "LARGO", "LOC", "FRAZ", "SNC",
                "DEL", "DELLA", "DEI", "DELLE"}
LEVEL_NAMES = [
    ("infanzia", r"INFANZIA|MATERN|ASILO|\bINF\b"),
    ("primaria", r"PRIMARI|ELEMENTAR|\bPRIM\b"),
    ("secondaria-i", r"\bMEDI[AE]\b|PRIMO GRADO|\bI GRADO|1 GRADO|\bSMS\b"),
    ("secondaria-ii", r"LICEO|TECNIC|PROFESSIONAL|SUPERIOR|SECONDO GRADO|\bII GRADO|"
                      r"\bI ?T ?I ?S\b|\bI ?I ?S\b|\bITC\b|IPSIA"),
    ("comprensivo", r"COMPRENSIV|\bI ?C\b"),
]
ISCED = {"0": "infanzia", "1": "primaria", "2": "secondaria-i", "3": "secondaria-ii"}
SAME_PLACE_M = 300  # POI più vicini di così sono la stessa sede (edifici o ingressi diversi)


# --- pure (testabili senza rete) ------------------------------------------

def words(text: str | None) -> list[str]:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.findall(r"[A-Z0-9]+", plain.upper())


def _proper(text: str | None, drop: set) -> frozenset:
    """Le sole parole che identificano la scuola: 'I.C. "A. MORO" - BARI' -> {MORO}."""
    return frozenset(w for w in words(text) if len(w) > 2 and w not in GENERIC and w not in drop)


def _street(text: str | None) -> frozenset:
    return frozenset(w for w in words(text)
                     if len(w) > 2 and not w.isdigit() and w not in STREET_TYPES)


def _similar(a: frozenset, b: frozenset) -> bool:
    return bool(a and b) and (a <= b or b <= a)


def _numbers(text: str | None) -> set:
    return set(re.findall(r"\d+", text or ""))


def _distance(a: dict, b: dict) -> float:
    dy = (a["lat"] - b["lat"]) * 111320
    dx = (a["lon"] - b["lon"]) * 111320 * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, dy)


def _levels(tags: dict) -> set:
    name = " ".join(words(tags.get("name")))
    out = {level for level, pattern in LEVEL_NAMES if re.search(pattern, name)}
    out |= {ISCED[d] for d in re.findall(r"\d", tags.get("isced:level", "")) if d in ISCED}
    if tags.get("amenity") == "kindergarten":
        out.add("infanzia")
    return out


def _usable(tags: dict) -> bool:
    name = " ".join(words(tags.get("name")))
    return not (re.search(r"\bNID[OI]\b|\bEX\b", name)
                or any(k.startswith(("disused", "abandoned")) for k in tags))


def compact(comuni: list, scuole: list) -> dict:
    """Riduce le risposte Overpass ai soli dati utili (da ~13 MB a pochi MB)."""
    out = {"comuni": {}, "scuole": []}
    places = defaultdict(list)
    for e in scuole:
        tags, point = e.get("tags", {}), e.get("center", e)
        if "lat" not in point:
            continue
        if "amenity" not in tags:
            for name in {tags.get("name"), tags.get("name:it")}:
                places[" ".join(words(name))].append((point["lat"], point["lon"]))
        elif _usable(tags):
            refs = f"{tags.get('ref', '')} {tags.get('ref:miur', '')}".upper()
            out["scuole"].append({
                "id": f"{e['type'][0]}{e['id']}", "lat": point["lat"], "lon": point["lon"],
                "nome": tags.get("name"), "livelli": sorted(_levels(tags)),
                "codici": re.findall(r"\b[A-Z]{2}[A-Z0-9]{8}\b", refs),
                "via": tags.get("addr:street"), "civico": tags.get("addr:housenumber"),
                "citta": tags.get("addr:city"),
            })
    for e in comuni:
        tags, b = e.get("tags", {}), e.get("bounds")
        codice = tags.get("ref:catasto")
        if not codice or not b:
            continue
        box = [b["minlat"], b["minlon"], b["maxlat"], b["maxlon"]]
        mid = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        names = {" ".join(words(tags.get(k))) for k in ("name", "name:it")} - {""}
        # il centro abitato omonimo; il centro del rettangolo può cadere in mezzo ai campi
        inside = [p for n in names for p in places.get(n, []) if _inside(box, *p)]
        center = min(inside, key=lambda p: math.dist(p, mid)) if inside else None
        out["comuni"][codice] = {"box": box, "centro": center}
    return out


def _inside(box: list, lat: float, lon: float) -> bool:
    return box[0] <= lat <= box[2] and box[1] <= lon <= box[3]


def _cells(box: list):
    """Le celle da 0,1 gradi coperte dal rettangolo (indice spaziale)."""
    for y in range(int(box[0] * 10), int(box[2] * 10) + 1):
        for x in range(int(box[1] * 10), int(box[3] * 10) + 1):
            yield y, x


class Index:
    """Ricerca delle scuole OSM per codice meccanografico e per comune."""

    def __init__(self, data: dict, census: Counter | None = None):
        self.comuni = data["comuni"]
        self.by_code = defaultdict(list)
        self.grid = defaultdict(list)
        self._cache: dict = {}
        for s in data["scuole"]:
            for code in s["codici"]:
                self.by_code[code].append(s)
            self.grid[int(s["lat"] * 10), int(s["lon"] * 10)].append(s)
        # quante scuole ha il MIUR per (codice_comune, livello), prima di ogni filtro
        self.census = census or Counter()

        self.boxes = defaultdict(list)
        for code, comune in self.comuni.items():
            for cell in _cells(comune["box"]):
                self.boxes[cell].append(code)

    def _belongs(self, code: str, s: dict) -> bool:
        """I rettangoli dei comuni si sovrappongono: una scuola molto più vicina al centro di
        un altro comune (meno della metà della distanza) è quasi certamente di quello."""
        def far(comune: dict) -> float:
            box = comune["box"]
            lat, lon = comune["centro"] or ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            return _distance(s, {"lat": lat, "lon": lon})
        limit = far(self.comuni[code]) / 2
        return not any(far(self.comuni[other]) < limit
                       for other in self.boxes[int(s["lat"] * 10), int(s["lon"] * 10)]
                       if other != code and self.inside(other, s["lat"], s["lon"]))

    def inside(self, codice_comune: str | None, lat: float, lon: float) -> bool:
        comune = self.comuni.get(codice_comune)
        return comune is None or _inside(comune["box"], lat, lon)

    def center(self, codice_comune: str | None):
        return (self.comuni.get(codice_comune) or {}).get("centro")

    def _candidates(self, record: dict) -> list[dict]:
        code = record["codice_comune"]
        if code not in self._cache:
            found, comune = [], self.comuni.get(code)
            if comune:
                box, name = comune["box"], words(record["comune"])
                for cell in _cells(box):
                    # il rettangolo sconfina nei comuni vicini: addr:city, se c'è, decide
                    found += [s for s in self.grid.get(cell, [])
                              if _inside(box, s["lat"], s["lon"])
                              and (words(s["citta"]) == name if s["citta"]
                                   else self._belongs(code, s))]
            self._cache[code] = found
        return self._cache[code]

    def find(self, record: dict) -> dict | None:
        """La scuola OSM corrispondente, o None se manca o se la scelta è ambigua."""
        exact = [s for s in self.by_code.get(record["codice"], [])
                 if self.inside(record["codice_comune"], s["lat"], s["lon"])]
        if exact:  # più plessi possono avere lo stesso codice: la sede non è un "plesso"
            return min(exact, key=lambda s: "PLESSO" in words(s["nome"]))
        level = record["livello"]
        drop = set(words(record["comune"]))
        name = _proper(record["denominazione_estesa"], drop)
        street, numbers = _street(record["indirizzo"]), _numbers(record["indirizzo"])
        candidates = self._candidates(record)
        ranked = []
        for s in candidates:
            levels = set(s["livelli"])
            same_level = level in levels
            if levels and not same_level and level not in ("altro", None) and not (
                    level == "comprensivo" and levels != {"secondaria-ii"}):
                continue
            same_street = _similar(street, _street(s["via"]))
            other = _proper(s["nome"], drop)
            if same_street and numbers & _numbers(s["civico"]):
                score = 5.0
            elif name and name == other:
                score = 4.0 if same_level else 3.0
            elif _similar(name, other) and (same_street or (
                    not (name & other <= WEAK) and not (street and _street(s["via"])))):
                score = 2.0  # nome parziale: vale solo se nulla lo smentisce
            elif same_street and same_level:
                score = 1.0
            else:
                continue
            ranked.append((score + 0.5 * same_street, s))
        if ranked:
            top = max(score for score, _ in ranked)
            best = [s for score, s in ranked if score == top]
            return best[0] if all(_distance(best[0], s) <= SAME_PLACE_M for s in best) else None
        # un'unica scuola di quel livello sia per il MIUR sia per OSM: è quella
        if level and self.census[record["codice_comune"], level] == 1:
            only = [s for s in candidates if level in s["livelli"]]
            # se entrambe hanno un nome proprio, qui è già noto che non coincide
            if len(only) == 1 and not (name and _proper(only[0]["nome"], drop)):
                return only[0]
        return None


# --- rete e cache ----------------------------------------------------------

def _overpass(query: str, user_agent: str, log=print, waits=(15, 30, 30, 60, 60, 120)) -> list:
    """Il server pubblico risponde spesso 'occupato' (429/504): si attende e si riprova."""
    body = urllib.parse.urlencode({"data": query}).encode()
    for wait in (*waits, None):
        try:
            request = urllib.request.Request(OVERPASS_URL, body, {"User-Agent": user_agent})
            with urllib.request.urlopen(request, timeout=300) as response:
                answer = json.loads(response.read().decode("utf-8"))
            if answer.get("remark"):  # timeout o memoria esaurita: elenco incompleto
                raise ValueError(answer["remark"])
            return answer["elements"]
        except (OSError, ValueError, http.client.HTTPException) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in (429, 502, 503, 504):
                raise RuntimeError(f"OpenStreetMap ha rifiutato la richiesta: {exc}") from exc
            if wait is None:
                raise RuntimeError(f"OpenStreetMap non disponibile ({exc}): riprova tra qualche "
                                   "minuto, oppure estrai senza geocoding") from exc
            log(f"  server OpenStreetMap occupato, riprovo tra {wait} secondi")
            time.sleep(wait)
    raise AssertionError("irraggiungibile")


def load(cache_path: str | Path, user_agent: str, read_json, write_json, log=print) -> dict:
    """I dati OSM dalla cache, riscaricati se più vecchi di MAX_AGE_DAYS."""
    path = Path(cache_path)
    cached = path.exists()
    if cached and time.time() - path.stat().st_mtime < MAX_AGE_DAYS * 86400:
        return read_json(path)
    try:
        log("Scarico scuole e comuni da OpenStreetMap (qualche minuto, poi restano in cache)")
        data = compact(_overpass(QUERY_COMUNI, user_agent, log),
                       _overpass(QUERY_SCUOLE, user_agent, log))
        if len(data["comuni"]) < 7000 or len(data["scuole"]) < 15000:
            raise RuntimeError("dati OpenStreetMap incompleti")
    except RuntimeError as exc:
        if not cached:
            raise
        log(f"  {exc}. Uso i dati già in cache, più vecchi di {MAX_AGE_DAYS} giorni")
        return read_json(path)
    write_json(path, data)
    return data
