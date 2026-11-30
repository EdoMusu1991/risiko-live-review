"""
Wrapper della trascrizione audio.

Per il prototipo: OpenAI Whisper API (`audio.transcriptions.create`)
con response_format='verbose_json' per ottenere timestamps per segmento.

Design:
- `Trascrittore` e' un'interfaccia astratta (Protocol)
- `TrascrittoreWhisperAPI` e' l'implementazione OpenAI
- `TrascrittoreFinto` per i test (usa una trascrizione pre-registrata)

Variabili d'ambiente:
- `OPENAI_API_KEY`: obbligatoria per TrascrittoreWhisperAPI
- `WHISPER_MODEL`: opzionale, default 'whisper-1'
"""

from __future__ import annotations
import os
from pathlib import Path
from typing import Protocol
from app.audio.tipi import (
    Trascrizione,
    SegmentoTrascritto,
    ParolaTrascritta,
)


class Trascrittore(Protocol):
    """Interfaccia per qualsiasi backend di trascrizione."""

    def trascrivi(self, audio_path: Path) -> Trascrizione: ...


class TrascrittoreWhisperAPI:
    """
    Trascrittore basato su OpenAI Whisper API.

    Note di costo (Maggio 2026): $0.006/min audio. Un video di 10 min
    costa $0.06.

    Limite: file max 25 MB. Per audio piu' lungo, splittare in chunk
    prima (TODO se necessario).
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "whisper-1",
        lingua: str = "it",
    ):
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
        if not self.api_key:
            raise RuntimeError(
                "OPENAI_API_KEY non configurata. Setta la variabile d'ambiente "
                "o passa api_key al costruttore."
            )
        self.model = model
        self.lingua = lingua

    def trascrivi(self, audio_path: Path) -> Trascrizione:
        # Import locale per non forzare openai come dipendenza globale
        # (utile per test che usano TrascrittoreFinto).
        from openai import OpenAI

        if not audio_path.exists():
            raise FileNotFoundError(f"Audio non trovato: {audio_path}")

        client = OpenAI(api_key=self.api_key)
        with audio_path.open("rb") as f:
            risposta = client.audio.transcriptions.create(
                model=self.model,
                file=f,
                language=self.lingua,
                response_format="verbose_json",
                timestamp_granularities=["segment", "word"],
            )

        return _converti_risposta_whisper(risposta)


def _converti_risposta_whisper(risposta) -> Trascrizione:
    """
    Converte la risposta `Transcription` di openai in `Trascrizione`.

    La forma esatta della risposta dipende dalla versione del SDK. Gestiamo
    sia oggetti pydantic che dict (alcuni client legacy ritornano dict).
    """

    def _attr(o, key):
        if isinstance(o, dict):
            return o.get(key)
        return getattr(o, key, None)

    lingua = _attr(risposta, "language") or "it"
    durata = float(_attr(risposta, "duration") or 0.0)
    testo_completo = _attr(risposta, "text") or ""

    segmenti_raw = _attr(risposta, "segments") or []
    parole_raw = _attr(risposta, "words") or []

    # Indicizza le parole per timestamp di inizio (utile per assegnarle ai segmenti).
    parole_per_inizio: list[ParolaTrascritta] = []
    for w in parole_raw:
        p = ParolaTrascritta(
            parola=str(_attr(w, "word") or "").strip(),
            ts_inizio=float(_attr(w, "start") or 0.0),
            ts_fine=float(_attr(w, "end") or 0.0),
            confidenza=None,
        )
        parole_per_inizio.append(p)

    segmenti: list[SegmentoTrascritto] = []
    for s in segmenti_raw:
        ts_in = float(_attr(s, "start") or 0.0)
        ts_fi = float(_attr(s, "end") or 0.0)
        # parole comprese in questo segmento (overlap temporale)
        parole_seg = tuple(
            w for w in parole_per_inizio
            if w.ts_inizio >= ts_in - 1e-3 and w.ts_inizio < ts_fi + 1e-3
        )
        segmenti.append(
            SegmentoTrascritto(
                testo=str(_attr(s, "text") or "").strip(),
                ts_inizio=ts_in,
                ts_fine=ts_fi,
                parole=parole_seg,
            )
        )

    return Trascrizione(
        lingua=lingua,
        durata_sec=durata,
        segmenti=tuple(segmenti),
        testo_completo=testo_completo,
    )


class TrascrittoreFinto:
    """
    Trascrittore deterministico per test.

    Restituisce sempre la stessa trascrizione, ignorando il file audio.
    Utile per i test del parser/correlatore senza chiamare la rete.
    """

    def __init__(self, trascrizione: Trascrizione):
        self._tr = trascrizione

    def trascrivi(self, audio_path: Path) -> Trascrizione:
        return self._tr


__all__ = [
    "Trascrittore",
    "TrascrittoreWhisperAPI",
    "TrascrittoreFinto",
]
