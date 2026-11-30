# v0.39 — Fortuna ai dadi (Fase 7 della roadmap)

Per ogni giocatore: armate tolte e perse contro quelle attese con i dadi
effettivamente tirati, in attacco e in difesa, più un giudizio.

## Come si calcola

- Con le regole del Gufo il numero di dadi non è una scelta (sempre il
  massimo, anche in difesa), quindi l'atteso dipende solo da quanti dadi
  ha tirato ciascuno.
- Per ogni combinazione (1-3 contro 1-3) media e varianza delle armate
  perse si calcolano esattamente, enumerando tutti i lanci (3 contro 2 =
  1,0791 armate perse dal difensore, il valore noto).
- Scarto = armate tolte − attese. z = somma scarti / √ somma varianze.
- Giudizio: |z| < 1 nella media, 1-2 (s)fortunato, ≥ 2 molto (s)fortunato.
- Dadi: conteggio delle facce, media e chi quadro (anomalo oltre 11,07,
  solo con almeno 30 dadi).
- Sdadate: tiri di 2 soli dadi attaccante senza dadi in difesa vicini;
  elencate con la somma, chi ha sdadato non è ancora attribuito.

## Endpoint

`GET /api/partite/{id}/fortuna-dadi` → `FortunaPartita`

## File

| File | Cosa |
|---|---|
| `app/servizi/fortuna_dadi_servizio.py` | Calcolo (puro, niente DB) |
| `app/schemi/fortuna_dadi.py` | Schemi della risposta |
| `app/routers/fortuna_dadi.py` | Endpoint |
| `app/servizi/statistiche_partita_servizio.py` | Corretto: un territorio inesistente in un attacco faceva andare in errore anche `/statistiche` |

## Test

- 9 nuovi test in `tests/test_fortuna_dadi.py`
- Suite: **423 verdi**; ruff pulito sui file nuovi; mypy senza errori nuovi

## Da fare dopo

- Attribuire le sdadate al giocatore (serve l'ordine dei turni).
- Pagina nel frontend e collegamento da risiko_dashboard.
