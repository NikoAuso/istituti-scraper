---
name: istituti-scraper-state
description: Stato di istituti-scraper dopo la riscrittura completa (estrattore open-data MIUR) e il purge della history
metadata: 
  node_type: memory
  type: project
  originSessionId: 75d88076-6c66-476f-86dd-50bb451b824b
---

Repo `~/Scrivania/PROGETTI/istituti-scraper` (GitHub `NikoAuso/istituti-scraper`). Il 2026-07-25 riscritto completamente da zero.

**Cos'è ora:** estrattore dell'anagrafe scuole italiane dai dati aperti ufficiali del Ministero (`dati.istruzione.it`, dataset `SCUANAGRAFESTAT` + `SCUANAGRAFEPAR`), scaricati direttamente dal sito del Ministero — niente più scraping HTML. Solo Python stdlib, zero dipendenze:
- `extract.py` — CLI: scarica statali+paritarie (risolve da solo l'ultimo anno), normalizza in JSON pulito, filtri `--regione/--provincia/--livello/--grado`, `--geocode` opzionale (Nominatim 1 req/s + cache).
- `serve.py` — server locale stdlib che pilota l'estrazione da UI e salva le modifiche (guardie Host/Origin anti DNS-rebinding/CSRF).
- `index.html` — tabella editabile a file unico.
- `test_extract.py` — check offline (verdi).

**Note sui dati reali** (utili se ci si torna): campo `PROVINCIA` = nome esteso (`ANCONA`, non `AN`); regioni con grafie abbreviate (`FRIULI-VENEZIA G.`) → match tollerante in `extract._loose`; Valle d'Aosta e Trentino-Alto Adige/Bolzano NON sono nel dataset nazionale (anagrafi autonome); il campo grado grezzo ha ~45 etichette → aggiunto campo derivato `livello` (infanzia/primaria/secondaria-i/secondaria-ii/comprensivo/altro).

**Sicurezza:** rimossa la vecchia chiave Google Fonts API hardcoded. History locale purgata con `git filter-branch`, poi la repo GitHub (era privata, 0 fork) è stata **eliminata e ricreata da zero** e ri-pushata pulita → chiave assente da tutta la history remota (verificato). La repo è **PUBBLICA** dal 2026-07-25, con descrizione e topic impostati. Backup pre-purge: `~/Scrivania/PROGETTI/istituti-scraper-prepurge-backup.bundle` (cancellabile).

**Chiave Google:** essendo la repo sempre stata privata + 0 fork + poi eliminata, la chiave non è mai uscita all'esterno; la revoca nella Cloud Console resta consigliata ma solo **precauzionale**, non urgente.

Capitolo chiuso. Vedi [[progetti-github-publishing]].
