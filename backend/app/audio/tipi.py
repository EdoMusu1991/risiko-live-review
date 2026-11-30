"""
Tipi dati per la pipeline audio.

Tutti gli eventi audio condividono `ts_inizio`/`ts_fine` (secondi dall'inizio
del video) e `testo` (parole originali da Whisper). Sono pensati per essere
serializzati in JSON e salvati nel bundle accanto a `eventi.jsonl`.
"""

from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Literal, Any


# Whisper produce timestamps a livello di parola; un "segmento" e' un
# raggruppamento (tipicamente 5-15s di parlato).
@dataclass(frozen=True)
class ParolaTrascritta:
    """Singola parola trascritta da Whisper con timestamp."""
    parola: str
    ts_inizio: float  # secondi dall'inizio audio
    ts_fine: float
    confidenza: float | None = None  # 0..1 se disponibile (verbose_json)


@dataclass(frozen=True)
class SegmentoTrascritto:
    """
    Segmento di trascrizione: frase o porzione di frase con timestamp
    e parole individuali. Whisper produce naturalmente questi segmenti.
    """
    testo: str
    ts_inizio: float
    ts_fine: float
    parole: tuple[ParolaTrascritta, ...]


@dataclass(frozen=True)
class Trascrizione:
    """Risultato completo di Whisper per un file audio."""
    lingua: str
    durata_sec: float
    segmenti: tuple[SegmentoTrascritto, ...]
    testo_completo: str


# ============================================================================
# Eventi audio strutturati (output del parser)
# ============================================================================

TipoEventoAudio = Literal[
    "dichiarazione_valore",
    "menzione_territorio",
    "azione",
]

TipoAzione = Literal[
    "attacco",
    "difesa",
    "rinforzo",
    "spostamento",
    "passa_turno",
    "rinuncia",
    "conquista",
]


@dataclass(frozen=True)
class EventoAudio:
    """
    Evento estratto dalla trascrizione, con timestamp video.
    `dati` ha schema variabile in base a `tipo`.
    """
    tipo: TipoEventoAudio
    ts_inizio: float
    ts_fine: float
    testo: str          # testo originale che ha generato l'evento
    confidenza: float   # 0..1 confidenza del parser (non di whisper)
    dati: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


__all__ = [
    "ParolaTrascritta",
    "SegmentoTrascritto",
    "Trascrizione",
    "TipoEventoAudio",
    "TipoAzione",
    "EventoAudio",
]
