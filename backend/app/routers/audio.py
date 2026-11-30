"""
Router audio: endpoint per la pipeline audio.

Per ora un solo endpoint di **fase 1**, offline-pure:
  POST /api/partite/{partita_id}/audio/trascrizioni
    → riceve una trascrizione gia' fatta (JSON), la parsa, salva gli
      eventi nel DB come `EventoGrezzo` con `fonte=AUDIO`.

In **fase 2** aggiungeremo:
  POST /api/partite/{partita_id}/audio/analizza
    → estrae audio dal video con ffmpeg, chiama Whisper, parsa, salva.

In **fase 3**:
  GET /api/partite/{partita_id}/audio/correlazioni
    → cross-check con eventi BLE e produce stato verde/giallo/rosso.

Architettura intenzionale: separare "parsa trascrizione gia' pronta" da
"chiama Whisper" rende possibile testare end-to-end senza chiamate
esterne e senza spendere API.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.audio.tipi import (
    ParolaTrascritta,
    SegmentoTrascritto,
    Trascrizione,
)
from app.configurazione import get_sessione_db
from app.schemi.partita import EventoGrezzoLettura
from app.servizi import PartitaInesistenteError
from app.servizi.audio_servizio import ServizioAudio


router = APIRouter(prefix="/partite/{partita_id}/audio", tags=["audio"])


# ============================================================================
# Schemi richiesta/risposta (interni al router audio)
# ============================================================================


class ParolaTrascrittaInput(BaseModel):
    """Singola parola trascritta. `confidenza` opzionale."""

    parola: str
    ts_inizio: float = Field(ge=0)
    ts_fine: float = Field(ge=0)
    confidenza: float | None = Field(default=None, ge=0.0, le=1.0)


class SegmentoTrascrittoInput(BaseModel):
    """Segmento (frase) trascritto da Whisper."""

    testo: str
    ts_inizio: float = Field(ge=0)
    ts_fine: float = Field(ge=0)
    parole: list[ParolaTrascrittaInput] = Field(default_factory=list)


class TrascrizioneInput(BaseModel):
    """
    Trascrizione completa di un audio + ts di inizio video.

    `ts_inizio_video` e' obbligatorio: serve a calcolare i timestamp
    assoluti degli eventi (`ts_evento = ts_inizio_video + offset_sec`).
    """

    ts_inizio_video: datetime
    lingua: str = "it"
    durata_sec: float = Field(ge=0)
    segmenti: list[SegmentoTrascrittoInput]
    testo_completo: str | None = None


class RisultatoParsing(BaseModel):
    """Risultato dell'invocazione di parse-trascrizione."""

    partita_id: str
    n_eventi_creati: int
    eventi_per_tipo: dict[str, int]
    eventi: list[EventoGrezzoLettura]


# ============================================================================
# Helper: input Pydantic → dataclass interna
# ============================================================================


def _input_a_trascrizione(input_: TrascrizioneInput) -> Trascrizione:
    """Converte lo schema Pydantic dell'API alla dataclass del modulo audio."""
    segmenti = tuple(
        SegmentoTrascritto(
            testo=s.testo,
            ts_inizio=s.ts_inizio,
            ts_fine=s.ts_fine,
            parole=tuple(
                ParolaTrascritta(
                    parola=p.parola,
                    ts_inizio=p.ts_inizio,
                    ts_fine=p.ts_fine,
                    confidenza=p.confidenza,
                )
                for p in s.parole
            ),
        )
        for s in input_.segmenti
    )
    return Trascrizione(
        lingua=input_.lingua,
        durata_sec=input_.durata_sec,
        segmenti=segmenti,
        testo_completo=(
            input_.testo_completo
            if input_.testo_completo is not None
            else " ".join(s.testo for s in input_.segmenti)
        ),
    )


# ============================================================================
# Endpoint
# ============================================================================


@router.post(
    "/trascrizioni",
    response_model=RisultatoParsing,
    status_code=status.HTTP_201_CREATED,
    summary="Parsa una trascrizione e crea eventi grezzi audio",
)
async def parsa_trascrizione(
    partita_id: str,
    payload: TrascrizioneInput,
    db: AsyncSession = Depends(get_sessione_db),
) -> dict[str, Any]:
    """
    Riceve una trascrizione gia' fatta (es. output di Whisper),
    la parsa per estrarre eventi audio (dichiarazioni dadi,
    menzioni territori, azioni), e li salva come `EventoGrezzo`
    con `fonte=AUDIO`.

    Idempotenza: questo endpoint NON deduplica. Una seconda chiamata
    con lo stesso input creera' eventi duplicati. La gestione della
    deduplicazione e' demandata al chiamante (es. cancellare prima
    gli eventi AUDIO esistenti se si vuole ri-elaborare).

    Errori:
    - 404 se la partita non esiste
    - 400 se l'input non e' parsabile
    """
    try:
        trascrizione = _input_a_trascrizione(payload)
    except (ValueError, TypeError) as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Trascrizione malformata: {e}",
        ) from e

    try:
        eventi_orm = await ServizioAudio.parsa_e_salva_trascrizione(
            db=db,
            partita_id=partita_id,
            trascrizione=trascrizione,
            ts_inizio_video=payload.ts_inizio_video,
        )
    except PartitaInesistenteError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e

    # Riproduciamo le statistiche per tipo
    from app.audio import estrai_eventi
    eventi_audio = estrai_eventi(trascrizione)
    eventi_per_tipo = ServizioAudio.conta_per_tipo(eventi_audio)

    return {
        "partita_id": partita_id,
        "n_eventi_creati": len(eventi_orm),
        "eventi_per_tipo": eventi_per_tipo,
        "eventi": eventi_orm,
    }
