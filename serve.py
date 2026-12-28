#!/usr/bin/env python3
"""Server locale per pilotare l'estrazione da interfaccia web e modificare il JSON.

Avvio:  python serve.py   ->   http://127.0.0.1:8000
Solo libreria standard. Fa da ponte tra index.html ed extract.py:
  POST /extract  {opzioni}  -> esegue l'estrazione, scrive istituti.json, ritorna i record
  POST /save     {codice: {campo: valore}} -> salva le modifiche in modifiche.json e le
                               applica a istituti.json; ogni /extract le riapplica
  GET  /istituti.json       -> l'ultimo JSON generato
  GET  /progress            -> log dell'estrazione in corso (polling dalla UI)
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import extract

HERE = Path(__file__).parent
OUTPUT = HERE / "istituti.json"
EDITS = HERE / "modifiche.json"
CACHE = HERE / "geocache.json"
OSM = HERE / "osm.json"
PORT = 8000
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}  # difesa DNS rebinding / CSRF cross-origin
MAX_BODY = 5 * 1024 * 1024
FILES = threading.Lock()       # modifiche.json e istituti.json cambiano insieme
EXTRACTING = threading.Lock()  # una estrazione alla volta (anche per il limite di Nominatim)
PROGRESS: list[str] = []  # log dell'estrazione in corso, letto dalla UI via GET /progress


class BadRequest(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _check_edits(payload) -> dict:
    if not isinstance(payload, dict):
        raise BadRequest(400, "atteso un oggetto {codice: {campo: valore}}")
    for codice, changes in payload.items():
        if not isinstance(changes, dict):
            raise BadRequest(400, f"modifiche non valide per {codice}")
        for field, value in changes.items():
            if field not in extract.EDITABLE_FIELDS:
                raise BadRequest(400, f"campo non modificabile: {field}")
            numeric = field in ("lat", "lon")
            # l'intervallo esclude anche NaN e Infinity, che il browser non saprebbe rileggere
            valid = (isinstance(value, (int, float)) and not isinstance(value, bool)
                     and abs(value) <= (90 if field == "lat" else 180) if numeric else isinstance(value, str))
            if value is not None and not valid:
                raise BadRequest(400, f"valore non valido per {field}")
    return payload


def save_edits(changes: dict) -> None:
    with FILES:
        edits = extract.load_edits(EDITS)
        for codice, fields in changes.items():
            edits.setdefault(codice, {}).update(fields)
        extract.write_json(EDITS, edits, indent=1)  # prima le modifiche: sono l'originale
        if OUTPUT.exists():
            records = extract.read_json(OUTPUT)
            extract.apply_edits(records, edits)
            extract.write_json(OUTPUT, records, indent=1)


def run_extract(payload: dict) -> list[dict]:
    PROGRESS.clear()

    def log(msg):
        print(msg)
        PROGRESS.append(str(msg))

    records = extract.build({
        "statali": payload.get("statali", True),
        "paritarie": payload.get("paritarie", True),
        "regione": payload.get("regione") or None,
        "provincia": payload.get("provincia") or None,
        "livello": payload.get("livello") or None,
        "grado": payload.get("grado") or None,
        "geocode": payload.get("geocode", False),
        "cache": str(CACHE),
        "osm": str(OSM),
        "edits": extract.load_edits(EDITS),
    }, log=log)
    with FILES:
        extract.apply_edits(records, extract.load_edits(EDITS))
        extract.write_json(OUTPUT, records, indent=1)
    return records


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body, ctype: str = "application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")   # clickjacking: niente iframe da altri siti
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def _origin_ok(self) -> bool:
        # blocca Host non locali (DNS rebinding) e POST cross-origin (CSRF). L'origine deve
        # coincidere anche nella porta: un'altra app su localhost:3000 non è fidata.
        host = self.headers.get("Host", "")
        if host.split(":")[0] not in ALLOWED_HOSTS:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin == f"http://{host}"

    def _json_body(self):
        # application/json obbliga il browser al preflight CORS, che qui non è mai concesso
        if self.headers.get_content_type() != "application/json":
            raise BadRequest(415, "Content-Type deve essere application/json")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise BadRequest(411, "Content-Length mancante o non valido") from None
        if length < 0:
            raise BadRequest(400, "Content-Length non valido")
        if length > MAX_BODY:
            raise BadRequest(413, "richiesta troppo grande")
        try:
            return json.loads(self.rfile.read(length))
        except ValueError:
            raise BadRequest(400, "JSON non valido") from None

    def do_GET(self):
        if not self._origin_ok():
            self._send(403, {"error": "forbidden"})
            return
        if self.path in ("/", "/index.html"):
            self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path.startswith("/istituti.json"):
            self._send(200, OUTPUT.read_bytes() if OUTPUT.exists() else b"[]")
        elif self.path == "/progress":
            self._send(200, {"lines": PROGRESS})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._origin_ok():
            self._send(403, {"error": "forbidden"})
            return
        try:
            payload = self._json_body()
            if self.path == "/extract":
                if not isinstance(payload, dict):
                    raise BadRequest(400, "atteso un oggetto con le opzioni")
                if not EXTRACTING.acquire(blocking=False):
                    raise BadRequest(409, "un'altra estrazione è già in corso")
                try:
                    records = run_extract(payload)
                finally:
                    EXTRACTING.release()
                self._send(200, {"count": len(records), "records": records})
            elif self.path == "/save":
                changes = _check_edits(payload)
                save_edits(changes)
                self._send(200, {"ok": True, "count": len(changes)})
            else:
                self._send(404, {"error": "not found"})
        except BadRequest as exc:
            self._send(exc.code, {"error": str(exc)})
        except Exception as exc:  # errori di rete/catalogo/JSON mostrati nella UI
            self._send(500, {"error": str(exc)})

    def log_message(self, *args):  # silenzia il log di default per richiesta
        pass


def main():
    print(f"istituti-scraper -> http://127.0.0.1:{PORT}  (Ctrl+C per fermare)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
