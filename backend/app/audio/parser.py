"""
Parser di eventi audio strutturati dalla trascrizione Whisper.

Input: oggetto `Trascrizione` (con segmenti + parole + timestamp).
Output: lista di `EventoAudio` con timestamp video.

Estrae 3 tipi di eventi:

1. **dichiarazione_valore**: il giocatore dice ad alta voce i valori dei dadi
   (es. "ho fatto tre", "doppio sei").

2. **menzione_territorio**: viene nominato uno dei 42 territori (utile per
   capire dove sta avvenendo l'azione anche senza una frase strutturata).

3. **azione**: verbo di azione di gioco (attacco/difesa/rinforzo/spostamento/
   passa_turno/rinuncia/conquista). Quando trovata, cerchiamo opportunisticamente
   territori vicini per arricchire l'evento (es. "Kamchatka attacca Alaska" →
   azione attacco con `da: kamchatka`, `a: alaska`).

Il design e' difensivo: l'audio e' un segnale di SUPPORTO, mai assoluto.
Quando ambiguita', preferiamo non emettere l'evento o lo emettiamo con
confidenza bassa. Il correlatore decidera' se promuoverlo a evento
confermato accoppiandolo con dadi BLE / CV plancia.
"""

from __future__ import annotations
import re
from app.audio.dati.territori_risiko import (
    NOMI_VERSO_ID,
    estrai_territori_da_frase,
    ID_VERSO_TERRITORIO,
)
from app.audio.dati.numeri_italiano import estrai_valori_dadi
from app.audio.tipi import (
    Trascrizione,
    SegmentoTrascritto,
    EventoAudio,
    TipoAzione,
)


# ============================================================================
# Vocabolario verbi azione
# ============================================================================

# Mappa lemma/forma flessa → tipo azione canonico.
# Le forme piu' comuni; non e' esaustivo ma copre l'italiano parlato in partita.
VERBI_AZIONE: dict[str, TipoAzione] = {
    # attacco
    "attacco": "attacco",
    "attacca": "attacco",
    "attacchi": "attacco",
    "attaccano": "attacco",
    "attaccare": "attacco",
    "attaccato": "attacco",
    "attacchero": "attacco",
    # difesa
    "difesa": "difesa",
    "difendo": "difesa",
    "difendi": "difesa",
    "difende": "difesa",
    "difendere": "difesa",
    "difeso": "difesa",
    # rinforzo
    "rinforzo": "rinforzo",
    "rinforzi": "rinforzo",
    "rinforza": "rinforzo",
    "rinforzano": "rinforzo",
    "rinforzare": "rinforzo",
    "rinforzato": "rinforzo",
    # spostamento
    "spostamento": "spostamento",
    "sposto": "spostamento",
    "sposti": "spostamento",
    "sposta": "spostamento",
    "spostare": "spostamento",
    "spostato": "spostamento",
    "muovere": "spostamento",
    "muovo": "spostamento",
    "muovi": "spostamento",
    # passa turno
    "passo": "passa_turno",
    "passa": "passa_turno",
    "passare": "passa_turno",
    # rinuncia
    "rinuncia": "rinuncia",
    "rinuncio": "rinuncia",
    "rinunci": "rinuncia",
    "rinunciare": "rinuncia",
    # conquista
    "conquista": "conquista",
    "conquisto": "conquista",
    "conquistare": "conquista",
    "conquistato": "conquista",
    "conquistata": "conquista",
    "preso": "conquista",
    "presa": "conquista",
}


# Parole "trigger" per dichiarazione_valore: presenza di una di queste vicino
# a uno o piu' numeri aumenta la confidenza che si stia dichiarando un risultato
# dei dadi (vs. parlare di anni o numeri generici).
PAROLE_TRIGGER_VALORE: frozenset[str] = frozenset(
    {
        "ho",        # "ho fatto", "ho tirato"
        "fatto",
        "tirato",
        "uscito",
        "esce",
        "lancio",
        "lanci",
        "tiro",
        "tira",
        "dadi",
        "dado",
        "attacco",
        "difesa",
        "doppio",
        "tris",
        "trippa",
        "asso",
        "assi",
    }
)


# ============================================================================
# Parser principale
# ============================================================================

def estrai_eventi(trascrizione: Trascrizione) -> list[EventoAudio]:
    """
    Estrae eventi audio strutturati da una trascrizione Whisper.

    Strategia: processa segmento per segmento. Ogni segmento puo' produrre
    0..N eventi.
    """
    eventi: list[EventoAudio] = []
    for seg in trascrizione.segmenti:
        eventi.extend(_estrai_da_segmento(seg))
    return eventi


def _estrai_da_segmento(seg: SegmentoTrascritto) -> list[EventoAudio]:
    """Pipeline su un singolo segmento."""
    eventi: list[EventoAudio] = []

    # 1. dichiarazione_valore
    eventi.extend(_cerca_dichiarazioni_valore(seg))

    # 2. menzione_territorio (anche standalone, senza azione)
    territori = estrai_territori_da_frase(seg.testo)
    for id_terr, _, _ in territori:
        eventi.append(
            EventoAudio(
                tipo="menzione_territorio",
                ts_inizio=seg.ts_inizio,
                ts_fine=seg.ts_fine,
                testo=seg.testo,
                confidenza=0.7,
                dati={
                    "territorio_id": id_terr,
                    "territorio_nome": ID_VERSO_TERRITORIO[id_terr].nome_ufficiale,
                },
            )
        )

    # 3. azione (con eventuali territori associati)
    eventi.extend(_cerca_azioni(seg, territori))

    return eventi


def _cerca_dichiarazioni_valore(
    seg: SegmentoTrascritto,
) -> list[EventoAudio]:
    """
    Cerca dichiarazioni di valori di dadi.

    Strategia in 2 fasi:
    - Estrai TUTTI i valori 1-6 dalla frase.
    - Se la frase contiene anche parole-trigger (vedi PAROLE_TRIGGER_VALORE),
      confidenza ~0.75. Senza trigger ma con piu' numeri vicini, confidenza
      ~0.45 (un numero isolato puo' essere un anno, un'eta', altro).
    """
    valori = estrai_valori_dadi(seg.testo)
    if not valori:
        return []

    # Cap a 6: nella pratica un giocatore dichiara max 3 dadi (attacco) +
    # 3 (difesa) = 6 dadi per scambio.
    if len(valori) > 6:
        valori = valori[:6]

    testo_lower = _normalizza_per_match(seg.testo)
    parole_seg = set(testo_lower.split())
    ha_trigger = bool(parole_seg & PAROLE_TRIGGER_VALORE)

    if ha_trigger:
        conf = 0.75
    elif len(valori) >= 2:
        # piu' numeri vicini senza trigger: comunque sospetto
        conf = 0.45
    else:
        # singolo numero senza contesto: troppo ambiguo
        return []

    return [
        EventoAudio(
            tipo="dichiarazione_valore",
            ts_inizio=seg.ts_inizio,
            ts_fine=seg.ts_fine,
            testo=seg.testo,
            confidenza=conf,
            dati={"valori": valori},
        )
    ]


# Verbi che concettualmente NON hanno un territorio di origine: l'unico
# territorio menzionato e' sempre il bersaglio/destinazione.
# - rinforzo: "rinforzo Mongolia" = piazzo carri SU Mongolia
# - difesa: "difendo Alaska" = e' l'oggetto attaccato
# - conquista: "ho conquistato Ucraina" = oggetto della conquista
# - passa_turno / rinuncia: di solito senza territorio
VERBI_SENZA_ORIGINE: frozenset[TipoAzione] = frozenset({
    "rinforzo",
    "difesa",
    "conquista",
    "passa_turno",
    "rinuncia",
})


def _cerca_azioni(
    seg: SegmentoTrascritto,
    territori_nel_segmento: list[tuple[str, int, int]],
) -> list[EventoAudio]:
    """
    Cerca verbi di azione e li arricchisce con eventuali territori
    presenti nello stesso segmento.

    Euristica per `da`/`a`:
    - In italiano "attacco X da Y" significa: bersaglio=X, origine=Y.
    - Cerchiamo la preposizione "da" nel testo. Se "da" precede un
      territorio, quel territorio e' l'origine (`da`).
    - Tutti gli altri territori non-"da" sono candidati bersaglio (`a`).
    - Senza preposizione "da" e con un solo territorio, l'unico territorio
      e' il bersaglio (`a`). Default sensato per "attacco X", "rinforzo X",
      "difendo X", "passo".

    Il correlatore puo' raffinare con info da dadi/CV/turno corrente.
    """
    eventi: list[EventoAudio] = []
    testo_norm = _normalizza_per_match(seg.testo)
    tokens_norm = testo_norm.split()

    for tok in tokens_norm:
        if tok not in VERBI_AZIONE:
            continue
        tipo_azione = VERBI_AZIONE[tok]
        dati: dict[str, object] = {"azione": tipo_azione}

        if territori_nel_segmento:
            id_da, id_a = _classifica_da_a(testo_norm, territori_nel_segmento)
            # Per verbi senza origine concettuale (rinforzo/difesa/conquista/
            # passa/rinuncia), il territorio "da" e' fuorviante: l'unico
            # territorio menzionato e' SEMPRE il bersaglio.
            if tipo_azione in VERBI_SENZA_ORIGINE:
                if id_a is None and id_da is not None:
                    id_a = id_da
                id_da = None
            if id_da is not None:
                dati["da"] = id_da
            if id_a is not None:
                dati["a"] = id_a
            conf = 0.7
        else:
            conf = 0.5  # azione senza territori = molto incerto

        eventi.append(
            EventoAudio(
                tipo="azione",
                ts_inizio=seg.ts_inizio,
                ts_fine=seg.ts_fine,
                testo=seg.testo,
                confidenza=conf,
                dati=dati,
            )
        )
        # un verbo per segmento e' sufficiente; evita doppioni
        # (es. "attacco" detto due volte nello stesso periodo)
        break

    return eventi


def _classifica_da_a(
    testo_norm: str,
    territori: list[tuple[str, int, int]],
) -> tuple[str | None, str | None]:
    """
    Assegna ogni territorio a `da` (origine) o `a` (bersaglio).

    NOTA importante sui tipi: `territori` contiene tuple
    `(id, indice_token_inizio, indice_token_fine)` — sono indici di
    TOKEN nella stringa normalizzata, non offset di caratteri.

    Strategia:
    1. Cerco preposizioni di origine come token isolati nei 3 token
       precedenti il territorio: "da", "dal", "dalla", "dallo", "dai",
       "dagli", "dalle", "dall".
    2. Territori preceduti da uno di questi marker → origine (`da`).
    3. Territori senza marker → candidati bersaglio (`a`).
    4. Fallback per "X attacca Y" (terza persona senza preposizione):
       se NON ho trovato origine esplicita ma ho 2+ territori senza
       marker, prendo il primo come `da` e il secondo come `a`.
       Questo gestisce "La Kamchatka attacca l'Alaska".

    Verbi "senza origine concettuale" (rinforzo, difesa, conquista,
    passa_turno, rinuncia) sono gestiti dal chiamante che decide se
    valorizzare `da` o no.
    """
    MARKER_ORIGINE = {
        "da", "dal", "dalla", "dallo",
        "dai", "dagli", "dalle", "dall",
    }

    tokens = testo_norm.split()

    id_da: str | None = None
    territori_senza_marker: list[str] = []

    for tid, tok_start, _tok_end in territori:
        # Guardiamo i 2 token immediatamente precedenti il territorio.
        # Finestra di 2 perche': "dal brasile" (1 token prima) o
        # "alla l alaska dalla kamchatka" → per kamchatka i 2 token prima
        # sono ["alaska", "dalla"]. Una finestra piu' larga rischia di
        # catturare un "dal" che appartiene a un altro territorio.
        inizio_finestra = max(0, tok_start - 2)
        precedenti = tokens[inizio_finestra:tok_start]
        if any(t in MARKER_ORIGINE for t in precedenti):
            if id_da is None:
                id_da = tid
            # Multipli "da X" sono ignorati (caso raro).
        else:
            territori_senza_marker.append(tid)

    if id_da is not None:
        id_a = territori_senza_marker[0] if territori_senza_marker else None
    elif len(territori_senza_marker) >= 2:
        # Nessun marker, ma 2+ territori: fallback "soggetto verbo oggetto"
        # tipico della terza persona ("X attacca Y").
        id_da = territori_senza_marker[0]
        id_a = territori_senza_marker[1]
    else:
        id_a = territori_senza_marker[0] if territori_senza_marker else None

    return id_da, id_a


def _normalizza_per_match(s: str) -> str:
    """
    Normalizza testo per matching lessicale (lowercase, no punteggiatura,
    no accenti). Identica logica a `territori_risiko._normalizza` ma
    duplicata qui per evitare import circolari e perche' i requisiti
    potrebbero divergere.
    """
    import unicodedata

    s = s.lower().strip()
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^\w\s]", " ", s)
    s = " ".join(s.split())
    return s


__all__ = [
    "VERBI_AZIONE",
    "PAROLE_TRIGGER_VALORE",
    "estrai_eventi",
]
