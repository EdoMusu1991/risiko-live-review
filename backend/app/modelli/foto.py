"""
Foto della plancia scattate durante la partita (sessione live).

Al posto del video continuo, l'app scatta una foto ogni ~15 secondi e una
a ogni lancio, e le invia una alla volta quando c'e' rete. L'id lo genera
il telefono: un reinvio della stessa foto non crea doppioni.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.configurazione import Base


class FotoPartita(Base):
    __tablename__ = "foto_partita"

    #: UUID generato dall'app: chiave di idempotenza.
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    partita_id: Mapped[str] = mapped_column(
        ForeignKey("partita.id", ondelete="CASCADE"), nullable=False
    )

    #: Momento dello scatto, orologio del telefono (UTC).
    ts_scatto: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    #: "periodica" | "lancio" | "calibrazione" | "finale".
    tipo: Mapped[str] = mapped_column(String(20), nullable=False)

    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    dimensione_byte: Mapped[int] = mapped_column(nullable=False)

    #: SHA-256 del contenuto: distingue un reinvio identico da un conflitto.
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    data_ricezione: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("ix_foto_partita_ts", "partita_id", "ts_scatto"),)

    def __repr__(self) -> str:
        return f"FotoPartita(tipo={self.tipo}, ts={self.ts_scatto})"
