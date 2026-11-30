"""
File delle foto della sessione live: `<radice>/<partita_id>/<foto_id>.<ext>`.

La scrittura passa da un file temporaneo e poi un rename: un invio
interrotto a meta' non lascia mai una foto troncata al suo posto.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

_ID_VALIDO = re.compile(r"^[0-9a-fA-F-]{36}$")


class StorageFotoError(Exception):
    pass


def estensione_immagine(contenuto: bytes) -> str | None:
    """'jpg' o 'png' dai primi byte, None se non e' un'immagine supportata."""
    if contenuto[:3] == b"\xff\xd8\xff":
        return "jpg"
    if contenuto[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return None


class StorageFoto:
    def __init__(self, cartella_radice: Path) -> None:
        self._radice = cartella_radice

    @property
    def cartella_radice(self) -> Path:
        return self._radice

    def percorso(self, partita_id: str, foto_id: str, estensione: str) -> Path:
        for valore in (partita_id, foto_id):
            if not _ID_VALIDO.match(valore):
                raise StorageFotoError(f"Id non valido: {valore!r}")
        return self._radice / partita_id / f"{foto_id}.{estensione}"

    def salva(self, partita_id: str, foto_id: str, estensione: str, contenuto: bytes) -> Path:
        destinazione = self.percorso(partita_id, foto_id, estensione)
        destinazione.parent.mkdir(parents=True, exist_ok=True)
        fd, temporaneo = tempfile.mkstemp(dir=destinazione.parent, suffix=".parziale")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(contenuto)
            os.replace(temporaneo, destinazione)
        except BaseException:
            Path(temporaneo).unlink(missing_ok=True)
            raise
        return destinazione
