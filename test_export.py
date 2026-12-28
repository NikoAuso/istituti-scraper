"""Check degli export CSV e GeoJSON. Nessuna rete. Esegui: python test_export.py"""

import csv
import io
import json
import tempfile
from pathlib import Path

import extract
from export import csv_cell, to_csv, to_geojson

RECORDS = [
    {"codice": "A1", "denominazione": 'LICEO "ROSSI"; SEDE', "cap": "00100", "paritaria": False,
     "lat": 43.615, "lon": 13.518},
    {"codice": "B2", "denominazione": "Città", "cap": None, "paritaria": True, "lat": None, "lon": None},
]


def test_formula_injection():
    for raw, atteso in (("=1+1", "'=1+1"), ("+39 071", "'+39 071"), ("-VERDI-", "'-VERDI-"), ("@SUM(A1)", "'@SUM(A1)"),
                        ("  =1", "'=1"), ("\t=1", "'=1"), ("\r\n=1", "'=1"), ("＝1", "'＝1"),
                        ("x,=1", "x,'=1"), ("x; =1", "x;' =1"), ('"ROSSI" - SEDE', '"ROSSI" - SEDE'), ("x\n=1", "x =1"),
                        ("VIA A-B, 3", "VIA A-B, 3"), ("info@x.it", "info@x.it")):
        assert csv_cell(raw) == atteso, (raw, csv_cell(raw))
    assert csv_cell(-13.5) == "-13,5"      # un numero resta un numero


def test_csv():
    text = to_csv(RECORDS)
    assert text.startswith("\ufeffcodice;")
    rows = list(csv.DictReader(io.StringIO(text[1:]), delimiter=";"))
    assert rows[0] == {"codice": "A1", "denominazione": 'LICEO "ROSSI"; SEDE', "cap": "00100",
                       "paritaria": "false", "lat": "43,615", "lon": "13,518"}
    assert (rows[1]["cap"], rows[1]["paritaria"], rows[1]["lat"]) == ("", "true", "")


def test_geojson():
    data = json.loads(to_geojson(RECORDS))
    assert data["type"] == "FeatureCollection"
    feature, = data["features"]            # senza coordinate non c'è il punto
    assert feature["id"] == "A1"
    assert feature["geometry"] == {"type": "Point", "coordinates": [13.518, 43.615]}
    assert "lat" not in feature["properties"] and feature["properties"]["cap"] == "00100"


def test_formato_dall_estensione():
    folder = Path(tempfile.mkdtemp())
    for name in ("x.csv", "x.GeoJSON", "x.json"):
        extract.write_output(folder / name, RECORDS)
    assert (folder / "x.csv").read_bytes() == to_csv(RECORDS).encode("utf-8")
    assert json.loads((folder / "x.GeoJSON").read_text("utf-8"))["type"] == "FeatureCollection"
    assert json.loads((folder / "x.json").read_text("utf-8")) == RECORDS


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("Tutti i test passati.")
