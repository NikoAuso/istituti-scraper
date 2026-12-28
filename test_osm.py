"""Check dell'abbinamento con OpenStreetMap. Nessuna rete. Esegui: python test_osm.py"""

import json
import os
import tempfile
import time
import urllib.error
from collections import Counter
from pathlib import Path

import extract
import osm

BOX = {"minlat": 43.5, "minlon": 13.4, "maxlat": 43.7, "maxlon": 13.7}


def poi(i, name=None, lat=43.6, lon=13.5, amenity="school", **tags):
    if name:
        tags["name"] = name
    return {"type": "way", "id": i, "center": {"lat": lat, "lon": lon},
            "tags": {"amenity": amenity, **{k.replace("_", ":"): v for k, v in tags.items()}}}


def school(den, livello="primaria", indirizzo=None, codice="ANEE000001"):
    return {"codice": codice, "denominazione_estesa": extract.clean_name(den), "livello": livello,
            "indirizzo": indirizzo, "comune": "ANCONA", "codice_comune": "A271"}


def find(record, *pois, altre=()):
    comuni = [{"tags": {"name": "Ancona", "ref:catasto": "A271"}, "bounds": BOX}]
    data = osm.compact(comuni, list(pois))
    census = Counter((r["codice_comune"], r["livello"]) for r in (record, *altre))
    found = osm.Index(data, census).find(record)
    return found and found["id"]


def test_codice():
    r = school("X", codice="ANEE000001")
    assert find(r, poi(1, "Scuola Y"), poi(2, "Scuola Z", ref="ANAA000009;ANEE000001")) == "w2"
    # stesso codice su più plessi: vince la sede
    assert find(r, poi(1, "IC Y - plesso Z", ref="ANEE000001"), poi(2, "IC Y", ref="ANEE000001")) == "w2"
    # codice sbagliato in OSM: la scuola è in un altro comune
    assert find(r, poi(1, "Scuola Y", lat=45, ref="ANEE000001")) is None


def test_nome():
    r = school('"G. RODARI" - ANCONA')
    assert find(r, poi(1, "Scuola Primaria Gianni Rodari"), poi(2, "Scuola Primaria De Amicis")) == "w1"
    assert find(r, poi(1, "Liceo Rodari")) is None                                 # altro livello
    assert find(r, poi(1, "Scuola Primaria Rodari", lat=45)) is None               # fuori comune
    assert find(r, poi(1, "Scuola Primaria Rodari", addr_city="Falconara")) is None
    assert find(r, poi(1, "Scuola Primaria Rodari"),
                poi(2, "Scuola Primaria Rodari", lat=43.65)) is None               # ambiguo
    # un nome parziale non basta se la via è un'altra, o se è solo un nome di battesimo
    r = school('"G. RODARI"', indirizzo="VIA ROMA 1")
    assert find(r, poi(1, "Scuola Primaria Gianni Rodari", addr_street="Via Milano")) is None
    assert find(school("SANTA MARIA GORETTI"), poi(1, "Scuola Primaria Santa Maria")) is None


def test_comune_confinante():
    # rettangoli sovrapposti: la scuola è accanto al centro di Falconara, non di Ancona
    def comune(name, codice, lat, lon):
        return ({"tags": {"name": name, "ref:catasto": codice}, "bounds": BOX},
                {"type": "node", "id": 1, "lat": lat, "lon": lon, "tags": {"place": "town", "name": name}})
    ancona, falconara = comune("Ancona", "A271", 43.6, 13.5), comune("Falconara", "D472", 43.6, 13.65)
    r = school("RODARI")
    for lon, city, atteso in ((13.64, {}, None), (13.51, {}, "w1"), (13.64, {"addr_city": "Ancona"}, "w1")):
        scuola = poi(1, "Scuola Primaria Rodari", lon=lon, **city)
        data = osm.compact([ancona[0], falconara[0]], [ancona[1], falconara[1], scuola])
        found = osm.Index(data).find(r)
        assert (found and found["id"]) == atteso, (lon, city)


def test_nome_generico_non_abbina():
    altra = school("SCUOLA DELL'INFANZIA BRUNO MUNARI", "infanzia")
    r = school("SCUOLA DELL'INFANZIA PARITARIA IL QUADRIFOGLIO", "infanzia")
    assert find(r, poi(1, "Scuola dell'Infanzia"), altre=[altra]) is None


def test_indirizzo():
    r = school("PLESSO X", indirizzo="VIA GIUSEPPE VERDI N. 12")
    assert find(r, poi(1, "Scuola Y", addr_street="Via Verdi", addr_housenumber="12"),
                poi(2, "Scuola Z", addr_street="Via Verdi", addr_housenumber="40")) == "w1"


def test_unica_del_livello():
    r = school("ANCONA CAPOLUOGO")
    assert find(r, poi(1, "Scuola elementare"), poi(2, "Scuola media")) == "w1"
    assert find(r, poi(1, "Scuola elementare"), altre=[school("ALTRA")]) is None
    assert find(school("PLESSO ROSSI"), poi(1, "Scuola elementare Bianchi")) is None


def test_compact():
    place = {"type": "node", "id": 9, "lat": 43.55, "lon": 13.45, "tags": {"place": "town", "name": "Ancona"}}
    comuni = [{"tags": {"name": "Ancona", "ref:catasto": "A271"}, "bounds": BOX}]
    data = osm.compact(comuni, [place, poi(1, "Asilo nido Y"), poi(2, "Ex scuola X"), poi(3, "Scuola Z")])
    assert [s["id"] for s in data["scuole"]] == ["w3"]          # nidi ed ex scuole esclusi
    assert data["comuni"]["A271"]["centro"] == (43.55, 13.45)   # centro abitato, non del rettangolo


def test_cache_e_ripiego():
    path = Path(tempfile.mkdtemp()) / "osm.json"
    orig = osm._overpass

    def ko(*args):
        raise RuntimeError("occupato")

    def load():
        return osm.load(path, "test", extract.read_json, extract.write_json, lambda *a: None)
    try:
        osm._overpass = ko
        try:
            load()
            assert False, "atteso RuntimeError"
        except RuntimeError:
            pass
        extract.write_json(path, {"comuni": {}, "scuole": []})
        assert load() == {"comuni": {}, "scuole": []}           # recente: nessuna richiesta
        old = time.time() - (osm.MAX_AGE_DAYS + 1) * 86400
        os.utime(path, (old, old))
        assert load() == {"comuni": {}, "scuole": []}           # scaduta ma server giù: si usa
    finally:
        osm._overpass = orig


def test_overpass_riprova():
    class Answer:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return json.dumps(self.body).encode()

    busy = urllib.error.HTTPError("u", 504, "busy", {}, None)
    answers = [busy, osm.http.client.IncompleteRead(b"{"), Answer({"remark": "timeout", "elements": []}), Answer({"elements": [1]})]

    def urlopen(*args, **kwargs):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    orig = osm.urllib.request.urlopen
    try:
        osm.urllib.request.urlopen = urlopen
        assert osm._overpass("q", "ua", lambda *a: None, waits=(0, 0, 0)) == [1]
    finally:
        osm.urllib.request.urlopen = orig


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("Tutti i test passati.")
