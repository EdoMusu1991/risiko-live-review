"""
Fortuna ai dadi: quanto ogni giocatore ha ottenuto in piu' o in meno
rispetto a quello che i dadi lanciati davano in media.

Per ogni scontro (un ATTACCO_RISOLTO) si conosce quanti dadi ha tirato
ciascuno. Con le regole del Gufo (attacco e difesa sempre con il massimo
dei dadi) quel numero non e' una scelta, quindi l'atteso dipende solo da
quanti dadi sono stati tirati, non da chi gioca bene.

Per ogni combinazione (dadi attaccante, dadi difensore) la distribuzione
delle armate perse si calcola esattamente, enumerando tutti i lanci
possibili (al massimo 6^6 = 46.656). Da li':
- scarto = armate tolte all'avversario - armate attese;
- z = somma degli scarti / radice della somma delle varianze.

Giudizio: |z| < 1 nella media, 1-2 (s)fortunato, oltre 2 molto (s)fortunato.

Modulo puro: nessun DB.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from typing import Any

from app.modelli import EventoGrezzo, EventoValidato, GiocatorePartita, TipoEvento
from app.schemi.fortuna_dadi import (
    BilancioRuolo,
    DadiGiocatore,
    FortunaGiocatore,
    FortunaPartita,
    Giudizio,
    Sdadata,
)
from app.servizi.statistiche_partita_servizio import _confronta_dadi, _list_int, _str_o_none

#: Chi quadro con 5 gradi di liberta' al 5%.
SOGLIA_CHI_QUADRO = 11.07

#: Due lanci a meno di cosi' fanno parte dello stesso tiro.
FINESTRA_TIRO_SEC = 3.0


@cache
def distribuzione_scontro(n_att: int, n_dif: int) -> tuple[float, float]:
    """(media, varianza) delle armate perse dal DIFENSORE in uno scontro."""
    if not (1 <= n_att <= 3 and 1 <= n_dif <= 3):
        raise ValueError(f"Dadi fuori regola: {n_att} contro {n_dif}")
    conteggi: dict[int, int] = {}
    for lancio in itertools.product(range(1, 7), repeat=n_att + n_dif):
        _, perse_dif = _confronta_dadi(list(lancio[:n_att]), list(lancio[n_att:]))
        conteggi[perse_dif] = conteggi.get(perse_dif, 0) + 1
    totale = 6 ** (n_att + n_dif)
    media = sum(k * c for k, c in conteggi.items()) / totale
    varianza = sum((k - media) ** 2 * c for k, c in conteggi.items()) / totale
    return media, varianza


@dataclass
class _Bilancio:
    n: int = 0
    inflitte: int = 0
    perse: int = 0
    inflitte_attese: float = 0.0
    perse_attese: float = 0.0
    varianza: float = 0.0

    def aggiungi(
        self, inflitte: int, perse: int, attese_inflitte: float, m: int, var: float
    ) -> None:
        self.n += 1
        self.inflitte += inflitte
        self.perse += perse
        self.inflitte_attese += attese_inflitte
        self.perse_attese += m - attese_inflitte
        self.varianza += var

    @property
    def scarto(self) -> float:
        return self.inflitte - self.inflitte_attese

    def schema(self) -> BilancioRuolo:
        return BilancioRuolo(
            n_scontri=self.n,
            inflitte=self.inflitte,
            inflitte_attese=round(self.inflitte_attese, 2),
            perse=self.perse,
            perse_attese=round(self.perse_attese, 2),
            scarto=round(self.scarto, 2),
            z=round(self.scarto / math.sqrt(self.varianza), 2) if self.varianza > 0 else None,
        )


@dataclass
class _Giocatore:
    attacco: _Bilancio = field(default_factory=_Bilancio)
    difesa: _Bilancio = field(default_factory=_Bilancio)
    facce: list[int] = field(default_factory=lambda: [0] * 6)

    def dadi(self, valori: Iterable[int]) -> None:
        for v in valori:
            self.facce[v - 1] += 1


def giudizio(z: float | None) -> Giudizio:
    if z is None or abs(z) < 1:
        return "nella media"
    if z <= -2:
        return "molto sfortunato"
    if z < 0:
        return "sfortunato"
    if z >= 2:
        return "molto fortunato"
    return "fortunato"


def _dadi_schema(facce: list[int]) -> DadiGiocatore:
    n = sum(facce)
    if n == 0:
        return DadiGiocatore(
            n_dadi=0, media=None, facce=facce, chi_quadro=None, distribuzione_anomala=False
        )
    atteso = n / 6
    chi2 = sum((f - atteso) ** 2 / atteso for f in facce)
    return DadiGiocatore(
        n_dadi=n,
        media=round(sum((i + 1) * f for i, f in enumerate(facce)) / n, 2),
        facce=facce,
        chi_quadro=round(chi2, 2),
        distribuzione_anomala=n >= 30 and chi2 > SOGLIA_CHI_QUADRO,
    )


def trova_sdadate(eventi_grezzi: Iterable[EventoGrezzo]) -> list[Sdadata]:
    """
    Tiri di esattamente 2 dadi attaccante senza dadi difensore vicini:
    non possono essere un attacco (che ha sempre dadi in difesa).
    """
    lanci = sorted(
        (
            e
            for e in eventi_grezzi
            if e.tipo == TipoEvento.DADI_LANCIATI and isinstance(e.dati, dict)
        ),
        key=lambda e: e.ts_evento,
    )
    gruppi: list[list[EventoGrezzo]] = []
    for ev in lanci:
        stacco = (ev.ts_evento - gruppi[-1][-1].ts_evento).total_seconds() if gruppi else None
        if stacco is not None and stacco <= FINESTRA_TIRO_SEC:
            gruppi[-1].append(ev)
        else:
            gruppi.append([ev])

    sdadate: list[Sdadata] = []
    for gruppo in gruppi:
        ruoli = {g.dati.get("ruolo") for g in gruppo}
        valori = [v for g in gruppo if isinstance(v := g.dati.get("valore"), int) and 1 <= v <= 6]
        if len(gruppo) == 2 and ruoli == {"attaccante"} and len(valori) == 2:
            ts: datetime = gruppo[0].ts_evento
            sdadate.append(Sdadata(ts=ts, dadi=valori, somma=sum(valori)))
    return sdadate


def calcola_fortuna(
    partita_id: str,
    giocatori: list[GiocatorePartita],
    eventi_validati: list[EventoValidato],
    difensori_per_evento: dict[str, str],
    eventi_grezzi: list[EventoGrezzo] | None = None,
) -> FortunaPartita:
    accumuli = {g.id: _Giocatore() for g in giocatori}
    n_scontri = 0
    senza_difensore = 0
    dadi_fuori_regola = 0

    for ev in eventi_validati:
        if ev.tipo != TipoEvento.ATTACCO_RISOLTO or not isinstance(ev.dati, dict):
            continue
        dati: dict[str, Any] = ev.dati
        attaccante = _str_o_none(dati.get("giocatore_id"))
        att = _list_int(dati.get("dadi_attaccante"))
        dif = _list_int(dati.get("dadi_difensore"))
        if not (1 <= len(att) <= 3 and 1 <= len(dif) <= 3):
            dadi_fuori_regola += 1
            continue
        n_scontri += 1
        perse_att, perse_dif = _confronta_dadi(att, dif)
        media, varianza = distribuzione_scontro(len(att), len(dif))
        m = min(len(att), len(dif))

        if attaccante in accumuli:
            accumuli[attaccante].attacco.aggiungi(perse_dif, perse_att, media, m, varianza)
            accumuli[attaccante].dadi(att)

        difensore = difensori_per_evento.get(ev.id)
        if difensore in accumuli:
            # dal lato del difensore: "inflitte" sono le armate perse dall'attaccante
            accumuli[difensore].difesa.aggiungi(perse_att, perse_dif, m - media, m, varianza)
            accumuli[difensore].dadi(dif)
        else:
            senza_difensore += 1

    risultato: list[FortunaGiocatore] = []
    for g in sorted(giocatori, key=lambda g: g.ordine_seduta):
        acc = accumuli[g.id]
        scarto = acc.attacco.scarto + acc.difesa.scarto
        varianza = acc.attacco.varianza + acc.difesa.varianza
        z = round(scarto / math.sqrt(varianza), 2) if varianza > 0 else None
        risultato.append(
            FortunaGiocatore(
                giocatore_id=g.id,
                nome=g.nome,
                colore=g.colore,
                attacco=acc.attacco.schema(),
                difesa=acc.difesa.schema(),
                scarto_totale=round(scarto, 2),
                z_totale=z,
                giudizio=giudizio(z),
                dadi=_dadi_schema(acc.facce),
            )
        )

    avvisi: list[str] = []
    if senza_difensore:
        avvisi.append(
            f"{senza_difensore} scontri senza difensore noto: contano solo per l'attaccante"
        )
    if dadi_fuori_regola:
        avvisi.append(f"{dadi_fuori_regola} attacchi ignorati: numero di dadi non valido")

    return FortunaPartita(
        partita_id=partita_id,
        n_scontri=n_scontri,
        giocatori=risultato,
        sdadate=trova_sdadate(eventi_grezzi or []),
        avvisi=avvisi,
    )
