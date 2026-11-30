"""
Test di integrazione end-to-end del router audio.

Verifica che POST /api/partite/{id}/audio/trascrizioni:
1. Riceva una trascrizione JSON, la parsi e crei gli EventoGrezzo
   nel DB con fonte=AUDIO e i tipi AUDIO_* corretti.
2. Calcoli correttamente i timestamp assoluti dagli offset.
3. Salvi i payload completi nei `dati` (testo, offset, valori/territori).
4. Ritorni 404 se la partita non esiste.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.conftest import crea_dati_partita_minima


def _trascrizione_partita_breve_payload(ts_inizio_video: str) -> dict:
    """
    Stessa fixture realistica usata in audio-analyzer, formato API.
    Marco attacca Ucraina da Medio Oriente con 5,3,2.
    Anna difende con 4,1. Marco conquista e si sposta. Passa il turno.
    """
    return {
        "ts_inizio_video": ts_inizio_video,
        "lingua": "it",
        "durata_sec": 32.5,
        "segmenti": [
            {
                "testo": "allora attacco ucraina da medio oriente",
                "ts_inizio": 1.2,
                "ts_fine": 4.1,
                "parole": [],
            },
            {
                "testo": "cinque tre due",
                "ts_inizio": 7.8,
                "ts_fine": 9.6,
                "parole": [],
            },
            {
                "testo": "difendo con due",
                "ts_inizio": 11.2,
                "ts_fine": 12.5,
                "parole": [],
            },
            {
                "testo": "quattro e uno",
                "ts_inizio": 13.8,
                "ts_fine": 15.0,
                "parole": [],
            },
            {
                "testo": "passo il turno",
                "ts_inizio": 28.0,
                "ts_fine": 29.2,
                "parole": [],
            },
        ],
    }


@pytest.mark.asyncio
async def test_parsa_trascrizione_crea_eventi_grezzi_audio(
    client_test: AsyncClient,
) -> None:
    """End-to-end: crea partita, posta trascrizione, verifica eventi grezzi."""
    # 1. crea partita
    dati_partita = crea_dati_partita_minima().model_dump(mode="json")
    risposta = await client_test.post("/api/partite", json=dati_partita)
    assert risposta.status_code == 201
    partita_id = risposta.json()["id"]

    # 2. posta trascrizione
    ts_inizio_video = "2026-05-11T15:00:00+02:00"
    payload = _trascrizione_partita_breve_payload(ts_inizio_video)
    risposta = await client_test.post(
        f"/api/partite/{partita_id}/audio/trascrizioni",
        json=payload,
    )
    assert risposta.status_code == 201, risposta.text
    body = risposta.json()

    # 3. verifica: 5 segmenti producono >= 5 eventi (alcuni segmenti
    # producono 2-3 eventi: azione + dichiarazione + menzione)
    assert body["partita_id"] == partita_id
    assert body["n_eventi_creati"] >= 5

    # almeno un'azione e una dichiarazione_valore
    assert body["eventi_per_tipo"]["azione"] >= 2  # attacco + passa_turno
    assert body["eventi_per_tipo"]["dichiarazione_valore"] >= 2  # 5,3,2 e 4,1
    assert "menzione_territorio" in body["eventi_per_tipo"]

    # 4. ogni evento ritornato ha fonte=audio e tipo AUDIO_*
    for ev in body["eventi"]:
        assert ev["fonte"] == "audio"
        assert ev["tipo"].startswith("audio_")
        assert ev["validato"] is False
        assert "testo_grezzo" in ev["dati"]
        assert "offset_sec_inizio" in ev["dati"]


@pytest.mark.asyncio
async def test_parsa_trascrizione_timestamps_assoluti(
    client_test: AsyncClient,
) -> None:
    """L'offset_sec viene sommato al ts_inizio_video per ottenere ts_evento."""
    dati_partita = crea_dati_partita_minima().model_dump(mode="json")
    risposta = await client_test.post("/api/partite", json=dati_partita)
    partita_id = risposta.json()["id"]

    payload = {
        "ts_inizio_video": "2026-05-11T15:00:00+02:00",
        "lingua": "it",
        "durata_sec": 5.0,
        "segmenti": [
            {
                "testo": "cinque tre due",
                "ts_inizio": 2.0,
                "ts_fine": 3.5,
                "parole": [],
            },
        ],
    }
    risposta = await client_test.post(
        f"/api/partite/{partita_id}/audio/trascrizioni",
        json=payload,
    )
    assert risposta.status_code == 201
    eventi = risposta.json()["eventi"]
    # offset 2.0s su un ts_inizio_video alle 15:00:00 → ts_evento = 15:00:02
    dichiarazione = next(
        e for e in eventi if e["tipo"] == "audio_dichiarazione_valore"
    )
    assert dichiarazione["ts_evento"].startswith("2026-05-11T15:00:02")
    assert dichiarazione["dati"]["valori"] == [5, 3, 2]


@pytest.mark.asyncio
async def test_parsa_trascrizione_partita_inesistente(
    client_test: AsyncClient,
) -> None:
    """Partita inesistente → 404."""
    payload = _trascrizione_partita_breve_payload("2026-05-11T15:00:00+02:00")
    risposta = await client_test.post(
        "/api/partite/00000000-0000-0000-0000-000000000000/audio/trascrizioni",
        json=payload,
    )
    assert risposta.status_code == 404


@pytest.mark.asyncio
async def test_parsa_trascrizione_eventi_persistiti_nel_db(
    client_test: AsyncClient,
) -> None:
    """
    Dopo POST audio/trascrizioni, gli eventi sono visibili tramite
    l'endpoint pre-esistente GET /eventi-grezzi con fonte=AUDIO.
    """
    dati_partita = crea_dati_partita_minima().model_dump(mode="json")
    risposta = await client_test.post("/api/partite", json=dati_partita)
    partita_id = risposta.json()["id"]

    payload = _trascrizione_partita_breve_payload("2026-05-11T15:00:00+02:00")
    risposta = await client_test.post(
        f"/api/partite/{partita_id}/audio/trascrizioni",
        json=payload,
    )
    n_creati = risposta.json()["n_eventi_creati"]
    assert n_creati > 0

    # Endpoint pre-esistente
    risposta = await client_test.get(
        f"/api/partite/{partita_id}/eventi-grezzi"
    )
    assert risposta.status_code == 200
    eventi_db = risposta.json()
    eventi_audio = [e for e in eventi_db if e["fonte"] == "audio"]
    assert len(eventi_audio) == n_creati
