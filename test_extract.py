"""Check del normalizzatore/parser/filtri. Nessuna rete. Esegui: python test_extract.py"""

import csv
import io
import json
import tempfile
from pathlib import Path

import extract

STATALE = {
    "ANNOSCOLASTICO": "202627", "AREAGEOGRAFICA": "CENTRO", "REGIONE": "MARCHE",
    "PROVINCIA": "ANCONA", "CODICESCUOLA": "ANPC010005",
    "DENOMINAZIONESCUOLA": 'LICEO CLASSICO "RINALDINI"',
    "INDIRIZZOSCUOLA": "VIA CANALE 1", "CAPSCUOLA": "60125",
    "CODICECOMUNESCUOLA": "A271", "DESCRIZIONECOMUNE": "ANCONA",
    "DESCRIZIONETIPOLOGIAGRADOISTRUZIONESCUOLA": "LICEO CLASSICO",
    "INDIRIZZOEMAILSCUOLA": "info@rinaldini.edu.it",
    "INDIRIZZOPECSCUOLA": "Non Disponibile", "SITOWEBSCUOLA": "  ",
}
PARITARIA = {  # schema ridotto: mancano codice/istituto di riferimento e caratteristica
    "ANNOSCOLASTICO": "202627", "REGIONE": "LIGURIA", "PROVINCIA": "GENOVA",
    "CODICESCUOLA": "GE1E02300P", "DENOMINAZIONESCUOLA": "IST. DON BOSCO",
    "INDIRIZZOSCUOLA": "VIA CRISTOFOLI 8", "CAPSCUOLA": "16151",
    "DESCRIZIONECOMUNE": "GENOVA",
    "DESCRIZIONETIPOLOGIAGRADOISTRUZIONESCUOLA": "SCUOLA PRIMARIA NON STATALE",
}


def csv_text(*rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def test_clean():
    assert extract.clean("Non Disponibile") is None
    assert extract.clean("  ") is None
    assert extract.clean(None) is None
    assert extract.clean("  VIA CANALE 1 ") == "VIA CANALE 1"


def test_normalize_statale():
    r = extract.normalize(STATALE, paritaria=False)
    assert r["codice"] == "ANPC010005"
    assert r["denominazione"] == 'LICEO CLASSICO "RINALDINI"'
    assert r["pec"] is None            # "Non Disponibile" -> null
    assert r["sito_web"] is None       # solo spazi -> null
    assert r["paritaria"] is False
    assert r["denominazione_estesa"] == "Liceo Classico Rinaldini"   # denominazione normalizzata
    assert r["lat"] is None and r["lon"] is None and r["osm_id"] is None  # geo sempre presenti, null senza geocode
    assert r["geo_precision"] is None


def test_clean_street():
    for raw, atteso in (("VIA TACCARI26", "VIA TACCARI 26"), ("VIA N. TOMMASEO N.5", "VIA TOMMASEO 5"),
                        ("VIA ROMA, S.N.C.", "VIA ROMA"), ("VIA ROMA SNC", "VIA ROMA"),
                        ("VIA XX SETTEMBRE 22/B", "VIA XX SETTEMBRE 22/B"),
                        ("VIA DELL'ASILO 10", "VIA DELL'ASILO 10"), ("V.LE INDIPENDENZA", "VIALE INDIPENDENZA"),
                        ("VIA S.VINCENZO 1", "VIA S. VINCENZO 1"), ("P.ZZA S. ANNA", "PIAZZA S. ANNA"),
                        ("VIA S. PERTINI 3", "VIA PERTINI 3"), ("VIA G.S. BACH", "VIA BACH"),
                        ("S.S. 115 KM 3", "SS 115 KM 3"), ("VIA S.D'ACQUISTO", "VIA D'ACQUISTO"),
                        ("V. LE ROMA", "VIALE ROMA"), ("P.ZA ROMA", "PIAZZA ROMA"), ("C/DA PIANO", "CONTRADA PIANO"),
                        ("PZZA ROMA", "PIAZZA ROMA"), ("V.ROMA 3", "VIA ROMA 3"), ("VIA C/O ASILO", "VIA C/O ASILO"),
                        ("SNC", None), (None, None)):
        assert extract.clean_street(raw) == atteso, raw


def test_normalize_paritaria_schema_ridotto():
    r = extract.normalize(PARITARIA, paritaria=True)
    assert r["paritaria"] is True
    assert r["comune"] == "GENOVA"
    assert r["codice_istituto_riferimento"] is None  # colonna assente -> null
    assert r["caratteristica"] is None


def test_livello():
    # etichette per tipo istituto -> tutte secondaria di II grado
    assert extract.livello("LICEO SCIENTIFICO") == "secondaria-ii"
    assert extract.livello("ISTITUTO SUPERIORE") == "secondaria-ii"
    assert extract.livello("IST PROF PER I SERVIZI COMMERCIALI") == "secondaria-ii"
    assert extract.livello("IST TEC COMMERCIALE E PER GEOMETRI") == "secondaria-ii"
    assert extract.livello("ISTITUTO D'ARTE") == "secondaria-ii"
    assert extract.livello("SCUOLA SEC. SECONDO GRADO NON STATALE") == "secondaria-ii"
    # livelli reali
    assert extract.livello("SCUOLA INFANZIA NON STATALE") == "infanzia"
    assert extract.livello("SCUOLA PRIMARIA") == "primaria"
    assert extract.livello("SCUOLA PRIMO GRADO") == "secondaria-i"
    assert extract.livello("ISTITUTO COMPRENSIVO") == "comprensivo"
    assert extract.livello("CENTRO TERRITORIALE") == "altro"
    assert extract.livello(None) is None


def test_matches():
    r = extract.normalize(STATALE, paritaria=False)
    assert extract.matches(r, "MARCHE", None, None)
    assert extract.matches(r, "marche", "ancona", "LICEO")  # grado grezzo, case-insensitive
    assert extract.matches(r, None, None, None, liv="secondaria-ii")
    assert not extract.matches(r, None, None, None, liv="infanzia")
    assert not extract.matches(r, "LAZIO", None, None)


def test_loose_match():
    # grafie MIUR abbreviate vs nomi estesi della UI
    assert extract._loose("FRIULI-VENEZIA G.", "FRIULI VENEZIA GIULIA")
    assert extract._loose("PESARO E URBINO", "PESARO")       # provincia parziale
    assert extract._loose("EMILIA ROMAGNA", "emilia romagna")
    assert not extract._loose("MARCHE", "LAZIO")
    assert extract._loose("VALLE D' AOSTA", "VALLE D'AOSTA")
    assert extract._loose("PESARO E URBINO", "URBINO")
    assert extract._loose("ENNA", "enna")
    assert not extract._loose("RAVENNA", "ENNA")             # solo da inizio parola
    assert not extract._loose(None, "ENNA")                  # un valore nullo non passa il filtro


def test_parse_csv():
    text = csv_text(STATALE)
    rows = extract.parse_csv(text, paritaria=False)
    assert len(rows) == 1
    assert rows[0]["denominazione"] == 'LICEO CLASSICO "RINALDINI"'  # virgolette CSV gestite
    assert rows[0]["regione"] == "MARCHE"


def test_load_validazione_input():
    # nessuna sorgente / provincia troppo corta -> errore chiaro, prima di toccare la rete
    for kwargs in ({"statali": False, "paritarie": False}, {"provincia": "AN"}):
        try:
            extract.load(**kwargs)
            assert False, f"atteso ValueError con {kwargs}"
        except ValueError:
            pass


OSM = {
    "comuni": {"A271": {"box": [43.5, 13.4, 43.7, 13.7], "centro": [43.6, 13.5]}},
    "scuole": [],
}


def run_geocode(records, query, tmp, **options):
    """geocode() senza rete: dati OSM fissi e risposte Nominatim simulate."""
    orig = extract._query, extract.osm.load
    logs = []
    try:
        extract._query, extract.osm.load = query, lambda *a: OSM
        extract.geocode(records, cache_path=tmp, pause=0, log=logs.append, **options)
    finally:
        extract._query, extract.osm.load = orig
    return logs


def test_geocode_strada_e_cache():
    tmp = Path(tempfile.mkdtemp()) / "cache.json"
    record = extract.normalize(STATALE, False)
    logs = run_geocode([record], lambda p: None, tmp)         # errore di rete -> comune, nessuna cache
    assert (record["geo_precision"], record["lat"]) == ("comune", 43.6)
    assert not tmp.exists()
    assert "1 ricerche senza risposta" in logs[-1]
    fuori, dentro = {"lat": "45", "lon": "9"}, {"lat": "43.61", "lon": "13.51"}
    run_geocode([record], lambda p: [fuori, dentro], tmp)   # strada omonima fuori comune scartata
    assert (record["geo_precision"], record["lat"]) == ("street", 43.61)
    assert extract.read_json(tmp) != {}
    run_geocode([record], lambda p: 1 / 0, tmp)        # seconda volta: dalla cache
    assert record["geo_precision"] == "street"


def test_nominatim_si_ferma():
    tmp = Path(tempfile.mkdtemp()) / "cache.json"
    records = [extract.normalize({**STATALE, "INDIRIZZOSCUOLA": f"VIA {i}"}, False) for i in range(20)]
    calls = []
    logs = run_geocode(records, lambda p: calls.append(p), tmp)      # rifiuta sempre
    assert len(calls) == extract.Nominatim.MAX_FAILURES
    assert any("Nominatim non risponde" in line for line in logs)
    orig = extract.MAX_NOMINATIM
    try:
        extract.MAX_NOMINATIM = 19
        calls.clear()
        run_geocode(records, lambda p: calls.append(p), tmp)         # troppi indirizzi: nessuna richiesta
        assert not calls and all(r["geo_precision"] == "comune" for r in records)
    finally:
        extract.MAX_NOMINATIM = orig


def test_strade_interrotte_e_riprese():
    tmp = Path(tempfile.mkdtemp()) / "cache.json"
    records = [extract.normalize({**STATALE, "PROVINCIA": p, "INDIRIZZOSCUOLA": f"VIA {i}"}, False)
               for i, p in enumerate(["B", "A"] * 60)]
    order = [r["indirizzo"] for r in records]
    calls = []

    def query(params, stop_at=None):
        if len(calls) == stop_at:
            raise KeyboardInterrupt
        calls.append(params["street"])
        return [{"lat": "43.61", "lon": "13.51", "display_name": "x" * 500}]

    orig = extract.MAX_NOMINATIM
    try:
        extract.MAX_NOMINATIM = 10                     # sopra soglia: si cerca solo con all_streets
        try:
            run_geocode(records, lambda p: query(p, 70), tmp, all_streets=True)
            assert False, "atteso KeyboardInterrupt"
        except KeyboardInterrupt:
            pass
        assert len(extract.read_json(tmp)) == 70       # niente perso, nemmeno l'ultimo lotto
        assert b"display_name" not in tmp.read_bytes()
        logs = run_geocode(records, query, tmp, all_streets=True)
    finally:
        extract.MAX_NOMINATIM = orig
    assert len(calls) == len(set(calls)) == 120        # nessuna richiesta ripetuta
    assert all(int(c.split()[1]) % 2 for c in calls[:60])   # prima tutta la provincia A
    assert any("indirizzi: 50/50 · provincia 2/2 (B)" in line for line in logs)
    assert [r["indirizzo"] for r in records] == order
    assert all(r["geo_precision"] == "street" for r in records)


def test_ritmo_nominatim():
    orig = extract._query, extract.time.sleep
    sleeps = []
    try:
        extract._query, extract.time.sleep = lambda p: None, sleeps.append
        client = extract.Nominatim(Path(tempfile.mkdtemp()) / "c.json", 1.0, lambda *a: None, (60, 600))
        for i in range(5):
            client.search({"street": str(i)})
        assert sleeps == [1.0, 60, 1.0, 600, 1.0]      # attese crescenti, poi si ferma
        extract._query = lambda p: []
        client.failures = 0
        client.started -= extract.DAY                  # oltre un giorno: 4 richieste al minuto
        client.search({"street": "x"})
        assert sleeps[-1] == 15

        def refuse(params):
            raise extract.Refused("HTTP 429")
        extract._query = refuse                        # rifiutato: si ferma subito, senza riprovare
        asked = client.asked
        client.search({"street": "y"})
        client.search({"street": "z"})
        assert client.stopped and client.asked == asked + 1
    finally:
        extract._query, extract.time.sleep = orig


def test_errori_http_nominatim():
    orig = extract._get
    try:
        def interrotta(url, timeout=0):
            raise extract.http.client.IncompleteRead(b"[")
        extract._get = interrotta
        assert extract._query({"q": "x"}) is None
        for code, refused in ((403, True), (429, True), (503, False), (629, False)):
            def get(url, timeout=0):
                raise extract.urllib.error.HTTPError(url, code, "x", {}, io.BytesIO())
            extract._get = get
            try:
                assert extract._query({"q": "x"}) is None and not refused
            except extract.Refused:
                assert refused
    finally:
        extract._get = orig


def fake_net(rows_by_prefix):
    """Sostituisce la rete: catalogo con tutti i dataset + un CSV per prefisso."""
    def get(url, timeout=0):
        if url == extract.AREA_URL:
            return " ".join(f"{prefix}20262720260901.csv" for prefix, _, _ in extract.SOURCES)
        prefix = url.rsplit("/", 1)[-1].rstrip("0123456789.csv")
        return rows_by_prefix[prefix]
    return get


def test_load_include_province_autonome():
    aosta = {**STATALE, "REGIONE": "VALLE D' AOSTA", "PROVINCIA": "AOSTA", "CODICESCUOLA": "AOPC01000A"}
    trento = {**PARITARIA, "REGIONE": "TRENTINO-ALTO ADIGE", "PROVINCIA": "TRENTO", "CODICESCUOLA": "TN1E001001"}
    orig = extract._get, extract.SOURCES
    try:
        extract.SOURCES = [(p, par, 1) for p, par, _ in orig[1]]
        extract._get = fake_net({
            "SCUANAGRAFESTAT": csv_text(STATALE), "SCUANAAUTSTAT": csv_text(aosta),
            "SCUANAGRAFEPAR": csv_text(PARITARIA), "SCUANAAUTPAR": csv_text(trento)})
        got = {r["codice"]: r["paritaria"] for r in extract.load(log=lambda *a: None)}
        assert got == {"ANPC010005": False, "AOPC01000A": False, "GE1E02300P": True, "TN1E001001": True}
        census = extract.Counter()
        solo = extract.load(paritarie=False, regione="VALLE D'AOSTA", log=lambda *a: None, census=census)
        assert census["A271", "secondaria-ii"] == 2           # conta anche le scuole filtrate via
        assert [r["codice"] for r in solo] == ["AOPC01000A"]
    finally:
        extract._get, extract.SOURCES = orig


def test_file_non_valido_rifiutato():
    orig = extract._get
    try:
        # pagina di errore al posto del CSV, poi CSV giusto ma troncato
        for body, atteso in (("<html>\n<body>manutenzione</body>\n</html>", "colonne mancanti"),
                             (csv_text(STATALE), "file incompleto")):
            extract._get = fake_net({"SCUANAGRAFESTAT": body})
            try:
                extract.load(paritarie=False, log=lambda *a: None)
                assert False, "atteso RuntimeError"
            except RuntimeError as exc:
                assert atteso in str(exc)
    finally:
        extract._get = orig


def test_json_utf8_atomico():
    path = Path(tempfile.mkdtemp()) / "x.json"
    extract.write_json(path, {"n": "Ospitalità"})
    assert "Ospitalità".encode("utf-8") in path.read_bytes()   # UTF-8 anche su Windows
    assert [p.name for p in path.parent.iterdir()] == ["x.json"]
    path.write_bytes('{"n": "Ospitalità"}'.encode("cp1252"))   # cache vecchia scritta su Windows
    assert extract.read_json(path) == {"n": "Ospitalità"}


def test_modifiche_riapplicate():
    path = Path(tempfile.mkdtemp()) / "modifiche.json"
    assert extract.load_edits(path) == {}
    extract.write_json(path, {"ANPC010005": {"cap": "00000", "lat": 43.6}, "ALTRO": {"cap": "1"}})
    records = [extract.normalize(STATALE, False), extract.normalize(PARITARIA, True)]
    assert extract.apply_edits(records, extract.load_edits(path)) == 1
    assert (records[0]["cap"], records[0]["lat"], records[1]["cap"]) == ("00000", 43.6, "16151")
    assert records[0]["geo_precision"] is None         # manca la longitudine
    extract.apply_edits(records, {"ANPC010005": {"lon": 13.5}})
    assert records[0]["geo_precision"] == "manual"


def test_indirizzo_corretto_a_mano_usato_dal_geocoding():
    orig = extract.load, extract._query, extract.osm.load, extract.time.sleep
    asked = []
    try:
        extract.load = lambda **k: [extract.normalize(STATALE, False)]
        extract.osm.load, extract.time.sleep = lambda *a: OSM, lambda s: None
        extract._query = lambda p: asked.append(p["street"]) or []
        extract.build({"geocode": True, "cache": str(Path(tempfile.mkdtemp()) / "c.json"),
                       "edits": {"ANPC010005": {"indirizzo": "VIA NUOVA 7"}}}, log=lambda *a: None)
    finally:
        extract.load, extract._query, extract.osm.load, extract.time.sleep = orig
    assert asked == ["VIA NUOVA 7"]


def test_latest_filename():
    html = "...SCUANAGRAFESTAT20242520250831.csv... SCUANAGRAFESTAT20262720260901.csv..."
    assert extract.latest_filename(html, "SCUANAGRAFESTAT") == "SCUANAGRAFESTAT20262720260901.csv"
    assert extract.latest_filename("niente", "SCUANAGRAFESTAT") is None


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("Tutti i test passati.")
