# Protocollo sessione live (app → backend)

Alternativa al bundle ZIP di fine partita, pensata per il club dove la
rete dati è scarsa. L'app salva tutto sul telefono e invia quando può.

## Regole per l'app

1. **Tutti gli id li genera l'app** (UUID v4): partita, ogni lancio, ogni foto.
2. **Ogni invio si può ripetere.** Se la risposta non arriva, si rimanda
   uguale: il server risponde `gia_presente` e non crea doppioni.
3. **Si cancella dal telefono solo ciò che il server ha confermato**
   (`ricevuti` + `gia_presenti` per i lanci, `201`/`200` per le foto).
4. **I lanci hanno la precedenza**: pochi byte, partono appena c'è segnale.
   Le foto possono aspettare il WiFi (opzione "foto solo su WiFi").
5. **A fine invio** l'app chiama `/verifica` con gli id che ha ancora e
   rimanda solo quelli mancanti.

## Endpoint (`/api/sessioni`)

| Metodo | Percorso | Corpo | Risposta |
|---|---|---|---|
| PUT | `/{partita_id}` | `{ts_inizio, luogo?, note?, giocatori[]}` | `201` creata, `200` già aperta, `409` giocatori diversi |
| POST | `/{partita_id}/eventi` | `{eventi: [...]}` (max 500) | `{ricevuti, gia_presenti, scartati}` |
| PUT | `/{partita_id}/foto/{foto_id}` | multipart: `file`, `ts_scatto`, `tipo`, `sha256?` | `201` ricevuta, `200` già presente, `409`, `422` |
| POST | `/{partita_id}/verifica` | `{eventi: [id], foto: [id]}` | `{eventi_mancanti, foto_mancanti}` |
| POST | `/{partita_id}/chiudi` | `{ts_fine}` | stato |
| GET | `/{partita_id}` | — | conteggi e ultimi orari |

`404` = partita non ancora aperta: l'app rimanda prima il `PUT`.

### Evento (stesso formato di `eventi.jsonl`)

```json
{
  "id": "6f1c…-uuid",
  "ts_evento": "2026-11-07T20:14:32.451+01:00",
  "tipo": "dadi_lanciati",
  "fonte": "dado_ble",
  "confidenza": 1.0,
  "dati": {"ble_id": "AA:BB:…", "ruolo": "attaccante", "slot": 1, "valore": 5}
}
```

### Foto

- `tipo`: `calibrazione` (plancia prima del primo turno), `periodica`
  (ogni ~15 s), `lancio` (subito dopo un attacco), `finale`.
- JPEG o PNG, massimo 15 MB (`RISIKO_FOTO_MAX_MB`); consigliato lato lungo
  1280-1600 px, circa 200 KB.
- `sha256` del file: se la foto arriva troncata il server risponde `422`
  e l'app la rimanda.

Una partita di 1h45 con una foto ogni 15 s più una per attacco sono circa
600 foto (≈120 MB a 200 KB l'una) e circa 950 lanci.

## Come le usa il backend

- I lanci diventano `EventoGrezzo` identici a quelli del bundle: proposte
  di aggregazione, revisione e ricostruzione funzionano uguali.
- Senza video, il frame di un evento è la foto più vicina nel tempo (entro
  60 s; a parità vince quella scattata dopo). La calibrazione usa la foto
  `calibrazione`.

## Prova

`python -m scripts.simula_partita_live` (in `backend/`) simula una partita
di 1h45 con il 25% delle richieste perse e controlla che arrivi tutto.
Con `--url` la prova gira contro un backend vero.
