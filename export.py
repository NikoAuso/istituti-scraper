"""Export degli istituti in CSV (per Excel) e GeoJSON (per le mappe).

index.html ha le stesse funzioni in JavaScript, per esportare la tabella filtrata anche
senza server: se cambi una regola qui, cambiala anche lì.
"""

from __future__ import annotations

import csv
import io
import json
import re

# Excel esegue come formula una cella che inizia con uno di questi caratteri (anche nella
# forma a larghezza piena). Si controlla pure dopo un separatore: un Excel non italiano
# divide le celle sulla virgola, e lì ne comincerebbe un'altra.
FORMULA = re.compile(r"(^|[,;])(?=\s*[=+\-@＝＋－＠])")


def csv_cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value).replace(".", ",")     # con il punto Excel italiano legge 43.615 come 43615
    text = re.sub(r"[\t\r\n]+", " ", str(value)).strip()
    return FORMULA.sub(r"\1'", text)


def to_csv(records: list[dict]) -> str:
    """CSV per Excel in italiano: separatore `;`, virgola decimale, BOM per gli accenti."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    fields = list(records[0]) if records else []
    writer.writerow(fields)
    writer.writerows([csv_cell(r.get(f)) for f in fields] for r in records)
    return "\ufeff" + out.getvalue()


def has_point(record: dict) -> bool:
    return record.get("lat") is not None and record.get("lon") is not None


def to_geojson(records: list[dict]) -> str:
    """Un punto per ogni istituto con coordinate; gli altri non si possono disegnare."""
    features = [{
        "type": "Feature",
        "id": r["codice"],
        "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},   # prima la longitudine
        "properties": {k: v for k, v in r.items() if k not in ("lat", "lon")},
    } for r in records if has_point(r)]
    return json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False)
