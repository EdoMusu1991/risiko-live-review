"""
Endpoint della sessione live (app senza rete stabile).

Ordine tipico, ma ogni chiamata si puo' ripetere senza effetti doppi:

    PUT  /sessioni/{id}                 apre la partita (giocatori, colori)
    POST /sessioni/{id}/eventi          lanci dei dadi, a blocchi
    PUT  /sessioni/{id}/foto/{foto_id}  una foto della plancia
    POST /sessioni/{id}/verifica        cosa manca ancora sul server
    POST /sessioni/{id}/chiudi          fine partita
    GET  /sessioni/{id}                 conteggi

Errori: 404 partita non aperta, 409 id gia' usato con dati diversi,
422 foto non valida o arrivata corrotta (da reinviare).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Path,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.configurazione import get_sessione_db, impostazioni
from app.schemi.sessione_live import (
    AperturaSessione,
    ChiusuraSessione,
    EsitoFoto,
    EsitoInvioEventi,
    EsitoVerifica,
    InvioEventi,
    RichiestaVerifica,
    StatoSessione,
    TipoFoto,
)
from app.servizi.sessione_live_servizio import (
    ConflittoSessioneError,
    FotoNonValidaError,
    ServizioSessioneLive,
    SessioneNonTrovataError,
)
from app.storage.storage_foto import StorageFoto

router = APIRouter(prefix="/sessioni", tags=["sessione-live"])

IdUuid = Annotated[str, Path(pattern=r"^[0-9a-fA-F-]{36}$")]


def get_servizio_sessione() -> ServizioSessioneLive:
    return ServizioSessioneLive(
        StorageFoto(impostazioni.storage_foto_path),
        foto_max_byte=impostazioni.foto_max_mb * 1024 * 1024,
    )


def _http(e: Exception) -> HTTPException:
    if isinstance(e, SessioneNonTrovataError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    if isinstance(e, ConflittoSessioneError):
        return HTTPException(status.HTTP_409_CONFLICT, str(e))
    if isinstance(e, FotoNonValidaError):
        return HTTPException(422, str(e))
    raise e


@router.put("/{partita_id}", response_model=StatoSessione, summary="Apre la sessione")
async def apri_sessione(
    partita_id: IdUuid,
    dati: AperturaSessione,
    response: Response,
    db: AsyncSession = Depends(get_sessione_db),
    servizio: ServizioSessioneLive = Depends(get_servizio_sessione),
) -> StatoSessione:
    try:
        stato, creata = await servizio.apri(db, partita_id, dati)
    except (ConflittoSessioneError, SessioneNonTrovataError) as e:
        raise _http(e) from e
    response.status_code = status.HTTP_201_CREATED if creata else status.HTTP_200_OK
    return stato


@router.get("/{partita_id}", response_model=StatoSessione, summary="Stato della sessione")
async def stato_sessione(
    partita_id: IdUuid,
    db: AsyncSession = Depends(get_sessione_db),
    servizio: ServizioSessioneLive = Depends(get_servizio_sessione),
) -> StatoSessione:
    try:
        return await servizio.stato(db, partita_id)
    except SessioneNonTrovataError as e:
        raise _http(e) from e


@router.post("/{partita_id}/eventi", response_model=EsitoInvioEventi, summary="Invia lanci")
async def invia_eventi(
    partita_id: IdUuid,
    dati: InvioEventi,
    db: AsyncSession = Depends(get_sessione_db),
    servizio: ServizioSessioneLive = Depends(get_servizio_sessione),
) -> EsitoInvioEventi:
    try:
        return await servizio.registra_eventi(db, partita_id, dati.eventi)
    except SessioneNonTrovataError as e:
        raise _http(e) from e


@router.put("/{partita_id}/foto/{foto_id}", response_model=EsitoFoto, summary="Invia una foto")
async def invia_foto(
    partita_id: IdUuid,
    foto_id: IdUuid,
    response: Response,
    file: UploadFile = File(...),
    ts_scatto: datetime = Form(...),
    tipo: TipoFoto = Form("periodica"),
    sha256: str | None = Form(default=None),
    db: AsyncSession = Depends(get_sessione_db),
    servizio: ServizioSessioneLive = Depends(get_servizio_sessione),
) -> EsitoFoto:
    limite = impostazioni.foto_max_mb * 1024 * 1024
    contenuto = await file.read(limite + 1)
    try:
        esito = await servizio.registra_foto(
            db,
            partita_id,
            foto_id,
            ts_scatto=ts_scatto,
            tipo=tipo,
            contenuto=contenuto,
            sha256_dichiarato=sha256,
        )
    except (SessioneNonTrovataError, ConflittoSessioneError, FotoNonValidaError) as e:
        raise _http(e) from e
    response.status_code = (
        status.HTTP_201_CREATED if esito.stato == "ricevuta" else status.HTTP_200_OK
    )
    return esito


@router.post("/{partita_id}/verifica", response_model=EsitoVerifica, summary="Cosa manca")
async def verifica_sessione(
    partita_id: IdUuid,
    dati: RichiestaVerifica,
    db: AsyncSession = Depends(get_sessione_db),
    servizio: ServizioSessioneLive = Depends(get_servizio_sessione),
) -> EsitoVerifica:
    try:
        return await servizio.verifica(db, partita_id, dati.eventi, dati.foto)
    except SessioneNonTrovataError as e:
        raise _http(e) from e


@router.post("/{partita_id}/chiudi", response_model=StatoSessione, summary="Chiude la sessione")
async def chiudi_sessione(
    partita_id: IdUuid,
    dati: ChiusuraSessione,
    db: AsyncSession = Depends(get_sessione_db),
    servizio: ServizioSessioneLive = Depends(get_servizio_sessione),
) -> StatoSessione:
    try:
        return await servizio.chiudi(db, partita_id, dati.ts_fine)
    except SessioneNonTrovataError as e:
        raise _http(e) from e
