# istituti-scraper

[![Tests](https://github.com/NikoAuso/istituti-scraper/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/NikoAuso/istituti-scraper/actions/workflows/tests.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Python](https://img.shields.io/badge/Python-3.8%2B-blue.svg)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen.svg)

Estrae l'anagrafe di **tutte le scuole italiane** dai dati aperti ufficiali del Ministero
(Portale Unico dei Dati della Scuola, [dati.istruzione.it](https://dati.istruzione.it)) e
produce un **JSON pulito**, oppure un CSV o un GeoJSON. CLI + interfaccia web, solo Python standard library.

## Caratteristiche

- **Fonte ufficiale, diretta** — scarica i CSV del Ministero, nessuno scraping di pagine HTML: copertura nazionale (Valle d'Aosta, Trento e Bolzano comprese), dato autorevole e stabile.
- **Statali + paritarie**, con filtri per regione, provincia, livello e grado.
- **Campo `livello` derivato** — riconduce le ~45 etichette grezze MIUR a un livello sintetico, così le superiori sono individuabili nonostante nel dato grezzo siano elencate per tipo (`LICEO SCIENTIFICO`, `IST PROF…`).
- **Nomi normalizzati** — campo `denominazione_estesa` con sigle espanse (`I.C.`→Istituto Comprensivo, `L.`→Liceo…), leggibile e più adatto alle mappe.
- **Geocoding a cascata** — quando la scuola è mappata in OpenStreetMap dà coordinate dell'edificio + `osm_id`, con ripiego su strada o comune; ogni punto è etichettato con `geo_precision`.
- **Interfaccia web** per generare, modificare a mano e salvare il JSON.
- **Zero dipendenze** — solo Python 3.8+ standard library.

## Uso da riga di comando

```bash
python extract.py                                            # tutta Italia, statali + paritarie
python extract.py --regione MARCHE --livello secondaria-ii   # superiori delle Marche
python extract.py --provincia ANCONA --paritarie             # solo paritarie di Ancona
python extract.py --regione MARCHE --geocode                 # aggiunge lat/lon (OpenStreetMap)
python extract.py --geocode --strade                         # tutta Italia con le strade (ore)
```

Scrive `istituti.json` (opzione `-o` per cambiare percorso). Il formato segue l'estensione:

```bash
python extract.py --regione MARCHE -o marche.csv                  # per Excel
python extract.py --provincia ANCONA --geocode -o ancona.geojson  # per QGIS, uMap, Leaflet…
```

Opzioni: `--statali` / `--paritarie` (senza nessuna delle due = entrambe),
`--regione`, `--provincia` (nome esteso, es. `ANCONA`), `--livello`,
`--grado` (match parziale sull'etichetta grezza), `--geocode`, `--strade`, `--cache`, `--osm`, `--modifiche`,
`-o/--output`.

`--livello` accetta: `infanzia`, `primaria`, `secondaria-i`, `secondaria-ii`, `comprensivo`, `altro`.

## Interfaccia web

```bash
python serve.py     # apri http://127.0.0.1:8000
```

In **Nuova estrazione** imposta le opzioni e premi **Genera**, modifica i dati direttamente in tabella
(le celle cambiate restano evidenziate finché non salvi, **Annulla modifiche** le riporta com'erano),
premi **Salva** per aggiornare `istituti.json`. Le modifiche sono conservate a parte
in `modifiche.json`, per codice scuola, e riapplicate a ogni estrazione (anche da riga di
comando): rigenerare i dati non le cancella, e il geocoding cerca l'indirizzo corretto. Per tornare al dato ufficiale di una scuola,
togli la sua voce da quel file. Durante l'estrazione la barra di
stato mostra l'avanzamento in diretta (utile con il geocoding, che può durare a lungo).
Il server ascolta solo in locale.

Il menu **Esporta** (CSV o GeoJSON) scarica le righe filtrate, con tutte le colonne e le modifiche
non ancora salvate.

## CSV e GeoJSON

- Il **CSV** è pensato per Excel in italiano: UTF-8 con BOM, separatore `;`, virgola decimale.
- I dati arrivano da fonti esterne, quindi nel CSV un valore che Excel eseguirebbe come formula
  (inizia con `=`, `+`, `-` o `@`) è preceduto da un apostrofo: `-BRANCIFORTI-` diventa
  `'-BRANCIFORTI-`. La protezione può perdersi se il file viene salvato di nuovo da Excel.
  Per elaborare i dati con un programma usa il JSON, che non è alterato.
- Aprendo il CSV con un doppio clic Excel toglie gli zeri iniziali dei CAP (`00100` → `100`). Per
  tenerli: *Dati → Da testo/CSV* e imposta la colonna come testo.
- Il **GeoJSON** contiene solo gli istituti con coordinate. Se lo pubblichi, cita OpenStreetMap
  (vedi [Licenza](#licenza)).

## Schema del JSON

Ogni scuola è un oggetto con questi campi (valori mancanti = `null`):

| campo | note |
|-------|------|
| `codice` | codice meccanografico |
| `denominazione` | grafia grezza MIUR (sigle, virgolette) |
| `denominazione_estesa` | denominazione **normalizzata**: sigle espanse (con e senza punti), numeri romani preservati, virgolette rimosse, title-case (maiuscola anche dopo l'apostrofo: `D'Annunzio`) |
| `indirizzo`, `cap`, `comune`, `codice_comune` | |
| `provincia`, `regione`, `area` | |
| `grado` | etichetta grezza MIUR (es. `LICEO SCIENTIFICO`) |
| `livello` | derivato: `infanzia`/`primaria`/`secondaria-i`/`secondaria-ii`/`comprensivo`/`altro` |
| `caratteristica` | (solo statali) |
| `codice_istituto_riferimento`, `istituto_riferimento` | (solo statali) |
| `email`, `pec` | |
| `sito_web` | URL completo e **ripulito** (`http//www.x.it` → `http://www.x.it`); `null` se nel dato MIUR c'è un'email, un segnaposto o un nome troncato. Il sito non viene contattato: l'URL è ben scritto, non per forza attivo |
| `anno_scolastico` | |
| `paritaria` | `true` / `false` |
| `lat`, `lon` | sempre presenti; valorizzati con `--geocode`, altrimenti `null` (editabili a mano nell'interfaccia) |
| `osm_id` | riferimento OpenStreetMap della **scuola** (es. `w27784250`); solo quando il match è a livello scuola |
| `geo_precision` | qualità del punto: `school` (edificio+osm_id) / `street` (strada) / `comune` (centroide) / `manual` (coordinate messe a mano) / `null` |

Esempio di un elemento (alcuni campi omessi per brevità):

```json
{
  "codice": "APTD00201T",
  "denominazione": "ISTITUTO TECNICO ECONOMICO \"L. EINAUDI\"",
  "denominazione_estesa": "Istituto Tecnico Economico L. Einaudi",
  "indirizzo": "VIA LEGNANO 17",
  "cap": "63018",
  "comune": "PORTO SANT'ELPIDIO",
  "provincia": "FERMO",
  "regione": "MARCHE",
  "grado": "ISTITUTO TECNICO COMMERCIALE",
  "livello": "secondaria-ii",
  "email": "APIS00200G@istruzione.it",
  "sito_web": "http://www.polourbani.edu.it",
  "paritaria": false,
  "lat": 43.243, "lon": 13.763,
  "osm_id": "w27784250",
  "geo_precision": "school"
}
```

## Note sui dati

- La `provincia` usa il **nome esteso** (`ANCONA`, non `AN`); le regioni hanno grafie
  abbreviate (`FRIULI-VENEZIA G.`) — il filtro è tollerante alle varianti.
- **Valle d'Aosta**, **Trento** e **Bolzano** stanno in dataset separati dello stesso catalogo
  (`SCUANAAUTSTAT`, `SCUANAAUTPAR`), inclusi automaticamente.
- Se un file scaricato non ha le colonne attese o ha troppo poche righe, l'estrazione si
  ferma senza toccare il JSON esistente.
- `denominazione_estesa` è una normalizzazione euristica (best-effort) di `denominazione`:
  utile per lettura e geocoding, ma la grafia grezza MIUR resta in `denominazione`.
- Il dato ufficiale non contiene coordinate: `--geocode` le ricava da
  [OpenStreetMap](https://www.openstreetmap.org) con precisione decrescente, indicata in `geo_precision`:
  1. `school`: la scuola è mappata in OSM. Si abbina per codice meccanografico, poi per indirizzo
     o nome nello stesso comune; nei casi ambigui non si abbina. Dà le coordinate dell'edificio e `osm_id`;
  2. `street`: l'indirizzo, cercato su [Nominatim](https://nominatim.org) a 1 richiesta/secondo;
  3. `comune`: il centro abitato del comune.
- Scuole e comuni OSM si scaricano con due richieste a un server Overpass pubblico e restano in
  `osm.json` per 30 giorni. Il server è spesso occupato: il primo scaricamento può richiedere
  diversi minuti.
- Oltre i 2.000 indirizzi le strade non si cercano, a meno di usare `--strade`. I risultati restano
  in `geocache.json` e non vengono più richiesti.

### Le strade di tutta Italia

`python extract.py --geocode --strade` cerca circa 34.000 indirizzi, una provincia dopo l'altra. Servono
da 15 a 25 ore in tutto (stima), secondo quanti errori dà il server. Si può fermare con Ctrl+C e riprendere
con lo stesso comando: gli indirizzi già cercati restano in cache. Il file di output si scrive solo alla
fine; per averne uno prima, rilancia senza `--strade` e userà le strade trovate fin lì.

La [policy di Nominatim](https://operations.osmfoundation.org/policies/nominatim/) scoraggia il
geocoding massivo e lo tollera una tantum, con al massimo una richiesta al secondo da un solo computer:
non lanciare due giri insieme e non pianificarlo a intervalli regolari. Oltre le 24 ore di fila lo script
scende da solo a 4 richieste al minuto. Se il server rifiuta (errore 403 o 429) si ferma: riprova più
tardi, senza insistere. Per rifarlo spesso serve un Nominatim proprio o un servizio a pagamento.

## Test

```bash
python test_extract.py
python test_serve.py
python test_osm.py
python test_cleaning.py
python test_export.py
```

GitHub Actions li esegue a ogni pull request e a ogni push su `main`, su Linux e Windows, con Python 3.8
e con l'ultima versione stabile.

## Licenza

Codice: **MIT**. Coordinate e `osm_id`: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL. Dati: [IODL 2.0](https://www.dati.gov.it/content/italian-open-data-license-v20) — © Ministero dell'Istruzione e del Merito.
