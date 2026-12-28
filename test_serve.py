"""Check del server locale: origine, validazione, modifiche conservate. Esegui: python test_serve.py"""

import http.client
import json
import tempfile
import threading
from pathlib import Path

import extract
import serve

TMP = Path(tempfile.mkdtemp())
serve.OUTPUT, serve.EDITS, serve.CACHE = TMP / "istituti.json", TMP / "modifiche.json", TMP / "cache.json"
SERVER = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
HOST = f"localhost:{SERVER.server_port}"


def post(path, body, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", SERVER.server_port, timeout=10)
    data = body if isinstance(body, (str, bytes)) else json.dumps(body)
    conn.request("POST", path, data, {"Host": HOST, "Content-Type": "application/json", **headers})
    response = conn.getresponse()
    return response.status, json.loads(response.read())


def official():
    return [{"codice": "A", "cap": "1", "lat": None}, {"codice": "B", "cap": "2", "lat": None}]


def test_origine():
    assert post("/save", {}, Origin=f"http://{HOST}")[0] == 200
    assert post("/save", {})[0] == 200                                         # client non browser
    for origin in ("http://localhost:3000", "http://evil.example", "null", f"https://{HOST}"):
        assert post("/save", {}, Origin=origin)[0] == 403, origin
    assert post("/save", {}, Host="evil.example")[0] == 403                    # DNS rebinding


def test_niente_iframe():
    conn = http.client.HTTPConnection("127.0.0.1", SERVER.server_port, timeout=10)
    conn.request("GET", "/", headers={"Host": HOST})
    response = conn.getresponse()
    assert response.status == 200 and b"<!doctype html>" in response.read()
    assert response.getheader("X-Frame-Options") == "DENY"
    assert response.getheader("Content-Security-Policy") == "frame-ancestors 'none'"


def test_corpo_non_valido():
    assert post("/save", {}, **{"Content-Type": "text/plain"})[0] == 415       # form cross-origin
    assert post("/save", {}, **{"Content-Length": "-1"})[0] == 400
    assert post("/save", b"", **{"Content-Length": str(serve.MAX_BODY + 1)})[0] == 413
    assert post("/save", "{rotto")[0] == 400
    for payload in ([], {"A": 1}, {"A": {"codice": "Z"}}, {"A": {"ignoto": "x"}},
                    {"A": {"lat": "43"}}, {"A": {"cap": {}}}):
        assert post("/save", payload)[0] == 400, payload
    for number in ("NaN", "Infinity", "1e999", "91"):
        assert post("/save", '{"A": {"lat": %s}}' % number)[0] == 400, number


def test_genera_conserva_le_modifiche():
    orig = extract.build
    try:
        extract.build = lambda opts, log: official()
        assert post("/extract", {})[0] == 200
        assert post("/save", {"A": {"cap": "99", "lat": 43.6}}) == (200, {"ok": True, "count": 1})
        assert post("/save", {"A": {"cap": "98"}})[0] == 200                   # si sommano
        for records in (extract.read_json(serve.OUTPUT), post("/extract", {})[1]["records"],
                        extract.read_json(serve.OUTPUT)):
            assert records == [{"codice": "A", "cap": "98", "lat": 43.6, "geo_precision": None}, official()[1]]
    finally:
        extract.build = orig


def test_estrazione_fallita_non_tocca_il_json():
    orig = extract.build
    extract.write_json(serve.OUTPUT, official())

    def fail(opts, log):
        raise RuntimeError("file incompleto")
    try:
        extract.build = fail
        assert post("/extract", {}) == (500, {"error": "file incompleto"})
        assert extract.read_json(serve.OUTPUT) == official()
    finally:
        extract.build = orig


def test_una_estrazione_alla_volta():
    with serve.EXTRACTING:
        assert post("/extract", {})[0] == 409


if __name__ == "__main__":
    threading.Thread(target=SERVER.serve_forever, daemon=True).start()
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("Tutti i test passati.")
