"""
Test della sessione live: invii ripetuti, fuori ordine, conflitti, foto
corrotte e frame presi dalle foto al posto del video.
"""

from __future__ import annotations

import hashlib
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.modelli import EventoGrezzo, EventoValidato, FonteEvento, TipoEvento
from app.routers.sessione_live import get_servizio_sessione
from app.schemi.sessione_live import AperturaSessione
from app.servizi.estrazione_frame_servizio import (
    EventoFuoriDuratavideoError,
    ServizioEstrazioneFrame,
)
from app.servizi.sessione_live_servizio import ServizioSessioneLive, foto_piu_vicina
from app.storage.estrattore_frame import EstrattoreFrameMock
from app.storage.storage_foto import StorageFoto
from app.storage.storage_frame import StorageFrame

INIZIO = datetime(2026, 11, 7, 20, 0, tzinfo=UTC)
JPEG = b"\xff\xd8\xff\xe0" + b"finto-jpeg" * 50
PNG = b"\x89PNG\r\n\x1a\n" + b"finto-png" * 50

GIOCATORI = [
    {"nome": "Edo", "colore": "blu", "ordine_seduta": 1},
    {"nome": "Marco", "colore": "rosso", "ordine_seduta": 2},
    {"nome": "Sara", "colore": "verde", "ordine_seduta": 3},
    {"nome": "Luca", "colore": "giallo", "ordine_seduta": 4},
]


def _id() -> str:
    return str(uuid.uuid4())


def _lancio(ts: datetime, ruolo: str = "attaccante", slot: int = 1, valore: int = 6) -> dict:
    return {
        "id": _id(),
        "ts_evento": ts.isoformat(),
        "tipo": "dadi_lanciati",
        "fonte": "dado_ble",
        "confidenza": 1.0,
        "dati": {"ble_id": f"AA:{slot}", "ruolo": ruolo, "slot": slot, "valore": valore},
    }


@pytest.fixture
def storage_foto(tmp_path: Path) -> StorageFoto:
    return StorageFoto(tmp_path / "foto")


@pytest.fixture
async def client(client_test: AsyncClient, storage_foto: StorageFoto) -> AsyncClient:
    app.dependency_overrides[get_servizio_sessione] = lambda: ServizioSessioneLive(
        storage_foto, foto_max_byte=2048
    )
    return client_test


async def _apri(client: AsyncClient, pid: str, giocatori: list[dict] = GIOCATORI) -> int:
    r = await client.put(
        f"/api/sessioni/{pid}",
        json={"ts_inizio": INIZIO.isoformat(), "luogo": "Il Gufo", "giocatori": giocatori},
    )
    return r.status_code


async def _foto(
    client: AsyncClient, pid: str, fid: str, ts: datetime, contenuto: bytes = JPEG, **extra: str
) -> tuple[int, dict]:
    r = await client.put(
        f"/api/sessioni/{pid}/foto/{fid}",
        files={"file": ("f.jpg", contenuto, "image/jpeg")},
        data={"ts_scatto": ts.isoformat(), **extra},
    )
    return r.status_code, r.json()


# === Apertura ===


async def test_apertura_idempotente_e_conflitto_giocatori(client: AsyncClient) -> None:
    pid = _id()
    assert await _apri(client, pid) == 201
    assert await _apri(client, pid) == 200  # stesso invio ripetuto

    diversi = [*GIOCATORI[:3], {"nome": "Altro", "colore": "giallo", "ordine_seduta": 4}]
    assert await _apri(client, pid, diversi) == 409

    stato = (await client.get(f"/api/sessioni/{pid}")).json()
    assert stato["n_giocatori"] == 4
    assert stato["chiusa"] is False


async def test_apertura_rifiuta_colori_doppi(client: AsyncClient) -> None:
    doppi = [GIOCATORI[0], {**GIOCATORI[1], "colore": "blu"}]
    assert await _apri(client, _id(), doppi) == 422


async def test_invii_su_partita_non_aperta_danno_404(client: AsyncClient) -> None:
    pid = _id()
    r = await client.post(f"/api/sessioni/{pid}/eventi", json={"eventi": [_lancio(INIZIO)]})
    assert r.status_code == 404
    codice, _ = await _foto(client, pid, _id(), INIZIO)
    assert codice == 404


# === Lanci ===


async def test_lanci_ripetuti_e_fuori_ordine_senza_doppioni(
    client: AsyncClient, sessione_test: AsyncSession
) -> None:
    pid = _id()
    await _apri(client, pid)
    lanci = [_lancio(INIZIO + timedelta(seconds=10 * i), slot=i % 3 + 1) for i in range(9)]

    # secondo blocco prima del primo, poi tutto di nuovo (la risposta era andata persa)
    r1 = (await client.post(f"/api/sessioni/{pid}/eventi", json={"eventi": lanci[5:]})).json()
    r2 = (await client.post(f"/api/sessioni/{pid}/eventi", json={"eventi": lanci[:5]})).json()
    r3 = (await client.post(f"/api/sessioni/{pid}/eventi", json={"eventi": lanci})).json()

    assert len(r1["ricevuti"]) == 4 and len(r2["ricevuti"]) == 5
    assert r3["ricevuti"] == [] and len(r3["gia_presenti"]) == 9

    righe = (
        await sessione_test.scalars(select(EventoGrezzo).where(EventoGrezzo.partita_id == pid))
    ).all()
    assert len(righe) == 9
    # identici a quelli importati dal bundle: aggregazione e revisione li leggono uguali
    assert {(r.tipo, r.fonte) for r in righe} == {(TipoEvento.DADI_LANCIATI, FonteEvento.DADO_BLE)}


async def test_lancio_doppio_nello_stesso_blocco(client: AsyncClient) -> None:
    pid = _id()
    await _apri(client, pid)
    lancio = _lancio(INIZIO)
    r = (await client.post(f"/api/sessioni/{pid}/eventi", json={"eventi": [lancio, lancio]})).json()
    assert r["ricevuti"] == [lancio["id"]]


async def test_lancio_con_id_di_altra_partita_o_tipo_ignoto_scartato(client: AsyncClient) -> None:
    p1, p2 = _id(), _id()
    await _apri(client, p1)
    await _apri(client, p2)
    lancio = _lancio(INIZIO)
    await client.post(f"/api/sessioni/{p1}/eventi", json={"eventi": [lancio]})

    strano = {**_lancio(INIZIO), "tipo": "starnuto"}
    r = (
        await client.post(f"/api/sessioni/{p2}/eventi", json={"eventi": [lancio, strano]})
    ).json()
    assert r["ricevuti"] == []
    assert set(r["scartati"]) == {lancio["id"], strano["id"]}


# === Foto ===


async def test_foto_ripetuta_e_conflitto(client: AsyncClient, storage_foto: StorageFoto) -> None:
    pid, fid = _id(), _id()
    await _apri(client, pid)

    codice, esito = await _foto(client, pid, fid, INIZIO)
    assert (codice, esito["stato"]) == (201, "ricevuta")
    assert (storage_foto.cartella_radice / pid / f"{fid}.jpg").read_bytes() == JPEG

    codice, esito = await _foto(client, pid, fid, INIZIO)
    assert (codice, esito["stato"]) == (200, "gia_presente")

    codice, _ = await _foto(client, pid, fid, INIZIO, PNG)
    assert codice == 409


async def test_foto_corrotta_o_non_immagine_o_troppo_grande(client: AsyncClient) -> None:
    pid = _id()
    await _apri(client, pid)
    sha_giusto = hashlib.sha256(JPEG).hexdigest()

    # arrivata troncata: lo SHA-256 dichiarato non torna
    codice, _ = await _foto(client, pid, _id(), INIZIO, JPEG[:100], sha256=sha_giusto)
    assert codice == 422
    codice, _ = await _foto(client, pid, _id(), INIZIO, JPEG, sha256=sha_giusto)
    assert codice == 201

    codice, _ = await _foto(client, pid, _id(), INIZIO, b"non sono una foto")
    assert codice == 422
    codice, _ = await _foto(client, pid, _id(), INIZIO, b"\xff\xd8\xff" + b"x" * 5000)
    assert codice == 422  # oltre il limite di 2048 byte del test


async def test_foto_png_accettata(client: AsyncClient, storage_foto: StorageFoto) -> None:
    pid, fid = _id(), _id()
    await _apri(client, pid)
    codice, _ = await _foto(client, pid, fid, INIZIO, PNG, tipo="calibrazione")
    assert codice == 201
    assert (storage_foto.cartella_radice / pid / f"{fid}.png").exists()


# === Verifica e chiusura ===


async def test_verifica_dice_cosa_manca(client: AsyncClient) -> None:
    pid = _id()
    await _apri(client, pid)
    arrivato, perso = _lancio(INIZIO), _lancio(INIZIO)
    await client.post(f"/api/sessioni/{pid}/eventi", json={"eventi": [arrivato]})
    foto_ok, foto_persa = _id(), _id()
    await _foto(client, pid, foto_ok, INIZIO)

    r = (
        await client.post(
            f"/api/sessioni/{pid}/verifica",
            json={"eventi": [arrivato["id"], perso["id"]], "foto": [foto_ok, foto_persa]},
        )
    ).json()
    assert r == {"eventi_mancanti": [perso["id"]], "foto_mancanti": [foto_persa]}


async def test_chiusura_e_conteggi(client: AsyncClient) -> None:
    pid = _id()
    await _apri(client, pid)
    await client.post(
        f"/api/sessioni/{pid}/eventi",
        json={"eventi": [_lancio(INIZIO + timedelta(minutes=m)) for m in (1, 50, 104)]},
    )
    await _foto(client, pid, _id(), INIZIO + timedelta(minutes=2))
    fine = INIZIO + timedelta(minutes=105)

    stato = (
        await client.post(f"/api/sessioni/{pid}/chiudi", json={"ts_fine": fine.isoformat()})
    ).json()
    assert stato["chiusa"] is True
    assert (stato["n_eventi"], stato["n_foto"]) == (3, 1)
    assert stato["ultimo_evento"].startswith("2026-11-07T21:44")


# === Frame dalle foto ===


async def _sessione_con_foto(
    sessione_test: AsyncSession, storage_foto: StorageFoto
) -> tuple[str, ServizioSessioneLive]:
    servizio = ServizioSessioneLive(storage_foto)
    pid = _id()
    await servizio.apri(sessione_test, pid, AperturaSessione.model_validate(
        {"ts_inizio": INIZIO, "giocatori": GIOCATORI}
    ))
    for sec, contenuto, tipo in (
        (0, b"\xff\xd8\xffcalibrazione", "calibrazione"),
        (15, b"\xff\xd8\xff15", "periodica"),
        (30, b"\xff\xd8\xff30", "periodica"),
        (34, b"\xff\xd8\xff34", "lancio"),
    ):
        await servizio.registra_foto(
            sessione_test, pid, _id(), ts_scatto=INIZIO + timedelta(seconds=sec),
            tipo=tipo, contenuto=contenuto,  # type: ignore[arg-type]
        )
    return pid, servizio


async def test_foto_piu_vicina(sessione_test: AsyncSession, storage_foto: StorageFoto) -> None:
    pid, _ = await _sessione_con_foto(sessione_test, storage_foto)
    vicina = await foto_piu_vicina(sessione_test, pid, INIZIO + timedelta(seconds=33))
    assert vicina is not None and vicina.read_bytes() == b"\xff\xd8\xff34"
    # a pari distanza vince quella dopo
    pari = await foto_piu_vicina(sessione_test, pid, INIZIO + timedelta(seconds=22.5))
    assert pari is not None and pari.read_bytes() == b"\xff\xd8\xff30"
    assert await foto_piu_vicina(sessione_test, pid, INIZIO + timedelta(minutes=10)) is None


async def test_estrazione_frame_usa_le_foto_se_manca_il_video(
    sessione_test: AsyncSession, storage_foto: StorageFoto, tmp_path: Path
) -> None:
    pid, _ = await _sessione_con_foto(sessione_test, storage_foto)
    ev = EventoValidato(
        partita_id=pid, ts_evento=INIZIO + timedelta(seconds=16),
        tipo=TipoEvento.ATTACCO_RISOLTO, dati={}, validato_da="test",
    )
    lontano = EventoValidato(
        partita_id=pid, ts_evento=INIZIO + timedelta(minutes=30),
        tipo=TipoEvento.ATTACCO_RISOLTO, dati={}, validato_da="test",
    )
    sessione_test.add_all([ev, lontano])
    await sessione_test.commit()

    estrazione = ServizioEstrazioneFrame(StorageFrame(tmp_path / "frame"), EstrattoreFrameMock())
    frame = await estrazione.estrai_per_evento(sessione_test, pid, ev.id)
    assert frame.read_bytes() == b"\xff\xd8\xff15"

    calib = await estrazione.estrai_per_offset(
        sessione_test, pid, 0.0, "calibrazione-raddrizzamento"
    )
    assert calib.read_bytes() == b"\xff\xd8\xffcalibrazione"

    with pytest.raises(EventoFuoriDuratavideoError):
        await estrazione.estrai_per_evento(sessione_test, pid, lontano.id)


# === Partita simulata con rete scarsa ===


async def test_partita_simulata_con_rete_scarsa_arriva_intera(client: AsyncClient) -> None:
    from scripts.simula_partita_live import simula

    app.dependency_overrides[get_servizio_sessione] = lambda: ServizioSessioneLive(
        StorageFoto(Path(tempfile.mkdtemp()) / "foto")
    )
    esito = await simula(client, seed=3, perdita=0.4, segnale=0.3, durata_min=30, n_attacchi=40)

    assert esito["perse_andata"] > 0 and esito["perse_ritorno"] > 0
    assert esito["eventi_sul_server"] == esito["eventi_generati"]
    assert esito["foto_sul_server"] == esito["foto_generate"]
    assert esito["mancanti"] == {"eventi_mancanti": [], "foto_mancanti": []}
    assert esito["chiusa"] is True
