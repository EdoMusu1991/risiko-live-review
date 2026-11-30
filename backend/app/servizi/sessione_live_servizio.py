"""
Sessione live: la partita arriva al server un pezzo alla volta.

Pensata per il club, dove la rete dati e' scarsa: l'app salva tutto sul
telefono e invia quando puo', anche fuori ordine e anche il giorno dopo.

Regole:
- tutti gli id li genera l'app (UUID); reinviare lo stesso lancio o la
  stessa foto non crea doppioni (risposta "gia_presente");
- un id gia' usato con un contenuto diverso e' un conflitto, non si
  sovrascrive niente;
- i lanci diventano `EventoGrezzo` identici a quelli importati dal bundle,
  quindi aggregazione, revisione e ricostruzione funzionano uguali;
- le foto sostituiscono il video: il frame di un evento e' la foto piu'
  vicina nel tempo (vedi `foto_piu_vicina`).
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modelli import (
    EventoGrezzo,
    FotoPartita,
    GiocatorePartita,
    Partita,
    StatoReview,
    TipoEvento,
)
from app.schemi.sessione_live import (
    AperturaSessione,
    EsitoFoto,
    EsitoInvioEventi,
    EsitoVerifica,
    EventoLive,
    StatoSessione,
    TipoFoto,
)
from app.servizi.promozione_bundle_servizio import MAPPA_FONTE
from app.storage.storage_foto import StorageFoto, estensione_immagine


class SessioneLiveError(Exception):
    pass


class SessioneNonTrovataError(SessioneLiveError):
    pass


class ConflittoSessioneError(SessioneLiveError):
    """Id gia' usato con dati diversi: niente viene sovrascritto."""


class FotoNonValidaError(SessioneLiveError):
    pass


def _utc(ts: datetime) -> datetime:
    """SQLite rilegge le date senza fuso: le trattiamo come UTC."""
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


class ServizioSessioneLive:
    def __init__(self, storage: StorageFoto, *, foto_max_byte: int = 15 * 1024 * 1024) -> None:
        self._storage = storage
        self._foto_max_byte = foto_max_byte

    # === Apertura / chiusura ===

    async def apri(
        self, db: AsyncSession, partita_id: str, dati: AperturaSessione
    ) -> tuple[StatoSessione, bool]:
        """Crea la partita con l'id dell'app. Ritorna (stato, creata_ora)."""
        esistente = await db.get(Partita, partita_id)
        if esistente is not None:
            await self._verifica_stessi_giocatori(db, partita_id, dati)
            return await self.stato(db, partita_id), False

        db.add(
            Partita(
                id=partita_id,
                data_inizio=dati.ts_inizio,
                luogo=dati.luogo,
                note=dati.note,
                stato_review=StatoReview.GREZZA,
            )
        )
        for g in dati.giocatori:
            db.add(
                GiocatorePartita(
                    partita_id=partita_id,
                    nome=g.nome,
                    colore=g.colore,
                    ordine_seduta=g.ordine_seduta,
                )
            )
        try:
            await db.commit()
        except IntegrityError:
            # due aperture in parallelo: vince la prima, la seconda la ritrova
            await db.rollback()
            await self._verifica_stessi_giocatori(db, partita_id, dati)
            return await self.stato(db, partita_id), False
        return await self.stato(db, partita_id), True

    async def chiudi(self, db: AsyncSession, partita_id: str, ts_fine: datetime) -> StatoSessione:
        partita = await self._partita(db, partita_id)
        partita.data_fine = ts_fine
        await db.commit()
        return await self.stato(db, partita_id)

    async def stato(self, db: AsyncSession, partita_id: str) -> StatoSessione:
        partita = await self._partita(db, partita_id)
        n_giocatori = await db.scalar(
            select(func.count()).where(GiocatorePartita.partita_id == partita_id)
        )
        n_eventi, ultimo_evento = (
            await db.execute(
                select(func.count(), func.max(EventoGrezzo.ts_evento)).where(
                    EventoGrezzo.partita_id == partita_id
                )
            )
        ).one()
        n_foto, ultima_foto = (
            await db.execute(
                select(func.count(), func.max(FotoPartita.ts_scatto)).where(
                    FotoPartita.partita_id == partita_id
                )
            )
        ).one()
        return StatoSessione(
            partita_id=partita_id,
            ts_inizio=_utc(partita.data_inizio),
            ts_fine=_utc(partita.data_fine) if partita.data_fine else None,
            chiusa=partita.data_fine is not None,
            n_giocatori=int(n_giocatori or 0),
            n_eventi=int(n_eventi or 0),
            n_foto=int(n_foto or 0),
            ultimo_evento=_utc(ultimo_evento) if ultimo_evento else None,
            ultima_foto=_utc(ultima_foto) if ultima_foto else None,
        )

    # === Lanci ===

    async def registra_eventi(
        self, db: AsyncSession, partita_id: str, eventi: list[EventoLive], *, _tentativo: int = 0
    ) -> EsitoInvioEventi:
        await self._partita(db, partita_id)

        ids = list(dict.fromkeys(e.id for e in eventi))
        gia: dict[str, str] = {
            row.id: row.partita_id
            for row in (
                await db.execute(
                    select(EventoGrezzo.id, EventoGrezzo.partita_id).where(
                        EventoGrezzo.id.in_(ids)
                    )
                )
            ).all()
        }

        ricevuti: list[str] = []
        gia_presenti: list[str] = []
        scartati: dict[str, str] = {}
        visti: set[str] = set()
        for ev in eventi:
            if ev.id in visti:
                continue
            visti.add(ev.id)
            if ev.id in gia:
                if gia[ev.id] == partita_id:
                    gia_presenti.append(ev.id)
                else:
                    scartati[ev.id] = "id gia' usato in un'altra partita"
                continue
            try:
                tipo = TipoEvento(ev.tipo)
            except ValueError:
                scartati[ev.id] = f"tipo '{ev.tipo}' sconosciuto"
                continue
            db.add(
                EventoGrezzo(
                    id=ev.id,
                    partita_id=partita_id,
                    ts_evento=ev.ts_evento,
                    tipo=tipo,
                    fonte=MAPPA_FONTE[ev.fonte],
                    confidenza=ev.confidenza,
                    dati=ev.dati,
                )
            )
            ricevuti.append(ev.id)

        try:
            await db.commit()
        except IntegrityError:
            # un altro invio ha inserito gli stessi id nel frattempo: si rifa' il conto
            await db.rollback()
            if _tentativo >= 1:
                raise
            return await self.registra_eventi(db, partita_id, eventi, _tentativo=1)
        return EsitoInvioEventi(ricevuti=ricevuti, gia_presenti=gia_presenti, scartati=scartati)

    # === Foto ===

    async def registra_foto(
        self,
        db: AsyncSession,
        partita_id: str,
        foto_id: str,
        *,
        ts_scatto: datetime,
        tipo: TipoFoto,
        contenuto: bytes,
        sha256_dichiarato: str | None = None,
    ) -> EsitoFoto:
        await self._partita(db, partita_id)

        if not contenuto:
            raise FotoNonValidaError("Foto vuota")
        if len(contenuto) > self._foto_max_byte:
            raise FotoNonValidaError(
                f"Foto troppo grande: {len(contenuto)} byte (massimo {self._foto_max_byte})"
            )
        estensione = estensione_immagine(contenuto)
        if estensione is None:
            raise FotoNonValidaError("Formato non supportato: servono JPEG o PNG")
        sha = hashlib.sha256(contenuto).hexdigest()
        if sha256_dichiarato and sha256_dichiarato.lower() != sha:
            raise FotoNonValidaError(
                "La foto e' arrivata incompleta o diversa (SHA-256 non corrisponde): riprovare"
            )

        esistente = await db.get(FotoPartita, foto_id)
        if esistente is not None:
            return self._esito_esistente(esistente, partita_id, sha)

        percorso = self._storage.salva(partita_id, foto_id, estensione, contenuto)
        db.add(
            FotoPartita(
                id=foto_id,
                partita_id=partita_id,
                ts_scatto=ts_scatto,
                tipo=tipo,
                file_path=str(percorso.resolve()),
                dimensione_byte=len(contenuto),
                sha256=sha,
            )
        )
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            esistente = await db.get(FotoPartita, foto_id)
            if esistente is None:
                raise
            return self._esito_esistente(esistente, partita_id, sha)
        return EsitoFoto(id=foto_id, stato="ricevuta", dimensione_byte=len(contenuto))

    @staticmethod
    def _esito_esistente(esistente: FotoPartita, partita_id: str, sha: str) -> EsitoFoto:
        if esistente.partita_id != partita_id:
            raise ConflittoSessioneError(f"La foto {esistente.id} appartiene a un'altra partita")
        if esistente.sha256 != sha:
            raise ConflittoSessioneError(
                f"La foto {esistente.id} esiste gia' con un contenuto diverso"
            )
        return EsitoFoto(
            id=esistente.id, stato="gia_presente", dimensione_byte=esistente.dimensione_byte
        )

    # === Verifica ===

    async def verifica(
        self, db: AsyncSession, partita_id: str, eventi: list[str], foto: list[str]
    ) -> EsitoVerifica:
        """Quali degli id che l'app ha ancora in coda il server non ha."""
        await self._partita(db, partita_id)
        eventi_presenti: set[str] = set()
        for blocco in _a_blocchi(eventi):
            eventi_presenti |= set(
                (
                    await db.scalars(
                        select(EventoGrezzo.id).where(
                            EventoGrezzo.partita_id == partita_id, EventoGrezzo.id.in_(blocco)
                        )
                    )
                ).all()
            )
        foto_presenti: set[str] = set()
        for blocco in _a_blocchi(foto):
            foto_presenti |= set(
                (
                    await db.scalars(
                        select(FotoPartita.id).where(
                            FotoPartita.partita_id == partita_id, FotoPartita.id.in_(blocco)
                        )
                    )
                ).all()
            )
        return EsitoVerifica(
            eventi_mancanti=[i for i in dict.fromkeys(eventi) if i not in eventi_presenti],
            foto_mancanti=[i for i in dict.fromkeys(foto) if i not in foto_presenti],
        )

    # === Helpers ===

    async def _partita(self, db: AsyncSession, partita_id: str) -> Partita:
        partita = await db.get(Partita, partita_id)
        if partita is None:
            raise SessioneNonTrovataError(f"Partita {partita_id} non aperta: chiamare prima PUT")
        return partita

    @staticmethod
    async def _verifica_stessi_giocatori(
        db: AsyncSession, partita_id: str, dati: AperturaSessione
    ) -> None:
        righe = (
            await db.execute(
                select(
                    GiocatorePartita.nome,
                    GiocatorePartita.colore,
                    GiocatorePartita.ordine_seduta,
                ).where(GiocatorePartita.partita_id == partita_id)
            )
        ).all()
        sul_server = {(n, str(c), o) for n, c, o in righe}
        inviati = {(g.nome, str(g.colore), g.ordine_seduta) for g in dati.giocatori}
        if sul_server != inviati:
            raise ConflittoSessioneError(
                f"La partita {partita_id} esiste gia' con giocatori diversi"
            )


def _a_blocchi(valori: list[str], dimensione: int = 500) -> list[list[str]]:
    unici = list(dict.fromkeys(valori))
    return [unici[i : i + dimensione] for i in range(0, len(unici), dimensione)]


async def foto_piu_vicina(
    db: AsyncSession,
    partita_id: str,
    ts: datetime,
    *,
    tolleranza_sec: float = 60.0,
    tipi: tuple[str, ...] | None = None,
) -> Path | None:
    """
    File della foto piu' vicina a `ts` (entro `tolleranza_sec`), o None.

    A parita' di distanza vince la foto scattata dopo: mostra la plancia
    come e' rimasta dopo l'azione.
    """
    query = select(FotoPartita.ts_scatto, FotoPartita.file_path).where(
        FotoPartita.partita_id == partita_id
    )
    if tipi:
        query = query.where(FotoPartita.tipo.in_(tipi))
    righe = (await db.execute(query)).all()
    if not righe:
        return None
    riferimento = _utc(ts)

    def distanza(riga: tuple[datetime, str]) -> tuple[float, int]:
        delta = (_utc(riga[0]) - riferimento).total_seconds()
        return (abs(delta), 0 if delta >= 0 else 1)

    migliore = min(((r[0], r[1]) for r in righe), key=distanza)
    if distanza(migliore)[0] > tolleranza_sec:
        return None
    return Path(migliore[1])
