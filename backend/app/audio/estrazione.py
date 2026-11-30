"""
Estrazione dell'audio da un file video tramite ffmpeg.

Whisper API accetta vari formati ma per minimizzare la dimensione (limite
25 MB) estraiamo in MP3 16 kHz mono. Questo:
- Riduce ~10x rispetto a WAV
- Mantiene qualita' largamente sufficiente per il parlato (Whisper e'
  ottimizzato per ~16 kHz)
- Mono perche' un'unica fonte di parlato per il club di gioco
"""

from __future__ import annotations
import subprocess
from pathlib import Path
from dataclasses import dataclass


@dataclass(frozen=True)
class RisultatoEstrazione:
    path_audio: Path
    durata_sec: float
    dimensione_byte: int


def estrai_audio(
    path_video: Path,
    path_output: Path | None = None,
    bitrate: str = "64k",
    sample_rate: int = 16000,
) -> RisultatoEstrazione:
    """
    Estrae traccia audio da `path_video` come MP3 mono.

    Se `path_output` e' None, salva accanto al video con suffisso `.mp3`.

    Raises:
        FileNotFoundError: video non esistente
        RuntimeError: ffmpeg non disponibile o conversione fallita
    """
    if not path_video.exists():
        raise FileNotFoundError(f"Video non trovato: {path_video}")

    if path_output is None:
        path_output = path_video.with_suffix(".mp3")

    cmd = [
        "ffmpeg",
        "-y",                     # sovrascrivi senza chiedere
        "-i", str(path_video),
        "-vn",                    # niente video
        "-ac", "1",               # mono
        "-ar", str(sample_rate),  # 16 kHz
        "-b:a", bitrate,          # bitrate audio
        "-loglevel", "error",
        str(path_output),
    ]

    try:
        proc = subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            text=True,
            timeout=600,  # 10 min di processing massimo
        )
    except FileNotFoundError as e:
        raise RuntimeError(
            "ffmpeg non disponibile. Installalo con `apt install ffmpeg` "
            "o equivalente."
        ) from e
    except subprocess.CalledProcessError as e:
        raise RuntimeError(
            f"ffmpeg fallito (exit {e.returncode}): {e.stderr}"
        ) from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(
            "ffmpeg ha superato il timeout di 10 minuti. Video troppo lungo?"
        ) from e

    durata = _leggi_durata_audio(path_output)
    dim = path_output.stat().st_size
    return RisultatoEstrazione(
        path_audio=path_output,
        durata_sec=durata,
        dimensione_byte=dim,
    )


def _leggi_durata_audio(path: Path) -> float:
    """Estrai durata in secondi via ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        out = subprocess.run(
            cmd, check=True, capture_output=True, text=True, timeout=30
        )
        return float(out.stdout.strip() or 0.0)
    except (subprocess.CalledProcessError, ValueError, FileNotFoundError):
        return 0.0


__all__ = ["estrai_audio", "RisultatoEstrazione"]
