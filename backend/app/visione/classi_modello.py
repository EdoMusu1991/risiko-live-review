"""
Traduzione delle classi del modello di rilevamento in (tipo pedina, armate).

Schema del dataset Roboflow di Risiko Live Review: `tank`, `tank_big`, `flag`.
Il colore non e' nella classe: lo calcola dopo il classificatore K-means.

- `tank`     -> carro piccolo, 1 armata
- `tank_big` -> carro grande da 5 (`carro_medio` nello schema DB), 5 armate
- `flag`     -> bandierina da 10 (`carro_grande` nello schema DB), 10 armate

Qualsiasi altra classe (per esempio il modello a classe unica di
risiko_webapp) vale come carro piccolo da 1.
"""

from __future__ import annotations

from typing import Literal

TipoPedina = Literal["carro_piccolo", "carro_medio", "carro_grande"]

_CLASSI: dict[str, tuple[TipoPedina, int]] = {
    "tank": ("carro_piccolo", 1),
    "tank_big": ("carro_medio", 5),
    "flag": ("carro_grande", 10),
}


def classe_conosciuta(classe: str) -> bool:
    return classe.strip().lower() in _CLASSI


def tipo_e_armate(classe: str) -> tuple[TipoPedina, int]:
    """Tipo pedina e armate per una classe del modello (default: carro da 1)."""
    return _CLASSI.get(classe.strip().lower(), ("carro_piccolo", 1))
