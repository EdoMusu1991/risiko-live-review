"""
Correlatore: incrocia eventi audio con eventi dadi BLE per produrre
giudizi di confidenza ("verde/giallo/rosso").

INPUT:
- `eventi_audio`: lista di `EventoAudio` (dal parser audio)
- `eventi_dadi`: lista di eventi `dadi_lanciati` dal manifest mobile
  (formato dict come scritto in eventi.jsonl)
- `ts_inizio_registrazione`: timestamp ISO da cui calcolare gli offset
  in secondi (i timestamp audio sono relativi all'inizio del video,
  i timestamp dadi sono ISO assoluti)

OUTPUT: lista di `Correlazione`, una per ogni lancio dei dadi (o per
ogni dichiarazione audio non accoppiata).

CONFIDENZA:
- "verde": audio + dadi concordano sui valori (entro la finestra temporale)
- "giallo": parzialmente concordi (es. 2 su 3 valori uguali, o solo 1
  dado matchato)
- "rosso": discordi
- "solo_audio": dichiarazione audio senza corrispondente lancio BLE
  (forse il dado non era connesso, o il giocatore ha dichiarato senza tirare)
- "solo_dadi": lancio BLE senza commento audio (normale e frequente)
"""

from __future__ import annotations
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Literal, Any
from app.audio.tipi import EventoAudio


TipoCorrelazione = Literal[
    "verde",
    "giallo",
    "rosso",
    "solo_audio",
    "solo_dadi",
]


@dataclass(frozen=True)
class Correlazione:
    """Risultato del cross-check per un singolo gruppo audio-dadi."""
    tipo: TipoCorrelazione
    ts_inizio_sec: float          # offset dall'inizio del video
    ts_fine_sec: float
    valori_dadi_ble: list[int]    # da eventi BLE
    valori_audio: list[int]       # da dichiarazione audio (vuoto se assente)
    territori_menzionati: list[str]  # da menzioni audio nel range
    azione_audio: str | None      # tipo azione se rilevata
    confidenza: float             # 0..1 aggregata
    nota: str                     # breve spiegazione human-readable

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Finestra temporale: un giocatore di solito dichiara i dadi entro
# qualche secondo dal lancio (prima o dopo). Usiamo +/- 5s come default.
FINESTRA_CORRELAZIONE_SEC = 5.0


def correla(
    eventi_audio: list[EventoAudio],
    eventi_dadi: list[dict[str, Any]],
    ts_inizio_registrazione: str,
    finestra_sec: float = FINESTRA_CORRELAZIONE_SEC,
) -> list[Correlazione]:
    """
    Correla eventi audio con eventi dadi del manifest.

    Algoritmo:
    1. Converte timestamp dei dadi in offset secondi (rispetto a
       ts_inizio_registrazione).
    2. Raggruppa lanci dadi BLE per "salva": lanci entro 2s sono lo stesso
       lancio multi-dado (es. attacco a 3 dadi).
    3. Per ogni gruppo dadi, cerca dichiarazioni audio nella finestra +/-
       finestra_sec.
    4. Confronta valori dichiarati vs valori reali.
    5. Emette anche dichiarazioni audio senza dadi corrispondenti
       ("solo_audio").

    Errori di formato negli eventi vengono ignorati silenziosamente
    (l'audio analysis non deve crashare se un evento e' malformato).
    """
    ts0 = _parse_iso(ts_inizio_registrazione)

    # 1. Converti eventi dadi in tuple (offset_sec, valore, giocatore, evento_raw)
    dadi_norm: list[tuple[float, int, str | None, dict[str, Any]]] = []
    for e in eventi_dadi:
        if e.get("tipo") != "dadi_lanciati":
            continue
        try:
            ts = _parse_iso(e["ts_evento"])
            offset = (ts - ts0).total_seconds()
            valore = int(e["dati"]["valore"])
            giocatore = e["dati"].get("giocatore")
            dadi_norm.append((offset, valore, giocatore, e))
        except (KeyError, ValueError, TypeError):
            continue

    dadi_norm.sort(key=lambda x: x[0])

    # 2. Raggruppa per "salva" (lanci entro 2s)
    gruppi_dadi: list[list[tuple[float, int, str | None, dict[str, Any]]]] = []
    for record in dadi_norm:
        if not gruppi_dadi:
            gruppi_dadi.append([record])
            continue
        ultimo_offset = gruppi_dadi[-1][-1][0]
        if record[0] - ultimo_offset <= 2.0:
            gruppi_dadi[-1].append(record)
        else:
            gruppi_dadi.append([record])

    # Eventi audio indicizzati per accesso veloce
    dichiar_audio = [e for e in eventi_audio if e.tipo == "dichiarazione_valore"]
    menzioni_audio = [e for e in eventi_audio if e.tipo == "menzione_territorio"]
    azioni_audio = [e for e in eventi_audio if e.tipo == "azione"]

    correlazioni: list[Correlazione] = []
    audio_usati: set[int] = set()

    # 3. Per ogni gruppo dadi, cerca audio compatibile
    for gruppo in gruppi_dadi:
        ts_inizio_g = gruppo[0][0]
        ts_fine_g = gruppo[-1][0]
        valori_ble = [r[1] for r in gruppo]

        # Dichiarazione audio nella finestra
        match_dichiar = _trova_audio_in_finestra(
            dichiar_audio, ts_inizio_g, ts_fine_g, finestra_sec, audio_usati,
        )
        valori_audio: list[int] = []
        if match_dichiar is not None:
            audio_usati.add(id(match_dichiar))
            valori_audio = list(match_dichiar.dati.get("valori", []))

        # Menzioni territori e azioni nella stessa finestra (info extra)
        territori_in_range = [
            m.dati["territorio_id"]
            for m in menzioni_audio
            if _overlap(m, ts_inizio_g, ts_fine_g, finestra_sec)
        ]
        azione_match = next(
            (
                a for a in azioni_audio
                if _overlap(a, ts_inizio_g, ts_fine_g, finestra_sec)
            ),
            None,
        )

        # 4. Classifica
        tipo, conf, nota = _classifica(valori_ble, valori_audio)

        correlazioni.append(
            Correlazione(
                tipo=tipo,
                ts_inizio_sec=ts_inizio_g,
                ts_fine_sec=ts_fine_g,
                valori_dadi_ble=valori_ble,
                valori_audio=valori_audio,
                territori_menzionati=territori_in_range,
                azione_audio=azione_match.dati["azione"] if azione_match else None,
                confidenza=conf,
                nota=nota,
            )
        )

    # 5. Dichiarazioni audio non accoppiate → "solo_audio"
    for d in dichiar_audio:
        if id(d) in audio_usati:
            continue
        valori = list(d.dati.get("valori", []))
        if not valori:
            continue
        correlazioni.append(
            Correlazione(
                tipo="solo_audio",
                ts_inizio_sec=d.ts_inizio,
                ts_fine_sec=d.ts_fine,
                valori_dadi_ble=[],
                valori_audio=valori,
                territori_menzionati=[],
                azione_audio=None,
                confidenza=d.confidenza * 0.5,  # niente cross-check, dimezzata
                nota="Dichiarazione audio senza lancio BLE corrispondente.",
            )
        )

    # Ordina per timestamp
    correlazioni.sort(key=lambda c: c.ts_inizio_sec)
    return correlazioni


# ============================================================================
# Helpers
# ============================================================================

def _parse_iso(ts: str) -> datetime:
    """
    Parse robusto di un timestamp ISO. Accetta sia il formato dei
    manifest mobile (`tsLocaleIso`: con offset esplicito tipo
    `+02:00`) sia il formato UTC con suffisso Z.
    """
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


def _trova_audio_in_finestra(
    eventi: list[EventoAudio],
    ts_inizio: float,
    ts_fine: float,
    finestra: float,
    usati: set[int],
) -> EventoAudio | None:
    """
    Tra gli eventi audio, ritorna il PRIMO non gia' usato che si sovrappone
    alla finestra [ts_inizio - finestra, ts_fine + finestra].

    Preferenza: confidenza piu' alta. A parita', il piu' vicino in tempo.
    """
    candidati = [
        e for e in eventi
        if id(e) not in usati
        and _overlap(e, ts_inizio, ts_fine, finestra)
    ]
    if not candidati:
        return None
    centro = (ts_inizio + ts_fine) / 2
    candidati.sort(
        key=lambda e: (-e.confidenza, abs((e.ts_inizio + e.ts_fine) / 2 - centro))
    )
    return candidati[0]


def _overlap(
    evento: EventoAudio,
    ts_inizio: float,
    ts_fine: float,
    finestra: float,
) -> bool:
    """Vero se l'evento e' nella finestra estesa."""
    return (
        evento.ts_fine >= ts_inizio - finestra
        and evento.ts_inizio <= ts_fine + finestra
    )


def _classifica(
    valori_ble: list[int],
    valori_audio: list[int],
) -> tuple[TipoCorrelazione, float, str]:
    """
    Classifica la corrispondenza tra valori BLE e dichiarati a voce.

    Regole:
    - audio vuoto: "solo_dadi", conf 1.0 (i dadi sono sempre affidabili)
    - sorted(audio) == sorted(ble): "verde", conf 0.95
    - intersezione >= 50%: "giallo", conf 0.6
    - resto: "rosso", conf 0.3
    """
    if not valori_audio:
        return "solo_dadi", 1.0, "Lancio BLE senza commento audio."

    if sorted(valori_audio) == sorted(valori_ble):
        return "verde", 0.95, "Audio e dadi concordano."

    # intersezione multiset
    from collections import Counter
    c_ble = Counter(valori_ble)
    c_audio = Counter(valori_audio)
    intersezione = sum((c_ble & c_audio).values())
    unione = max(len(valori_ble), len(valori_audio))
    if unione == 0:
        return "rosso", 0.0, "Entrambe le liste vuote."
    overlap = intersezione / unione

    if overlap >= 0.5:
        return (
            "giallo",
            0.6,
            f"Concordanza parziale: {intersezione}/{unione} valori coincidono.",
        )
    return (
        "rosso",
        0.3,
        f"Audio dichiara {valori_audio} ma dadi BLE {valori_ble}.",
    )


__all__ = [
    "Correlazione",
    "TipoCorrelazione",
    "correla",
    "FINESTRA_CORRELAZIONE_SEC",
]
