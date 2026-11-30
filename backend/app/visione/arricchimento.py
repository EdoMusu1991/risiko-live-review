"""
Arricchimento dei rilevamenti con colore e territorio.

Il modello di rilevamento restituisce solo box e classe. Qui si aggiungono:
- il colore di ogni carro, con il classificatore K-means in spazio LAB di
  risiko_webapp, vincolato ai colori dei giocatori della partita;
- il territorio, con i poligoni core / territorio / riserva.

Come in risiko_webapp, i box piu' grandi di `bbox_max_px` (riferiti alla
plancia 922x518, scalati sul frame reale) vengono scartati: sono quasi
sempre falsi positivi su intere regioni della plancia.

Richiede OpenCV e numpy (extra `[cv]`).
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from app.visione.mappa_territori import (
    DIMENSIONI_RIFERIMENTO,
    PERCORSO_TERRITORI_DEFAULT,
    MappaTerritori,
)

if TYPE_CHECKING:
    from app.servizi.cv_servizio import DetectionCV

_log = logging.getLogger(__name__)


class ArricchimentoError(Exception):
    """Frame non leggibile o OpenCV assente."""


class ArricchitoreDetection:
    def __init__(
        self,
        *,
        percorso_territori: Path = PERCORSO_TERRITORI_DEFAULT,
        bbox_max_px: int = 200,
    ) -> None:
        self._percorso_territori = percorso_territori
        self._bbox_max_px = bbox_max_px
        self._mappe: dict[tuple[int, int], MappaTerritori] = {}

    def _mappa(self, dimensioni: tuple[int, int]) -> MappaTerritori:
        if dimensioni not in self._mappe:
            self._mappe[dimensioni] = MappaTerritori.da_file_via(
                self._percorso_territori, dimensioni_frame=dimensioni
            )
        return self._mappe[dimensioni]

    def arricchisci(
        self,
        percorso_frame: Path,
        detection: list[DetectionCV],
        colori_attivi: list[str],
    ) -> list[DetectionCV]:
        try:
            import cv2

            from app.visione.classificatore_colori import classifica_carri_kmeans
        except ImportError as e:
            raise ArricchimentoError(
                "OpenCV non installato: esegui pip install -e \".[cv]\""
            ) from e

        img = cv2.imread(str(percorso_frame))
        if img is None:
            raise ArricchimentoError(f"Frame non leggibile: {percorso_frame}")
        altezza, larghezza = img.shape[:2]

        scala = larghezza / DIMENSIONI_RIFERIMENTO[0]
        limite = self._bbox_max_px * scala
        tenute = [d for d in detection if d.bbox[2] <= limite and d.bbox[3] <= limite]
        scartate = len(detection) - len(tenute)
        if scartate:
            _log.info("Scartati %d box piu' grandi di %.0f px", scartate, limite)
        if not tenute:
            return []

        # formato atteso dal classificatore della webapp: centro + dimensioni
        dets = [
            {
                "x": d.bbox[0] + d.bbox[2] / 2,
                "y": d.bbox[1] + d.bbox[3] / 2,
                "width": d.bbox[2],
                "height": d.bbox[3],
                "confidence": d.confidence,
            }
            for d in tenute
        ]

        colori: dict[int, tuple[str, bool]] = classifica_carri_kmeans(
            dets,
            img,
            num_giocatori=len(colori_attivi) if colori_attivi else 6,
            colori_attivi=list(colori_attivi) or None,
            log=_log,
        )
        territori = self._mappa((larghezza, altezza)).assegna(
            [(float(d["x"]), float(d["y"])) for d in dets]
        )

        risultato: list[DetectionCV] = []
        for i, det in enumerate(tenute):
            colore, sicuro = colori.get(i, (None, False))
            extra: dict[str, object] = {
                "colore_sicuro": sicuro,
                "territorio_da_poligoni": territori[i],
            }
            risultato.append(
                replace(
                    det,
                    territorio=det.territorio or territori[i],
                    colore=det.colore or colore,
                    scomposizione=[*det.scomposizione, extra],
                )
            )
        return risultato
