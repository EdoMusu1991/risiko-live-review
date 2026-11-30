"""Endpoint della fortuna ai dadi per giocatore (calcolata al volo)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.configurazione import get_sessione_db
from app.modelli import EventoGrezzo, EventoValidato, Partita
from app.schemi.fortuna_dadi import FortunaPartita
from app.servizi.fortuna_dadi_servizio import calcola_fortuna
from app.servizi.statistiche_partita_servizio import derivare_difensori_per_evento

router = APIRouter(prefix="/partite", tags=["statistiche"])


@router.get(
    "/{partita_id}/fortuna-dadi",
    response_model=FortunaPartita,
    summary="Fortuna ai dadi per giocatore: reale contro atteso",
)
async def fortuna_dadi(
    partita_id: str,
    db: AsyncSession = Depends(get_sessione_db),
) -> FortunaPartita:
    partita = await db.get(Partita, partita_id, options=[selectinload(Partita.giocatori)])
    if partita is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Partita {partita_id} non trovata")

    validati = list(
        (
            await db.scalars(
                select(EventoValidato)
                .where(EventoValidato.partita_id == partita_id)
                .order_by(EventoValidato.ts_evento)
            )
        ).all()
    )
    grezzi = list(
        (
            await db.scalars(select(EventoGrezzo).where(EventoGrezzo.partita_id == partita_id))
        ).all()
    )
    return calcola_fortuna(
        partita_id,
        list(partita.giocatori),
        validati,
        derivare_difensori_per_evento(partita, validati),
        grezzi,
    )
