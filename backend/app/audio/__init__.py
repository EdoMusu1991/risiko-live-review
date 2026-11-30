"""
Modulo `app.audio`: pipeline trascrizione audio → eventi strutturati.

Pipeline a 3 stadi:

1. **Estrazione audio** (`estrazione.py`): da uno o piu' video .mp4 produce
   un singolo file audio mono 16kHz adatto a Whisper. Richiede ffmpeg.

2. **Trascrizione** (`trascrizione.py`): wrapper OpenAI Whisper API. Espone
   un protocollo `Trascrittore` con due implementazioni: `TrascrittoreWhisperAPI`
   (rete) e `TrascrittoreFinto` (deterministico, per test).

3. **Parsing** (`parser.py`): da una `Trascrizione` produce `EventoAudio`
   strutturati (dichiarazione_valore / menzione_territorio / azione) usando
   dizionari italiano in `dati/` (territori Risiko + numeri italiani).

Output finale = `list[EventoAudio]`, persistito come `EventoGrezzo` (ORM)
con `fonte=FonteEvento.AUDIO` tramite `app.servizi.audio_servizio`.

Il modulo e' "offline-pure" per default: i dizionari + parser non hanno
dipendenze esterne. Whisper e ffmpeg sono richiesti solo per usare le
funzioni di trascrizione/estrazione, non per il parsing puro.
"""

from app.audio.parser import estrai_eventi
from app.audio.tipi import (
    EventoAudio,
    ParolaTrascritta,
    SegmentoTrascritto,
    TipoAzione,
    TipoEventoAudio,
    Trascrizione,
)

__all__ = [
    "EventoAudio",
    "ParolaTrascritta",
    "SegmentoTrascritto",
    "TipoAzione",
    "TipoEventoAudio",
    "Trascrizione",
    "estrai_eventi",
]
