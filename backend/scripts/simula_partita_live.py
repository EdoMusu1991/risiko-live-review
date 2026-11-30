"""
Simula una partita del Gufo registrata in sessione live con rete scarsa.

Genera una partita di 1h45 (4 giocatori, ~180 attacchi con 3 dadi in
attacco e fino a 3 in difesa, sdadate dal 35° giro, una foto ogni 15 s
e una a ogni attacco) e la invia come farebbe l'app:

- al club la rete c'e' solo a tratti; quando c'e', una parte delle
  richieste si perde prima di arrivare e una parte arriva ma la risposta
  si perde (l'app non sa che il server l'ha ricevuta e la rimanda);
- l'ordine di invio e' mescolato;
- a casa, sul WiFi, l'app svuota la coda e chiede al server cosa manca.

Alla fine controlla che il server abbia esattamente tutto, senza doppioni.

Uso:
    python -m scripts.simula_partita_live              # in memoria, niente server
    python -m scripts.simula_partita_live --url https://... --perdita 0.3
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import random
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx

GIOCATORI = [
    {"nome": "Blu", "colore": "blu", "ordine_seduta": 1},
    {"nome": "Rosso", "colore": "rosso", "ordine_seduta": 2},
    {"nome": "Verde", "colore": "verde", "ordine_seduta": 3},
    {"nome": "Giallo", "colore": "giallo", "ordine_seduta": 4},
]


class RetePersaError(Exception):
    """La richiesta non e' arrivata, o e' arrivata ma la risposta no."""


@dataclass
class Partita:
    id: str
    inizio: datetime
    fine: datetime
    eventi: list[dict[str, Any]]
    foto: list[dict[str, Any]]


def genera_partita(
    rng: random.Random,
    *,
    durata_min: int = 105,
    n_attacchi: int = 180,
    scatto_sec: int = 15,
) -> Partita:
    inizio = datetime(2026, 11, 7, 20, 0, tzinfo=UTC)
    fine = inizio + timedelta(minutes=durata_min)
    eventi: list[dict[str, Any]] = []
    foto: list[dict[str, Any]] = []

    def jpeg(etichetta: str) -> bytes:
        # foto finta ma con l'intestazione JPEG vera; ~20 KB per pesare come una piccola foto
        corpo = hashlib.sha256(etichetta.encode()).digest() * 640
        return b"\xff\xd8\xff\xe0" + corpo

    def lancio(ts: datetime, ruolo: str, slot: int) -> None:
        eventi.append({
            "id": str(uuid.uuid4()),
            "ts_evento": ts.isoformat(),
            "tipo": "dadi_lanciati",
            "fonte": "dado_ble",
            "confidenza": 1.0,
            "dati": {
                "ble_id": f"GD:{ruolo[:3]}:{slot}",
                "ruolo": ruolo,
                "slot": slot,
                "valore": rng.randint(1, 6),
            },
        })

    def scatta(ts: datetime, tipo: str) -> None:
        contenuto = jpeg(f"{tipo}-{ts.isoformat()}-{len(foto)}")
        foto.append({"id": str(uuid.uuid4()), "ts": ts, "tipo": tipo, "contenuto": contenuto})

    scatta(inizio - timedelta(seconds=30), "calibrazione")
    t = 0
    while t <= durata_min * 60:
        scatta(inizio + timedelta(seconds=t), "periodica")
        t += scatto_sec

    istanti = sorted(rng.uniform(60, durata_min * 60 - 120) for _ in range(n_attacchi))
    for sec in istanti:
        ts = inizio + timedelta(seconds=sec)
        n_dif = rng.choice([1, 2, 3, 3])
        for slot in range(1, 4):
            lancio(ts + timedelta(milliseconds=rng.randint(0, 600)), "attaccante", slot)
        for slot in range(1, n_dif + 1):
            lancio(ts + timedelta(milliseconds=rng.randint(700, 1500)), "difensore", slot)
        scatta(ts + timedelta(seconds=2), "lancio")

    # sdadate: dal 35° giro, 2 dadi attaccante a fine turno (circa gli ultimi 25 minuti)
    for k in range(rng.randint(3, 8)):
        ts = fine - timedelta(minutes=25) + timedelta(minutes=3 * k)
        for slot in (1, 2):
            lancio(ts + timedelta(milliseconds=200 * slot), "attaccante", slot)

    scatta(fine, "finale")
    return Partita(str(uuid.uuid4()), inizio, fine, eventi, foto)


@dataclass
class AppSimulata:
    """Il telefono: coda locale, invii che falliscono, nuovi tentativi."""

    client: httpx.AsyncClient
    partita: Partita
    rng: random.Random
    perdita: float
    coda_eventi: list[dict[str, Any]] = field(default_factory=list)
    coda_foto: list[dict[str, Any]] = field(default_factory=list)
    richieste: int = 0
    perse_andata: int = 0
    perse_ritorno: int = 0

    async def _richiesta(self, metodo: str, url: str, **kw: Any) -> httpx.Response:
        self.richieste += 1
        caso = self.rng.random()
        if caso < self.perdita / 2:
            self.perse_andata += 1
            raise RetePersaError("non arrivata")
        r = await self.client.request(metodo, url, **kw)
        if caso < self.perdita:
            self.perse_ritorno += 1
            raise RetePersaError("arrivata, risposta persa")
        if r.status_code >= 400:
            raise RuntimeError(f"{metodo} {url} -> {r.status_code}: {r.text[:300]}")
        return r

    async def apri(self) -> None:
        while True:
            try:
                await self._richiesta(
                    "PUT",
                    f"/api/sessioni/{self.partita.id}",
                    json={"ts_inizio": self.partita.inizio.isoformat(), "giocatori": GIOCATORI},
                )
                return
            except RetePersaError:
                continue

    async def svuota(self, max_richieste: int) -> None:
        """Prova a inviare un po' della coda, in ordine mescolato."""
        for _ in range(max_richieste):
            if not self.coda_eventi and not self.coda_foto:
                return
            if self.coda_eventi and (not self.coda_foto or self.rng.random() < 0.5):
                blocco = self.rng.sample(self.coda_eventi, min(40, len(self.coda_eventi)))
                try:
                    r = await self._richiesta(
                        "POST", f"/api/sessioni/{self.partita.id}/eventi", json={"eventi": blocco}
                    )
                except RetePersaError:
                    continue
                esito = r.json()
                confermati = set(esito["ricevuti"]) | set(esito["gia_presenti"])
                if esito["scartati"]:
                    raise RuntimeError(f"Eventi scartati: {esito['scartati']}")
                self.coda_eventi = [e for e in self.coda_eventi if e["id"] not in confermati]
            else:
                foto = self.rng.choice(self.coda_foto)
                try:
                    await self._richiesta(
                        "PUT",
                        f"/api/sessioni/{self.partita.id}/foto/{foto['id']}",
                        files={"file": ("f.jpg", foto["contenuto"], "image/jpeg")},
                        data={
                            "ts_scatto": foto["ts"].isoformat(),
                            "tipo": foto["tipo"],
                            "sha256": hashlib.sha256(foto["contenuto"]).hexdigest(),
                        },
                    )
                except RetePersaError:
                    continue
                self.coda_foto = [f for f in self.coda_foto if f["id"] != foto["id"]]


async def simula(
    client: httpx.AsyncClient,
    *,
    seed: int = 7,
    perdita: float = 0.25,
    segnale: float = 0.3,
    durata_min: int = 105,
    n_attacchi: int = 180,
) -> dict[str, Any]:
    rng = random.Random(seed)
    partita = genera_partita(rng, durata_min=durata_min, n_attacchi=n_attacchi)
    app = AppSimulata(client, partita, rng, perdita)

    eventi = sorted(partita.eventi, key=lambda e: e["ts_evento"])
    foto = sorted(partita.foto, key=lambda f: f["ts"])
    await app.apri()

    # al club: minuto per minuto si accumula in coda; c'e' segnale solo a tratti
    for minuto in range(durata_min + 2):
        limite = (partita.inizio + timedelta(minutes=minuto)).isoformat()
        while eventi and eventi[0]["ts_evento"] <= limite:
            app.coda_eventi.append(eventi.pop(0))
        while foto and foto[0]["ts"].isoformat() <= limite:
            app.coda_foto.append(foto.pop(0))
        if rng.random() < segnale:
            await app.svuota(max_richieste=6)
    app.coda_eventi += eventi
    app.coda_foto += foto
    in_coda_a_fine_partita = (len(app.coda_eventi), len(app.coda_foto))

    # chiusura (anche questa va riprovata)
    while True:
        try:
            await app._richiesta(
                "POST",
                f"/api/sessioni/{partita.id}/chiudi",
                json={"ts_fine": partita.fine.isoformat()},
            )
            break
        except RetePersaError:
            continue

    # a casa sul WiFi: niente perdite, si svuota tutto e si chiede cosa manca
    app.perdita = 0.0
    await app.svuota(max_richieste=10_000)
    verifica = (
        await client.post(
            f"/api/sessioni/{partita.id}/verifica",
            json={
                "eventi": [e["id"] for e in partita.eventi],
                "foto": [f["id"] for f in partita.foto],
            },
        )
    ).json()
    stato = (await client.get(f"/api/sessioni/{partita.id}")).json()

    return {
        "partita_id": partita.id,
        "eventi_generati": len(partita.eventi),
        "foto_generate": len(partita.foto),
        "mb_foto": round(sum(len(f["contenuto"]) for f in partita.foto) / 1e6, 1),
        "eventi_sul_server": stato["n_eventi"],
        "foto_sul_server": stato["n_foto"],
        "in_coda_a_fine_partita": in_coda_a_fine_partita,
        "richieste": app.richieste,
        "perse_andata": app.perse_andata,
        "perse_ritorno": app.perse_ritorno,
        "mancanti": verifica,
        "chiusa": stato["chiusa"],
    }


async def _in_memoria(args: argparse.Namespace) -> dict[str, Any]:
    """Backend vero, in processo, con DB e foto in una cartella temporanea."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.configurazione import Base, get_sessione_db
    from app.main import app
    from app.routers.sessione_live import get_servizio_sessione
    from app.servizi.sessione_live_servizio import ServizioSessioneLive
    from app.storage.storage_foto import StorageFoto

    with tempfile.TemporaryDirectory() as cartella:
        engine = create_async_engine(f"sqlite+aiosqlite:///{cartella}/sim.db")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, expire_on_commit=False)

        async def sessione():  # type: ignore[no-untyped-def]
            async with factory() as s:
                yield s

        app.dependency_overrides[get_sessione_db] = sessione
        app.dependency_overrides[get_servizio_sessione] = lambda: ServizioSessioneLive(
            StorageFoto(Path(cartella) / "foto")
        )
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://sim"
            ) as client:
                return await simula(client, seed=args.seed, perdita=args.perdita)
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()


async def _remoto(args: argparse.Namespace) -> dict[str, Any]:
    async with httpx.AsyncClient(base_url=args.url, timeout=60) as client:
        return await simula(client, seed=args.seed, perdita=args.perdita)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--url", help="backend vero (es. https://...railway.app); senza = in memoria"
    )
    parser.add_argument("--perdita", type=float, default=0.25, help="quota di richieste perse")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    esito = asyncio.run(_remoto(args) if args.url else _in_memoria(args))
    for chiave, valore in esito.items():
        print(f"{chiave:24} {valore}")
    ok = (
        esito["eventi_sul_server"] == esito["eventi_generati"]
        and esito["foto_sul_server"] == esito["foto_generate"]
        and not esito["mancanti"]["eventi_mancanti"]
        and not esito["mancanti"]["foto_mancanti"]
    )
    print("\nRISULTATO:", "tutto arrivato, nessun doppione" if ok else "MANCA QUALCOSA")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
