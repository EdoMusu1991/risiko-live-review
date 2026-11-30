"""Schemi del calcolo della fortuna ai dadi (Fase 7 della roadmap)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.modelli import ColoreGiocatore

Giudizio = Literal[
    "molto sfortunato", "sfortunato", "nella media", "fortunato", "molto fortunato"
]


class BilancioRuolo(BaseModel):
    """Armate in attacco o in difesa: reali contro attese."""

    n_scontri: int
    inflitte: int = Field(description="Armate tolte all'avversario")
    inflitte_attese: float
    perse: int
    perse_attese: float
    scarto: float = Field(
        description="Armate tolte in piu' (+) o in meno (-) rispetto all'atteso"
    )
    z: float | None = Field(
        description="Scarto in deviazioni standard; None senza scontri"
    )


class DadiGiocatore(BaseModel):
    n_dadi: int
    media: float | None
    facce: list[int] = Field(description="Quante volte e' uscito 1, 2, ... 6")
    chi_quadro: float | None = Field(
        description="Distanza da un dado onesto (5 gradi di liberta')"
    )
    distribuzione_anomala: bool = Field(
        description="chi_quadro oltre 11,07 (soglia del 5%)"
    )


class FortunaGiocatore(BaseModel):
    giocatore_id: str
    nome: str
    colore: ColoreGiocatore
    attacco: BilancioRuolo
    difesa: BilancioRuolo
    scarto_totale: float = Field(description="Armate di fortuna nette, attacco + difesa")
    z_totale: float | None
    giudizio: Giudizio
    dadi: DadiGiocatore


class Sdadata(BaseModel):
    ts: datetime
    dadi: list[int]
    somma: int


class FortunaPartita(BaseModel):
    partita_id: str
    n_scontri: int
    giocatori: list[FortunaGiocatore]
    sdadate: list[Sdadata] = Field(
        description=(
            "Lanci di 2 soli dadi attaccante non legati a un attacco. "
            "Chi ha sdadato non e' ancora attribuito."
        )
    )
    avvisi: list[str] = Field(default_factory=list)
