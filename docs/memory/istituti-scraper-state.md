---
name: istituti-scraper-state
description: Stato di istituti-scraper dopo la riscrittura completa (estrattore open-data MIUR)
metadata: 
  node_type: memory
  type: project
  originSessionId: 75d88076-6c66-476f-86dd-50bb451b824b
---

Repo GitHub `NikoAuso/istituti-scraper`. Il 2026-07-25 riscritto completamente da zero.

**Cos'è ora:** estrattore dell'anagrafe scuole italiane dai dati aperti ufficiali del Ministero (`dati.istruzione.it`, dataset `SCUANAGRAFESTAT` + `SCUANAGRAFEPAR`), scaricati direttamente dal sito del Ministero — niente più scraping HTML. Solo Python stdlib, zero dipendenze:
- `extract.py` — CLI: scarica statali+paritarie (risolve da solo l'ultimo anno), normalizza in JSON pulito, filtri `--regione/--provincia/--livello/--grado`, `--geocode` opzionale; `--strade` cerca le strade di tutta Italia (molte ore, riprendibile). Riapplica le modifiche manuali di `modifiche.json`.
- `osm.py` — scuole e comuni da OpenStreetMap (Overpass, cache 30 giorni) e abbinamento con l'anagrafe; Nominatim solo per gli indirizzi rimasti.
- `serve.py` — server locale stdlib che pilota l'estrazione da UI e salva le modifiche (guardie Host/Origin anti DNS-rebinding/CSRF).
- `cleaning.py` — pulizia di nomi (sigle, abbreviazioni) e siti web.
- `export.py` — CSV (protetto dalla formula injection) e GeoJSON; stesse regole in JS in `index.html`.
- `index.html` — tabella editabile a file unico.
- `test_extract.py`, `test_serve.py`, `test_osm.py`, `test_cleaning.py`, `test_export.py` — check offline, eseguiti in CI (`tests.yml`) su Linux e Windows. `pages.yml` pubblica l'anteprima con le sole Marche.

**Note sui dati reali** (utili se ci si torna): campo `PROVINCIA` = nome esteso (`ANCONA`, non `AN`); regioni con grafie abbreviate (`FRIULI-VENEZIA G.`) → match tollerante in `extract._loose`; Valle d'Aosta, Trento e Bolzano sono in dataset separati dello stesso catalogo (`SCUANAAUTSTAT`, `SCUANAAUTPAR`); il campo grado grezzo ha ~45 etichette → aggiunto campo derivato `livello` (infanzia/primaria/secondaria-i/secondaria-ii/comprensivo/altro).

**Nominatim:** nei giri lunghi una parte delle richieste (5-25%) torna con un errore isolato (HTTP 629) e va ritentata; 403 e 429 sono rifiuti veri, ci si ferma.
