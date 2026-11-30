# v0.38 — Sessione live (Fase 2 della roadmap)

La partita arriva al server un pezzo alla volta invece che in un unico
bundle a fine partita: al club la rete dati è scarsa, quindi l'app salva
tutto sul telefono e invia quando può.

## Novità

| Parte | File |
|---|---|
| Endpoint `/api/sessioni` (apri, eventi, foto, verifica, chiudi, stato) | `app/routers/sessione_live.py` |
| Logica: id generati dall'app, invii ripetibili senza doppioni, conflitti | `app/servizi/sessione_live_servizio.py` |
| Schemi | `app/schemi/sessione_live.py` |
| Tabella `foto_partita` + migrazione Alembic `b7c1e2f4a9d3` | `app/modelli/foto.py` |
| File foto con scrittura atomica | `app/storage/storage_foto.py` |
| Frame dalle foto quando la partita non ha video | `app/servizi/estrazione_frame_servizio.py` |
| Protocollo per l'app | `mobile/docs/protocollo-sessione-live.md` |
| Simulazione 1h45 con rete che cade | `scripts/simula_partita_live.py` |

## Configurazione

| Variabile | Default | Note |
|---|---|---|
| `RISIKO_STORAGE_FOTO_PATH` | `./storage_foto` | Su Railway va su un volume persistente |
| `RISIKO_FOTO_MAX_MB` | `15` | Limite per singola foto |

## Prova

Simulazione completa (943 lanci, 603 foto, 25% di richieste perse, segnale
solo nel 30% dei minuti): tutto arrivato, nessun doppione. A fine partita
erano già arrivati tutti i lanci e restavano in coda 463 foto, inviate poi
"a casa".

## Test

- 14 nuovi test in `tests/test_sessione_live.py`
- Suite: **414 verdi**; ruff pulito sui file nuovi; mypy senza errori nuovi
- Migrazione verificata su SQLite (upgrade e downgrade)

## Da fare dopo

- L'app deve implementare il protocollo (Fase 3).
- Spazio persistente su Railway (volume) per `storage_foto`.
- Autenticazione: oggi chiunque conosca l'URL può aprire una sessione.
