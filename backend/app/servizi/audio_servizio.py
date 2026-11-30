"""
Servizio audio: orchestrazione della pipeline trascrizione → eventi grezzi.

Responsabilita':
- Convertire `EventoAudio` (dataclass del modulo `app.audio`) in
  `EventoGrezzoCreazione` (schema Pydantic del backend).
- Salvare in batch gli eventi grezzi nel DB con `fonte=AUDIO` e il
  `TipoEvento.AUDIO_*` appropriato.
- Calcolare il timestamp assoluto sommando `offset_sec` all'inizio del
  video di riferimento.

Il servizio NON chiama Whisper ne' ffmpeg direttamente: questi sono
moduli a parte. Il servizio orchestra. La separazione consente di:
- Testare l'integrazione DB senza chiamate API
- Sostituire facilmente Whisper con whisper.cpp in futuro
- Lanciare la pipeline da una trascrizione gia' fatta (utile per
  test e per ri-elaborare dopo aver migliorato il parser)
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.audio import EventoAudio, Trascrizione, estrai_eventi
from app.modelli import EventoGrezzo, FonteEvento, TipoEvento
from app.schemi.partita import EventoGrezzoCreazione
from app.servizi.partita_servizio import ServizioEventiGrezzi, ServizioPartita


# Mapping da TipoEventoAudio (parser) a TipoEvento (modello ORM).
_MAPPA_TIPO_AUDIO: Final[dict[str, TipoEvento]] = {
    "dichiarazione_valore": TipoEvento.AUDIO_DICHIARAZIONE_VALORE,
    "menzione_territorio": TipoEvento.AUDIO_MENZIONE_TERRITORIO,
    "azione": TipoEvento.AUDIO_AZIONE,
}


class ServizioAudio:
    """Persistenza e gestione degli eventi audio per una partita."""

    @staticmethod
    def evento_audio_a_creazione(
        evento_audio: EventoAudio,
        ts_inizio_video: datetime,
    ) -> EventoGrezzoCreazione:
        """
        Converte un `EventoAudio` (offset relativo all'audio) in un
        `EventoGrezzoCreazione` (timestamp assoluto) pronto per il DB.

        Il timestamp assoluto si calcola sommando `evento_audio.ts_inizio`
        (secondi dall'inizio dell'audio) al `ts_inizio_video` della partita.
        Si assume che l'audio sia stato estratto dal video, quindi gli
        offset sono allineati.

        Il payload `dati` mantiene:
        - il testo originale ("testo_grezzo")
        - i campi specifici del tipo (valori / territorio_id / azione+da+a)
        - confidenza_parsing (oltre a `confidenza` che il backend usa come
          campo top-level)
        - offset_sec_inizio / offset_sec_fine per ritorno al punto del video
        """
        tipo_orm = _MAPPA_TIPO_AUDIO.get(evento_audio.tipo)
        if tipo_orm is None:
            raise ValueError(
                f"Tipo evento audio non mappato: {evento_audio.tipo!r}"
            )

        ts_assoluto = ts_inizio_video + timedelta(seconds=evento_audio.ts_inizio)

        dati: dict[str, object] = {
            "testo_grezzo": evento_audio.testo,
            "offset_sec_inizio": evento_audio.ts_inizio,
            "offset_sec_fine": evento_audio.ts_fine,
            "confidenza_parsing": evento_audio.confidenza,
            **evento_audio.dati,
        }

        return EventoGrezzoCreazione(
            ts_evento=ts_assoluto,
            tipo=tipo_orm,
            fonte=FonteEvento.AUDIO,
            confidenza=evento_audio.confidenza,
            dati=dati,
        )

    @staticmethod
    async def salva_eventi_audio(
        db: AsyncSession,
        partita_id: str,
        eventi_audio: Sequence[EventoAudio],
        ts_inizio_video: datetime,
    ) -> list[EventoGrezzo]:
        """
        Persiste in batch una lista di `EventoAudio` come `EventoGrezzo`
        nel DB. Verifica che la partita esista (solleva `PartitaInesistenteError`
        se no).

        Returns: lista degli `EventoGrezzo` creati, con id assegnato.
        """
        # Verifica partita esista
        await ServizioPartita.trova_per_id(db, partita_id)

        if not eventi_audio:
            return []

        creazioni = [
            ServizioAudio.evento_audio_a_creazione(e, ts_inizio_video)
            for e in eventi_audio
        ]
        return list(
            await ServizioEventiGrezzi.aggiungi_batch(db, partita_id, creazioni)
        )

    @staticmethod
    async def parsa_e_salva_trascrizione(
        db: AsyncSession,
        partita_id: str,
        trascrizione: Trascrizione,
        ts_inizio_video: datetime,
    ) -> list[EventoGrezzo]:
        """
        Pipeline completa offline: trascrizione → parser → DB.

        Equivalente del CLI `app.cli.parsa_trascrizione` ma con
        persistenza nel DB invece che JSON su stdout.
        Non chiama Whisper: la trascrizione e' un input gia' fatto
        (utile per test, debug, ri-elaborazione).
        """
        eventi_audio = estrai_eventi(trascrizione)
        return await ServizioAudio.salva_eventi_audio(
            db, partita_id, eventi_audio, ts_inizio_video,
        )

    @staticmethod
    def conta_per_tipo(
        eventi_audio: Sequence[EventoAudio],
    ) -> dict[str, int]:
        """
        Statistica di servizio: quanti eventi per ciascun tipo.
        Utile per dashboard / risposta endpoint.
        """
        conteggi: dict[str, int] = {}
        for e in eventi_audio:
            conteggi[e.tipo] = conteggi.get(e.tipo, 0) + 1
        return conteggi
