"""
Riconoscimento carri sulla plancia raddrizzata.

Riusa il riconoscimento di risiko_webapp ("risiko-scores", lo stesso usato
da risiko_dashboard): plancia di riferimento, poligoni dei territori e
classificatore colori K-means LAB. Vedi `dati/` e `classificatore_colori.py`.
"""

from pathlib import Path

from app.visione.mappa_territori import PERCORSO_PLANCIA_DEFAULT


def percorso_img_riferimento(cartella_frame: Path) -> Path:
    """
    Immagine di riferimento per il raddrizzamento.

    Se in `cartella_frame` c'e' un `img_riferimento.jpg` (scattato al club)
    si usa quello; altrimenti la plancia di risiko_webapp, che e' anche
    quella su cui sono disegnati i poligoni dei territori.
    """
    propria = cartella_frame / "img_riferimento.jpg"
    if propria.exists() and propria.stat().st_size > 0:
        return propria
    return PERCORSO_PLANCIA_DEFAULT
