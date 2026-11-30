# v0.37 — Riconoscimento carri di risiko_webapp

Il backend usa lo stesso riconoscimento di risiko_dashboard (servizio
Python "risiko-scores" / risiko_webapp), invece di aspettare un modello
che restituisca colore e territorio nella classe.

## Prima

- `ClientCVRoboflow` si aspettava classi come `rosso_carro_piccolo_3`:
  con un modello `tank`/`tank_big`/`flag` ogni rilevamento arrivava senza
  colore e con 0 armate.
- `territorio` era sempre `None`: il confronto con il motore non poteva
  funzionare.
- Senza `img_riferimento.jpg` il raddrizzamento non partiva.

## Ora

Nuovo pacchetto `backend/app/visione/`:

| File | Cosa fa |
|---|---|
| `dati/plancia_riferimento.jpg` | Plancia di riferimento della webapp (922x518) |
| `dati/territori.json` | Poligoni core / territorio / riserva dei 42 territori |
| `classificatore_colori.py` | K-means LAB della webapp, copiato senza modifiche |
| `mappa_territori.py` | Carro → territorio: core, poi territorio, poi riserva solo per territori vuoti; nomi tradotti negli slug del motore |
| `classi_modello.py` | `tank` 1, `tank_big` 5, `flag` 10; altre classi = 1 |
| `arricchimento.py` | Scarta i box > 200 px (scalati), aggiunge colore e territorio |

`ServizioCV` accetta un `arricchitore`: dopo l'inferenza calcola colore
(vincolato ai colori dei giocatori, in ordine di seduta) e territorio.

`img_riferimento.jpg` in `storage_frame` resta prioritario; se manca si usa
la plancia della webapp (raddrizzamento, inferenze e diagnostica).

## Configurazione

| Variabile | Default | Note |
|---|---|---|
| `ROBOFLOW_API_KEY` | — | Senza, resta il mock |
| `ROBOFLOW_ENDPOINT` | — | `https://detect.roboflow.com/<workspace>/<modello>` |
| `ROBOFLOW_CONFIDENCE_MIN` | `0.05` | Era 0.5; 0.05 come la webapp |
| `CV_SCHEMA_CLASSI` | `tank` | `colore_tipo_armate` per la vecchia convenzione |
| `CV_ARRICCHIMENTO_ATTIVO` | `true` | Colore + territorio |
| `CV_BBOX_MAX_PX` | `200` | Sulla plancia 922x518 |

## Test

- 11 nuovi test in `tests/test_visione.py` (poligoni sui 42 territori del
  motore, priorità core/territorio/riserva, colore K-means su frame
  sintetico, integrazione con `ServizioCV`)
- Suite: **400 verdi**; ruff pulito sui file toccati; mypy senza errori nuovi

## Limiti noti

- Il modello attuale della webapp (`risiko-live-3slpl-2-yolov8n-t1`) non
  distingue carri da 1 e da 5: ogni carro vale 1 finché non c'è il modello
  `tank`/`tank_big`/`flag`.
- I poligoni valgono per la plancia della webapp. Con una plancia diversa
  al club vanno ridisegnati (VIA, come nella webapp).
- La diagnostica riporta ancora sempre "mock": da aggiornare.
