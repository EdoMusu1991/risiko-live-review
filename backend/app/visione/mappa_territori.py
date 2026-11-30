"""
Mappa carro -> territorio sulla plancia raddrizzata.

Usa gli stessi poligoni di risiko_webapp ("risiko-scores", il riconoscimento
carri di risiko_dashboard), annotati con VIA su `plancia_riferimento.jpg`
(922x518). Ogni territorio ha fino a tre poligoni:

- `core`: la zona centrale, dove i carri stanno quasi sempre;
- `territorio`: il contorno completo;
- `riserva`: zona di ripiego, usata solo se il territorio e' rimasto
  senza carri (copre i mucchi che sbordano).

Assegnazione di ogni rilevamento (centro del box), in tre passate:
1. primo poligono `core` che lo contiene;
2. se libero, primo poligono `territorio` che lo contiene;
3. se ancora libero, poligono `riserva` di un territorio rimasto vuoto.

Modulo puro: nessuna dipendenza da OpenCV.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

#: Dimensioni dell'immagine su cui sono stati disegnati i poligoni.
DIMENSIONI_RIFERIMENTO: tuple[int, int] = (922, 518)

PERCORSO_TERRITORI_DEFAULT = Path(__file__).parent / "dati" / "territori.json"
PERCORSO_PLANCIA_DEFAULT = Path(__file__).parent / "dati" / "plancia_riferimento.jpg"

#: Etichette abbreviate della webapp -> slug del `risiko_engine`.
#: Le etichette non presenti qui sono gia' uguali allo slug.
NOME_WEBAPP_A_MOTORE: dict[str, str] = {
    "afga": "afghanistan",
    "afr_nord": "africa_settentrionale",
    "afr_sud": "africa_meridionale",
    "afr_orien": "africa_orientale",
    "am_centrale": "america_centrale",
    "aust_occ": "australia_occidentale",
    "aust_ori": "australia_orientale",
    "eu_mer": "europa_meridionale",
    "eu_occ": "europa_occidentale",
    "eu_sett": "europa_settentrionale",
    "egg": "egitto",
    "gbr": "gran_bretagna",
    "giapp": "giappone",
    "indo": "indonesia",
    "isla": "islanda",
    "jacu": "jacuzia",
    "kam": "kamchatka",
    "madag": "madagascar",
    "med_ori": "medio_oriente",
    "mong": "mongolia",
    "nuo_gui": "nuova_guinea",
    "scan": "scandinavia",
    "siam": "asia_sudorientale",
    "su_occ": "stati_occidentali",
    "su_orien": "stati_orientali",
    "tnordovest": "territori_nordovest",
}

_SUFFISSI_ZONA = (("_core", "core"), ("_territorio", "territorio"), ("_riserva", "riserva"))

Punto = tuple[float, float]
Poligono = list[Punto]


class MappaTerritoriError(Exception):
    """File dei poligoni mancante o malformato."""


@dataclass(frozen=True)
class ZoneTerritorio:
    core: Poligono | None
    territorio: Poligono | None
    riserva: Poligono | None


def punto_nel_poligono(punto: Punto, poligono: Sequence[Punto]) -> bool:
    """Ray casting; i punti sul bordo contano come dentro (come cv2.pointPolygonTest >= 0)."""
    x, y = punto
    n = len(poligono)
    if n < 3:
        return False
    dentro = False
    j = n - 1
    for i in range(n):
        xi, yi = poligono[i]
        xj, yj = poligono[j]
        # bordo: punto allineato e compreso nel segmento
        cross = (xj - xi) * (y - yi) - (yj - yi) * (x - xi)
        if (
            abs(cross) < 1e-9
            and min(xi, xj) <= x <= max(xi, xj)
            and min(yi, yj) <= y <= max(yi, yj)
        ):
            return True
        if (yi > y) != (yj > y):
            x_incrocio = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < x_incrocio:
                dentro = not dentro
        j = i
    return dentro


class MappaTerritori:
    """Poligoni dei 42 territori, in coordinate della vista raddrizzata."""

    def __init__(self, zone: dict[str, ZoneTerritorio]) -> None:
        self._zone = dict(sorted(zone.items()))

    @property
    def territori(self) -> list[str]:
        return list(self._zone)

    def zone(self, territorio: str) -> ZoneTerritorio:
        return self._zone[territorio]

    @classmethod
    def da_file_via(
        cls,
        percorso: Path = PERCORSO_TERRITORI_DEFAULT,
        *,
        dimensioni_frame: tuple[int, int] | None = None,
        dimensioni_riferimento: tuple[int, int] = DIMENSIONI_RIFERIMENTO,
    ) -> MappaTerritori:
        """
        Carica l'export VIA di risiko_webapp.

        Se `dimensioni_frame` e' diversa da quella del riferimento, scala i
        poligoni in proporzione. Vale solo se il frame raddrizzato e' la
        stessa plancia di riferimento ridimensionata.
        """
        try:
            dati = json.loads(percorso.read_text(encoding="utf-8"))
            regioni = next(iter(dati.values()))["regions"]
        except (OSError, ValueError, StopIteration, KeyError, TypeError) as e:
            raise MappaTerritoriError(f"Poligoni non leggibili da {percorso}: {e}") from e

        sx = sy = 1.0
        if dimensioni_frame is not None and dimensioni_frame != dimensioni_riferimento:
            sx = dimensioni_frame[0] / dimensioni_riferimento[0]
            sy = dimensioni_frame[1] / dimensioni_riferimento[1]

        grezze: dict[str, dict[str, Poligono]] = {}
        for regione in regioni.values():
            etichetta = str(regione["region_attributes"].get("label", "")).strip().lower()
            forma = regione["shape_attributes"]
            for suffisso, zona in _SUFFISSI_ZONA:
                if etichetta.endswith(suffisso):
                    corto = etichetta[: -len(suffisso)]
                    slug = NOME_WEBAPP_A_MOTORE.get(corto, corto)
                    punti = [
                        (float(x) * sx, float(y) * sy)
                        for x, y in zip(forma["all_points_x"], forma["all_points_y"], strict=True)
                    ]
                    grezze.setdefault(slug, {})[zona] = punti
                    break

        zone = {
            slug: ZoneTerritorio(
                core=p.get("core"), territorio=p.get("territorio"), riserva=p.get("riserva")
            )
            for slug, p in grezze.items()
        }
        return cls(zone)

    def assegna(self, centri: Sequence[Punto]) -> list[str | None]:
        """Territorio di ogni centro (stesso ordine), None se fuori da tutti i poligoni."""
        risultato: list[str | None] = [None] * len(centri)

        for zona in ("core", "territorio"):
            for i, centro in enumerate(centri):
                if risultato[i] is not None:
                    continue
                for slug, z in self._zone.items():
                    poligono = getattr(z, zona)
                    if poligono and punto_nel_poligono(centro, poligono):
                        risultato[i] = slug
                        break

        occupati = {t for t in risultato if t is not None}
        for i, centro in enumerate(centri):
            if risultato[i] is not None:
                continue
            for slug, z in self._zone.items():
                if slug in occupati or not z.riserva:
                    continue
                if punto_nel_poligono(centro, z.riserva):
                    risultato[i] = slug
                    break
        # un territorio "salvato" dalla riserva raccoglie tutti i suoi carri:
        # lo marchiamo occupato solo alla fine, cosi' piu' carri nella stessa
        # riserva finiscono nello stesso territorio.
        return risultato
