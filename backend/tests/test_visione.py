"""
Test del riconoscimento carri preso da risiko_webapp: poligoni dei
territori, classi del modello, colore K-means e integrazione con ServizioCV.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.servizi.cv_servizio import (
    ClientCV,
    DetectionCV,
    ServizioCV,
    parsa_classe_modello,
)
from app.servizi.estrazione_frame_servizio import ServizioEstrazioneFrame
from app.servizi.raddrizzamento_servizio import ServizioRaddrizzamento
from app.storage.estrattore_frame import EstrattoreFrameMock
from app.storage.raddrizzatore import RaddrizzatoreMock
from app.storage.storage_frame import StorageFrame
from app.visione import percorso_img_riferimento
from app.visione.classi_modello import tipo_e_armate
from app.visione.mappa_territori import (
    PERCORSO_PLANCIA_DEFAULT,
    MappaTerritori,
    ZoneTerritorio,
    punto_nel_poligono,
)
from risiko_engine.mappa import TERRITORI
from tests.test_cv_servizio import _crea_partita_con_evento


def _centroide(poligono: list[tuple[float, float]]) -> tuple[float, float]:
    xs = [p[0] for p in poligono]
    ys = [p[1] for p in poligono]
    return (sum(xs) / len(xs), sum(ys) / len(ys))


# === Poligoni ===


def test_punto_nel_poligono_quadrato() -> None:
    q = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert punto_nel_poligono((5, 5), q)
    assert punto_nel_poligono((0, 5), q)  # bordo conta come dentro
    assert not punto_nel_poligono((11, 5), q)
    assert not punto_nel_poligono((5, 5), q[:2])  # non e' un poligono


def test_mappa_webapp_ha_i_42_territori_del_motore() -> None:
    mappa = MappaTerritori.da_file_via()
    assert sorted(mappa.territori) == sorted(TERRITORI)
    for t in mappa.territori:
        z = mappa.zone(t)
        assert z.core and z.territorio and z.riserva, t


def test_centro_di_ogni_core_cade_nel_suo_territorio() -> None:
    mappa = MappaTerritori.da_file_via()
    sbagliati = []
    for t in mappa.territori:
        core = mappa.zone(t).core
        assert core is not None
        c = _centroide(core)
        if not punto_nel_poligono(c, core):
            continue  # core concavo: il centroide puo' cadere fuori
        if mappa.assegna([c])[0] != t:
            sbagliati.append(t)
    assert sbagliati == []


def test_poligoni_scalati_sul_frame_piu_grande() -> None:
    base = MappaTerritori.da_file_via()
    doppia = MappaTerritori.da_file_via(dimensioni_frame=(1844, 1036))
    core = base.zone("brasile").core
    assert core is not None
    x, y = _centroide(core)
    assert doppia.assegna([(x * 2, y * 2)]) == ["brasile"]


def _quad(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def test_assegna_core_prima_di_territorio_e_riserva_solo_se_vuoto() -> None:
    mappa = MappaTerritori({
        # il contorno di "a" invade il core di "b": vince il core
        "a": ZoneTerritorio(_quad(0, 0, 10, 10), _quad(0, 0, 30, 10), _quad(0, 10, 10, 20)),
        "b": ZoneTerritorio(_quad(20, 0, 30, 10), _quad(20, 0, 30, 10), None),
        # "c" e' vuoto: la sua riserva raccoglie i carri sbordati
        "c": ZoneTerritorio(_quad(50, 0, 60, 10), _quad(50, 0, 60, 10), _quad(40, 20, 60, 30)),
    })
    centri = [
        (25, 5),   # core di b (anche nel territorio di a)
        (15, 5),   # solo territorio di a
        (5, 15),   # riserva di a, ma a ha gia' carri -> nessuno
        (45, 25),  # riserva di c, c e' vuoto -> c
        (55, 25),  # stessa riserva -> c
        (100, 100),
    ]
    assert mappa.assegna(centri) == ["b", "a", None, "c", "c", None]


def test_riferimento_proprio_vince_su_quello_della_webapp(tmp_path: Path) -> None:
    assert percorso_img_riferimento(tmp_path) == PERCORSO_PLANCIA_DEFAULT
    assert PERCORSO_PLANCIA_DEFAULT.exists()
    proprio = tmp_path / "img_riferimento.jpg"
    proprio.write_bytes(b"jpg")
    assert percorso_img_riferimento(tmp_path) == proprio


# === Classi del modello ===


def test_classi_tank_tank_big_flag() -> None:
    assert tipo_e_armate("tank") == ("carro_piccolo", 1)
    assert tipo_e_armate("TANK_BIG ") == ("carro_medio", 5)
    assert tipo_e_armate("flag") == ("carro_grande", 10)
    # modello a classe unica della webapp
    assert tipo_e_armate("carro") == ("carro_piccolo", 1)
    assert parsa_classe_modello("flag") == (None, "carro_grande", 10)


# === Colore + territorio sul frame ===

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

# colori dei carri come li conosce il classificatore della webapp (BGR)
_BGR = {
    "rosso": (0, 0, 200),
    "verde": (40, 140, 40),
    "blu": (120, 40, 15),
    "giallo": (0, 210, 220),
}
_TERRITORI_PER_COLORE = {
    "rosso": ["brasile", "argentina", "peru"],
    "verde": ["egitto", "congo", "madagascar"],
    "blu": ["cina", "india", "siberia"],
    "giallo": ["alaska", "ontario", "quebec"],
}


def _frame_sintetico(tmp_path: Path) -> tuple[Path, list[DetectionCV], dict[int, tuple[str, str]]]:
    """Plancia grigia 922x518 con un carro colorato al centro dei core."""
    mappa = MappaTerritori.da_file_via()
    img = np.full((518, 922, 3), 170, dtype=np.uint8)
    dets: list[DetectionCV] = []
    attesi: dict[int, tuple[str, str]] = {}
    for colore, territori in _TERRITORI_PER_COLORE.items():
        for t in territori:
            core = mappa.zone(t).core
            assert core is not None
            x, y = (int(v) for v in _centroide(core))
            cv2.rectangle(img, (x - 7, y - 7), (x + 7, y + 7), _BGR[colore], -1)
            attesi[len(dets)] = (colore, t)
            dets.append(DetectionCV(
                territorio=None, colore=None, tipo_pedina_dominante="carro_piccolo",
                n_armate_stimate=1, bbox=(x - 8, y - 8, 16, 16), confidence=0.6,
                scomposizione=[],
            ))
    frame = tmp_path / "frame.jpg"
    cv2.imwrite(str(frame), img, [cv2.IMWRITE_JPEG_QUALITY, 98])
    return frame, dets, attesi


def test_arricchitore_assegna_colore_e_territorio(tmp_path: Path) -> None:
    from app.visione.arricchimento import ArricchitoreDetection

    frame, dets, attesi = _frame_sintetico(tmp_path)
    ricchi = ArricchitoreDetection().arricchisci(
        frame, dets, ["rosso", "blu", "verde", "giallo"],
    )
    assert len(ricchi) == len(dets)
    for i, d in enumerate(ricchi):
        assert (d.colore, d.territorio) == attesi[i]
        assert "colore_sicuro" in d.scomposizione[-1]


def test_arricchitore_scarta_box_enormi(tmp_path: Path) -> None:
    from app.visione.arricchimento import ArricchitoreDetection

    frame, dets, _ = _frame_sintetico(tmp_path)
    enorme = replace(dets[0], bbox=(0, 0, 400, 300))
    ricchi = ArricchitoreDetection().arricchisci(
        frame, [*dets, enorme], ["rosso", "blu", "verde", "giallo"],
    )
    assert len(ricchi) == len(dets)


def test_arricchitore_frame_illeggibile(tmp_path: Path) -> None:
    from app.visione.arricchimento import ArricchimentoError, ArricchitoreDetection

    rotto = tmp_path / "rotto.jpg"
    rotto.write_bytes(b"non e' un jpeg")
    with pytest.raises(ArricchimentoError):
        ArricchitoreDetection().arricchisci(rotto, [], ["rosso"])


# === Integrazione con ServizioCV ===


class _ClientFisso(ClientCV):
    def __init__(self, dets: list[DetectionCV]) -> None:
        self._dets = dets

    @property
    def versione_modello(self) -> str:
        return "fisso-v1"

    async def inferisci(self, percorso_frame_raddrizzato: Path) -> list[DetectionCV]:
        return list(self._dets)


class _ArricchitoreSpia:
    def __init__(self) -> None:
        self.colori: list[str] | None = None

    def arricchisci(
        self, percorso_frame: Path, detection: list[DetectionCV], colori_attivi: list[str],
    ) -> list[DetectionCV]:
        self.colori = colori_attivi
        return [replace(d, territorio="brasile", colore="rosso") for d in detection]


@pytest.mark.asyncio
async def test_servizio_cv_usa_arricchitore_con_i_colori_della_partita(
    sessione_test: AsyncSession, tmp_path: Path,
) -> None:
    video = tmp_path / "video.mp4"
    video.write_bytes(b"fake-mp4")
    storage = StorageFrame(tmp_path / "frames")
    raddrizzamento = ServizioRaddrizzamento(
        servizio_estrazione=ServizioEstrazioneFrame(
            storage=storage, estrattore=EstrattoreFrameMock(),
        ),
        storage=storage,
        raddrizzatore=RaddrizzatoreMock(),
    )
    det = DetectionCV(
        territorio=None, colore=None, tipo_pedina_dominante="carro_medio",
        n_armate_stimate=5, bbox=(10, 10, 16, 16), confidence=0.7, scomposizione=[],
    )
    spia = _ArricchitoreSpia()
    servizio = ServizioCV(raddrizzamento, _ClientFisso([det]), arricchitore=spia)

    p, ev = await _crea_partita_con_evento(sessione_test, video)
    await raddrizzamento.calibra(sessione_test, p.id)
    inferenze = await servizio.analizza_evento(sessione_test, p.id, ev.id)

    assert spia.colori == ["rosso", "blu"]  # in ordine di seduta
    assert len(inferenze) == 1
    assert inferenze[0].territorio == "brasile"
    assert inferenze[0].colore == "rosso"
    assert inferenze[0].n_armate_stimate == 5
