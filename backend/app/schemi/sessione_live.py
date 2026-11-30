"""
Schemi della sessione live: l'app invia lanci e foto un po' alla volta.

Tutti gli id (partita, lancio, foto) li genera il telefono: lo stesso
invio ripetuto non crea doppioni, quindi l'app puo' riprovare senza
preoccuparsi di cosa e' gia' arrivato.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemi.partita import GiocatorePartitaCreazione

TipoFoto = Literal["periodica", "lancio", "calibrazione", "finale"]
FonteEventoLive = Literal["dado_ble", "manuale", "sistema"]

_UUID = r"^[0-9a-fA-F-]{36}$"


class AperturaSessione(BaseModel):
    """Dati della partita, mandati prima del primo lancio."""

    ts_inizio: datetime
    luogo: str | None = Field(default=None, max_length=200)
    note: str | None = None
    giocatori: list[GiocatorePartitaCreazione] = Field(min_length=2, max_length=6)

    @model_validator(mode="after")
    def _colori_e_posti_unici(self) -> AperturaSessione:
        colori = [g.colore for g in self.giocatori]
        posti = [g.ordine_seduta for g in self.giocatori]
        if len(set(colori)) != len(colori):
            raise ValueError("I colori dei giocatori devono essere diversi")
        if len(set(posti)) != len(posti):
            raise ValueError("Due giocatori hanno lo stesso ordine di seduta")
        return self


class EventoLive(BaseModel):
    """Un evento (di solito un lancio di un dado), stesso formato di eventi.jsonl."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(pattern=_UUID)
    ts_evento: datetime
    tipo: str
    fonte: FonteEventoLive
    confidenza: float = Field(default=1.0, ge=0, le=1)
    dati: dict[str, Any] = Field(default_factory=dict)


class InvioEventi(BaseModel):
    eventi: list[EventoLive] = Field(min_length=1, max_length=500)


class EsitoInvioEventi(BaseModel):
    """Cosa e' successo a ogni id: l'app cancella dal telefono `ricevuti` e `gia_presenti`."""

    ricevuti: list[str]
    gia_presenti: list[str]
    scartati: dict[str, str] = Field(
        default_factory=dict, description="id -> motivo (da non ritentare)"
    )


class EsitoFoto(BaseModel):
    id: str
    stato: Literal["ricevuta", "gia_presente"]
    dimensione_byte: int


class RichiestaVerifica(BaseModel):
    """L'app manda gli id che ha ancora in coda; il server dice quali mancano."""

    eventi: list[str] = Field(default_factory=list, max_length=20000)
    foto: list[str] = Field(default_factory=list, max_length=5000)


class EsitoVerifica(BaseModel):
    eventi_mancanti: list[str]
    foto_mancanti: list[str]


class ChiusuraSessione(BaseModel):
    ts_fine: datetime


class StatoSessione(BaseModel):
    partita_id: str
    ts_inizio: datetime
    ts_fine: datetime | None
    chiusa: bool
    n_giocatori: int
    n_eventi: int
    n_foto: int
    ultimo_evento: datetime | None
    ultima_foto: datetime | None
