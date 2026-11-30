"""Test della fortuna ai dadi: probabilita' esatte, scarti, z, sdadate, endpoint."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modelli import (
    EventoGrezzo,
    EventoValidato,
    FonteEvento,
    GiocatorePartita,
    Partita,
    StatoReview,
    TipoEvento,
)
from app.servizi.fortuna_dadi_servizio import (
    calcola_fortuna,
    distribuzione_scontro,
    giudizio,
    trova_sdadate,
)

T0 = datetime(2026, 11, 7, 20, 0, tzinfo=UTC)


def _giocatori() -> list[GiocatorePartita]:
    return [
        GiocatorePartita(id="blu", nome="Edo", colore="blu", ordine_seduta=1),
        GiocatorePartita(id="rosso", nome="Marco", colore="rosso", ordine_seduta=2),
    ]


def _attacco(att: list[int], dif: list[int], chi: str = "blu", sec: int = 0) -> EventoValidato:
    return EventoValidato(
        id=str(uuid.uuid4()),
        partita_id="p",
        ts_evento=T0 + timedelta(seconds=sec),
        tipo=TipoEvento.ATTACCO_RISOLTO,
        dati={
            "giocatore_id": chi, "da": "x", "a": "y",
            "dadi_attaccante": att, "dadi_difensore": dif,
        },
        validato_da="test",
    )


def _lancio(sec: float, ruolo: str, valore: int) -> EventoGrezzo:
    return EventoGrezzo(
        id=str(uuid.uuid4()),
        partita_id="p",
        ts_evento=T0 + timedelta(seconds=sec),
        tipo=TipoEvento.DADI_LANCIATI,
        fonte=FonteEvento.DADO_BLE,
        dati={"ruolo": ruolo, "slot": 1, "valore": valore},
    )


# === Probabilita' ===


def test_probabilita_note() -> None:
    # 1 contro 1: il difensore perde con 15 casi su 36
    assert distribuzione_scontro(1, 1)[0] == pytest.approx(15 / 36)
    # 3 contro 2: valore classico 1,0791 armate perse dal difensore
    assert distribuzione_scontro(3, 2)[0] == pytest.approx(1.0791, abs=1e-4)
    # 3 contro 3 (regola del Gufo, difesa sempre al massimo)
    media, varianza = distribuzione_scontro(3, 3)
    assert 0 < media < 3 and varianza > 0


def test_dadi_fuori_regola() -> None:
    with pytest.raises(ValueError):
        distribuzione_scontro(4, 1)


def test_giudizio() -> None:
    assert giudizio(None) == "nella media"
    assert giudizio(0.5) == "nella media"
    assert giudizio(-1.5) == "sfortunato"
    assert giudizio(2.3) == "molto fortunato"
    assert giudizio(-2.0) == "molto sfortunato"


# === Calcolo ===


def test_attaccante_fortunato_difensore_sfortunato() -> None:
    attacchi = [_attacco([6, 6, 6], [1, 1, 1], sec=i) for i in range(5)]
    difensori = {a.id: "rosso" for a in attacchi}
    esito = calcola_fortuna("p", _giocatori(), attacchi, difensori)

    blu, rosso = esito.giocatori
    atteso = 5 * distribuzione_scontro(3, 3)[0]
    assert blu.attacco.inflitte == 15 and blu.attacco.perse == 0
    assert blu.attacco.inflitte_attese == pytest.approx(atteso, abs=0.01)
    assert blu.attacco.scarto == pytest.approx(15 - atteso, abs=0.01)
    assert blu.giudizio == "molto fortunato"

    # lo stesso scontro visto dal difensore: scarto opposto
    assert rosso.difesa.n_scontri == 5
    assert rosso.difesa.perse == 15
    assert rosso.scarto_totale == pytest.approx(-blu.scarto_totale, abs=0.01)
    assert rosso.giudizio == "molto sfortunato"

    assert blu.dadi.facce == [0, 0, 0, 0, 0, 15]
    assert rosso.dadi.facce == [15, 0, 0, 0, 0, 0]
    assert esito.avvisi == []


def test_senza_difensore_conta_solo_l_attaccante() -> None:
    esito = calcola_fortuna("p", _giocatori(), [_attacco([3], [3])], {})
    blu, rosso = esito.giocatori
    assert blu.attacco.n_scontri == 1 and blu.attacco.perse == 1
    assert rosso.difesa.n_scontri == 0 and rosso.z_totale is None
    assert esito.avvisi and "senza difensore" in esito.avvisi[0]


def test_dadi_mancanti_ignorati_con_avviso() -> None:
    esito = calcola_fortuna("p", _giocatori(), [_attacco([5, 4], [])], {})
    assert esito.n_scontri == 0
    assert any("ignorati" in a for a in esito.avvisi)


def test_chi_quadro_segnala_dado_truccato() -> None:
    attacchi = [_attacco([6, 6, 6], [6, 6, 6], sec=i) for i in range(12)]
    esito = calcola_fortuna("p", _giocatori(), attacchi, {})
    assert esito.giocatori[0].dadi.distribuzione_anomala is True


# === Sdadate ===


def test_sdadate_solo_tiri_di_due_dadi_attaccante() -> None:
    grezzi = [
        # attacco: 3 + 2 dadi -> non e' una sdadata
        _lancio(0, "attaccante", 5), _lancio(0.3, "attaccante", 2), _lancio(0.5, "attaccante", 1),
        _lancio(1.0, "difensore", 6), _lancio(1.2, "difensore", 4),
        # sdadata: 2 dadi attaccante da soli
        _lancio(60, "attaccante", 1), _lancio(60.4, "attaccante", 2),
        # 2 dadi difensore da soli -> no
        _lancio(120, "difensore", 3), _lancio(120.2, "difensore", 3),
    ]
    sdadate = trova_sdadate(grezzi)
    assert [(s.dadi, s.somma) for s in sdadate] == [([1, 2], 3)]


# === Endpoint ===


async def test_endpoint_fortuna(client_test: AsyncClient, sessione_test: AsyncSession) -> None:
    p = Partita(data_inizio=T0, stato_review=StatoReview.GREZZA)
    sessione_test.add(p)
    await sessione_test.flush()
    g = GiocatorePartita(partita_id=p.id, nome="Edo", colore="blu", ordine_seduta=1)
    sessione_test.add_all([
        g, GiocatorePartita(partita_id=p.id, nome="Marco", colore="rosso", ordine_seduta=2),
    ])
    await sessione_test.flush()
    attacco = _attacco([6, 5], [2], chi=g.id)
    attacco.partita_id = p.id
    sessione_test.add(attacco)
    await sessione_test.commit()

    r = await client_test.get(f"/api/partite/{p.id}/fortuna-dadi")
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["n_scontri"] == 1
    assert corpo["giocatori"][0]["attacco"]["inflitte"] == 1

    assert (await client_test.get(f"/api/partite/{uuid.uuid4()}/fortuna-dadi")).status_code == 404
