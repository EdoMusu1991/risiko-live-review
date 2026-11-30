"""
Riconoscimento di numeri parlati in italiano per dichiarazioni di valori dei dadi.

Il giocatore puo' dichiarare verbalmente i valori dei dadi in vari modi:
- "tre" → [3]
- "tre e due" → [3, 2]
- "doppio sei" → [6, 6]
- "tris di sei" / "trippa di sei" → [6, 6, 6]
- "due assi" → [1, 1]
- "5" (cifra Whisper) → [5]

Le cifre arabe (1-6) sono accettate perche' Whisper in modalita' italiano
puo' produrre indifferentemente la parola o il numero.

NOTA: non gestiamo numeri >6 perche' siamo nel dominio dadi a 6 facce.
"""

from __future__ import annotations
import re
from typing import Final


# ============================================================================
# Lookup base: parola italiana → numero
# ============================================================================

PAROLA_VERSO_NUMERO: Final[dict[str, int]] = {
    # forme standard
    "uno": 1,
    "una": 1,
    "un": 1,
    "due": 2,
    "tre": 3,
    "quattro": 4,
    "cinque": 5,
    "sei": 6,
    # forme gergali / club Risiko italiano
    "asso": 1,
    "assi": 1,  # sara' moltiplicato dal context (es. "due assi" = [1,1])
    # cifre arabe (Whisper a volte le produce)
    "1": 1,
    "2": 2,
    "3": 3,
    "4": 4,
    "5": 5,
    "6": 6,
}


# Parole che indicano una ripetizione/moltiplicatore prima del numero.
# Es. "doppio sei" → [6, 6], "tris di sei" → [6, 6, 6]
MOLTIPLICATORI: Final[dict[str, int]] = {
    "doppio": 2,
    "doppia": 2,
    "tris": 3,
    "trippa": 3,
    "trio": 3,
    "tripla": 3,
    "triplo": 3,
    "tre": 3,  # ambiguo, gestito separatamente per evitare match falsi
    "due": 2,  # idem
}


# Connettivi che separano valori in dichiarazioni multiple.
# "tre e due" → [3, 2], "uno virgola due virgola tre" → [1, 2, 3]
CONNETTIVI: Final[frozenset[str]] = frozenset(
    {"e", ",", "virgola", "poi", "piu", "e poi"}
)


def _normalizza(s: str) -> str:
    """Lowercase + apostrofi normalizzati."""
    return s.lower().strip().replace("’", "'")


def parola_a_numero(parola: str) -> int | None:
    """
    Converte una singola parola/token in un valore 1-6.
    Ritorna None se non e' riconoscibile come numero dado.
    """
    return PAROLA_VERSO_NUMERO.get(_normalizza(parola))


def estrai_valori_dadi(frase: str) -> list[int]:
    """
    Estrae i valori dei dadi dichiarati in una frase parlata.

    Riconosce:
        "ho fatto tre"           → [3]
        "tre e due"              → [3, 2]
        "due assi"               → [1, 1]
        "doppio sei"             → [6, 6]
        "tris di sei"            → [6, 6, 6]
        "trippa di sei"          → [6, 6, 6]
        "ho fatto 4 3 e 2"       → [4, 3, 2]
        "due tre quattro"        → [2, 3, 4]   (sequenza)

    Strategia: tokenizza, poi processa con un piccolo automa che gestisce
    moltiplicatori e numeri sciolti.

    NB: la frase non viene segmentata in dichiarazioni separate; se nella
    stessa frase ci sono dichiarazioni di giocatori diversi ("tre", risposta
    "due"), questa funzione li accumula tutti. La separazione per giocatore
    avviene a livello superiore (parser_audio) basandosi sui timestamp.
    """
    testo = _normalizza(frase)
    # rimuovi punteggiatura tranne virgole (che useremo come connettivi)
    testo = re.sub(r"[.!?;:]", " ", testo)
    testo = testo.replace(",", " , ")
    # separa apostrofi (un'asso → un asso)
    testo = testo.replace("'", " ")
    tokens = testo.split()

    valori: list[int] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]

        # Pattern: <moltiplicatore> [di] <numero>
        # Es. "tris di sei", "doppio sei", "trippa di 4"
        if tok in {"tris", "trippa", "trio", "tripla", "triplo", "doppio", "doppia"}:
            molt = MOLTIPLICATORI[tok]
            # salta opzionale "di"
            j = i + 1
            if j < len(tokens) and tokens[j] == "di":
                j += 1
            if j < len(tokens):
                n = parola_a_numero(tokens[j])
                if n is not None:
                    valori.extend([n] * molt)
                    i = j + 1
                    continue
            i += 1
            continue

        # Pattern: <numero> assi/asso (es. "due assi" → [1, 1])
        # "asso/assi" e' speciale: vale 1 ma se preceduto da numero, ripete.
        if tok in {"assi", "asso"}:
            # guarda indietro: se l'ultimo valore inserito era un "numero"
            # appena messo per intenderlo come moltiplicatore, sostituisci.
            # Logica: se l'ultimo token NUMERICO 2-6 era proprio prima,
            # tratta come moltiplicatore.
            if i > 0:
                prec = parola_a_numero(tokens[i - 1])
                if prec is not None and prec in {2, 3, 4, 5, 6}:
                    # rimuovi il valore precedente (era moltiplicatore, non lancio)
                    if valori and valori[-1] == prec:
                        valori.pop()
                    valori.extend([1] * prec)
                    i += 1
                    continue
            # "asso" standalone = 1
            valori.append(1)
            i += 1
            continue

        # Numero semplice
        n = parola_a_numero(tok)
        if n is not None:
            valori.append(n)
            i += 1
            continue

        # Connettivo o parola sconosciuta: skip
        i += 1

    return valori


__all__ = [
    "PAROLA_VERSO_NUMERO",
    "MOLTIPLICATORI",
    "parola_a_numero",
    "estrai_valori_dadi",
]
