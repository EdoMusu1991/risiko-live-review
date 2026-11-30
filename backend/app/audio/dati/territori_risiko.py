"""
Lookup dei 42 territori del Risiko classico (edizione italiana, Editrice Giochi).

Per ogni territorio teniamo:
- `id`: snake_case stabile, usato come chiave nei manifest
- `nome_ufficiale`: come stampato sulla plancia
- `continente`: bonus armata fine turno
- `varianti`: forme alternative che Whisper potrebbe produrre, includendo
  errori di trascrizione comuni (es. "iacuzia" per "Jacuzia"), pronunce
  regionali, abbreviazioni gergali, traduzioni alternative.

Il matching avviene normalizzando (lowercase, rimozione accenti) sia il
testo di Whisper sia le varianti, poi lookup O(1) nel dizionario inverso
`NOMI_VERSO_ID`.

NOTA: i nomi con piu' parole (es. "stati uniti occidentali", "sud-est asiatico")
richiedono un matching multi-token. Il parser audio gestisce questa logica.
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import Final
import unicodedata


@dataclass(frozen=True)
class Territorio:
    id: str
    nome_ufficiale: str
    continente: str
    varianti: tuple[str, ...]


# ============================================================================
# Definizione dei 42 territori
# ============================================================================

TERRITORI: Final[tuple[Territorio, ...]] = (
    # --- Nord America (9) ---
    Territorio("alaska", "Alaska", "nord_america", ("alasca",)),
    Territorio(
        "territori_nord_ovest",
        "Territori del Nord-Ovest",
        "nord_america",
        (
            "territori nord ovest",
            "territori del nord ovest",
            "nord ovest",
            "nordovest",
        ),
    ),
    Territorio(
        "groenlandia",
        "Groenlandia",
        "nord_america",
        ("groelandia", "groenlanda"),
    ),
    Territorio("alberta", "Alberta", "nord_america", ("albert",)),
    Territorio("ontario", "Ontario", "nord_america", ()),
    Territorio("quebec", "Quebec", "nord_america", ("kebec", "quebek", "kuebec")),
    Territorio(
        "stati_uniti_occidentali",
        "Stati Uniti Occidentali",
        "nord_america",
        (
            "stati uniti occidentali",
            "stati uniti ovest",
            "usa ovest",
            "usa occidentali",
        ),
    ),
    Territorio(
        "stati_uniti_orientali",
        "Stati Uniti Orientali",
        "nord_america",
        (
            "stati uniti orientali",
            "stati uniti est",
            "usa est",
            "usa orientali",
        ),
    ),
    Territorio(
        "america_centrale",
        "America Centrale",
        "nord_america",
        ("america centro", "centro america", "centroamerica"),
    ),

    # --- Sud America (4) ---
    Territorio("venezuela", "Venezuela", "sud_america", ("venesuela",)),
    Territorio("brasile", "Brasile", "sud_america", ("brazile",)),
    Territorio("peru", "Perù", "sud_america", ("peru",)),
    Territorio("argentina", "Argentina", "sud_america", ()),

    # --- Europa (7) ---
    Territorio("islanda", "Islanda", "europa", ("islandia", "isla", "ilanda")),
    Territorio(
        "scandinavia",
        "Scandinavia",
        "europa",
        ("scandinava", "scandinavi"),
    ),
    Territorio(
        "gran_bretagna",
        "Gran Bretagna",
        "europa",
        (
            "gran bretagna",
            "granbretagna",
            "inghilterra",
            "regno unito",
            "uk",
        ),
    ),
    Territorio(
        "europa_settentrionale",
        "Europa Settentrionale",
        "europa",
        (
            "europa settentrionale",
            "europa nord",
            "nord europa",
            "europa del nord",
        ),
    ),
    Territorio(
        "europa_occidentale",
        "Europa Occidentale",
        "europa",
        (
            "europa occidentale",
            "europa ovest",
            "europa dell'ovest",
        ),
    ),
    Territorio(
        "europa_meridionale",
        "Europa Meridionale",
        "europa",
        (
            "europa meridionale",
            "europa sud",
            "sud europa",
            "europa del sud",
            "italia",
        ),
    ),
    Territorio(
        "ucraina",
        "Ucraina",
        "europa",
        ("ukraina", "russia europea", "ucrania"),
    ),

    # --- Africa (6) ---
    Territorio(
        "nord_africa",
        "Nord Africa",
        "africa",
        (
            "nord africa",
            "nordafrica",
            "africa del nord",
            "africa settentrionale",
        ),
    ),
    Territorio("egitto", "Egitto", "africa", ("egypt", "egipto")),
    Territorio(
        "africa_orientale",
        "Africa Orientale",
        "africa",
        (
            "africa orientale",
            "africa est",
            "est africa",
            "africa dell'est",
        ),
    ),
    Territorio("congo", "Congo", "africa", ()),
    Territorio(
        "sud_africa",
        "Sud Africa",
        "africa",
        (
            "sud africa",
            "sudafrica",
            "africa del sud",
            "africa meridionale",
        ),
    ),
    Territorio("madagascar", "Madagascar", "africa", ("madagaskar",)),

    # --- Asia (12) ---
    Territorio("urali", "Urali", "asia", ("ural", "monti urali")),
    Territorio("siberia", "Siberia", "asia", ("siberi",)),
    Territorio(
        "jacuzia",
        "Jacuzia",
        "asia",
        (
            "jacuzia",
            "iacuzia",
            "yakutia",
            "iakuzia",
            "yakuzia",
            "jakuzia",
            "iacuzzia",
        ),
    ),
    Territorio("cita", "Cita", "asia", ("chita", "cito", "cit a")),
    Territorio(
        "kamchatka",
        "Kamchatka",
        "asia",
        (
            "camciatca",
            "kamciatca",
            "kamchatca",
            "camchatka",
            "kamciatka",
        ),
    ),
    Territorio("mongolia", "Mongolia", "asia", ()),
    Territorio("giappone", "Giappone", "asia", ("japan", "japone")),
    Territorio("cina", "Cina", "asia", ("china",)),
    Territorio("india", "India", "asia", ()),
    Territorio(
        "medio_oriente",
        "Medio Oriente",
        "asia",
        ("medio oriente", "medioriente", "mediorente"),
    ),
    Territorio(
        "afghanistan",
        "Afghanistan",
        "asia",
        ("afganistan", "afghanstan"),
    ),
    Territorio(
        "sud_est_asiatico",
        "Sud-Est Asiatico",
        "asia",
        (
            "sud est asiatico",
            "sudest asiatico",
            "sud-est asiatico",
            "est asiatico",
            "asia sud est",
            "asia sudest",
        ),
    ),

    # --- Oceania (4) ---
    Territorio("indonesia", "Indonesia", "oceania", ("indonesia",)),
    Territorio(
        "nuova_guinea",
        "Nuova Guinea",
        "oceania",
        ("nuova guinea", "nuovaguinea", "papua"),
    ),
    Territorio(
        "australia_occidentale",
        "Australia Occidentale",
        "oceania",
        (
            "australia occidentale",
            "australia ovest",
            "ovest australia",
        ),
    ),
    Territorio(
        "australia_orientale",
        "Australia Orientale",
        "oceania",
        (
            "australia orientale",
            "australia est",
            "est australia",
        ),
    ),
)


def _normalizza(s: str) -> str:
    """
    Normalizza una stringa per il lookup case/accent-insensitive.

    Rimuove accenti, abbassa il case, rimuove punteggiatura, normalizza
    spazi multipli e tratta apostrofi/trattini come spazi
    (`sud-est` → `sud est`, `l'Alaska` → `l alaska`).
    """
    import re

    s = s.lower().strip()
    # rimuovi accenti (NFD decompone, poi filtra i combining marks)
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    # apostrofi e trattini diventano spazi
    s = s.replace("-", " ").replace("'", " ").replace("’", " ")
    # rimuovi punteggiatura residua (virgole, punti, ecc.)
    # NB: Whisper produce trascrizioni con punteggiatura, quindi serve qui.
    s = re.sub(r"[^\w\s]", " ", s)
    # spazi multipli → singoli
    s = " ".join(s.split())
    return s


# ============================================================================
# Indici precalcolati
# ============================================================================

# Mappa di nomi/varianti normalizzati → id territorio.
# Ogni territorio contribuisce il nome ufficiale + tutte le varianti.
NOMI_VERSO_ID: Final[dict[str, str]] = {}
for _t in TERRITORI:
    NOMI_VERSO_ID[_normalizza(_t.nome_ufficiale)] = _t.id
    NOMI_VERSO_ID[_normalizza(_t.id.replace("_", " "))] = _t.id
    for _v in _t.varianti:
        NOMI_VERSO_ID[_normalizza(_v)] = _t.id

ID_VERSO_TERRITORIO: Final[dict[str, Territorio]] = {t.id: t for t in TERRITORI}

# Lookup tutti i token che possono iniziare un nome multi-parola
# (es. "stati", "sud", "australia"). Serve al parser per evitare di
# scansionare tutto lo spazio dei nomi multi-parola.
TOKEN_INIZIALI: Final[frozenset[str]] = frozenset(
    nome.split()[0] for nome in NOMI_VERSO_ID.keys()
)


def cerca_territorio(testo: str) -> str | None:
    """
    Cerca un territorio in `testo` (puo' essere multi-parola).
    Ritorna l'id se trovato, altrimenti None.

    Esempi:
        cerca_territorio("Kamchatka") → "kamchatka"
        cerca_territorio("Sud-Est Asiatico") → "sud_est_asiatico"
        cerca_territorio("yakutia") → "jacuzia"
        cerca_territorio("Roma") → None
    """
    n = _normalizza(testo)
    return NOMI_VERSO_ID.get(n)


def estrai_territori_da_frase(frase: str) -> list[tuple[str, int, int]]:
    """
    Scansiona una frase e ritorna i territori trovati con la posizione
    (in token) di inizio e fine.

    Strategia: sliding window di 1, 2, 3 token (i nomi piu' lunghi sono
    "Territori del Nord-Ovest" = 4, ma la normalizzazione li compatta
    a "territori nord ovest" = 3 token; "stati uniti occidentali" = 3).

    Ritorna lista di tuple (id_territorio, indice_inizio, indice_fine_esclusivo).
    """
    tokens = _normalizza(frase).split()
    if not tokens:
        return []

    risultati: list[tuple[str, int, int]] = []
    i = 0
    while i < len(tokens):
        # Greedy: prova match piu' lunghi prima (window 4 → 3 → 2 → 1)
        matched = False
        for window in (4, 3, 2, 1):
            if i + window > len(tokens):
                continue
            candidato = " ".join(tokens[i : i + window])
            if candidato in NOMI_VERSO_ID:
                risultati.append((NOMI_VERSO_ID[candidato], i, i + window))
                i += window
                matched = True
                break
        if not matched:
            i += 1
    return risultati


__all__ = [
    "Territorio",
    "TERRITORI",
    "NOMI_VERSO_ID",
    "ID_VERSO_TERRITORIO",
    "cerca_territorio",
    "estrai_territori_da_frase",
]
