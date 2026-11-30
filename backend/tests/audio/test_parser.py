"""Test del parser eventi audio."""

import pytest
from app.audio.tipi import Trascrizione, SegmentoTrascritto, ParolaTrascritta
from app.audio.parser import estrai_eventi


def _trascr(testo: str, ts_inizio: float = 0.0, ts_fine: float = 5.0) -> Trascrizione:
    """Crea una trascrizione minima con un solo segmento."""
    return Trascrizione(
        lingua="it",
        durata_sec=ts_fine,
        segmenti=(
            SegmentoTrascritto(
                testo=testo,
                ts_inizio=ts_inizio,
                ts_fine=ts_fine,
                parole=(),
            ),
        ),
        testo_completo=testo,
    )


# ============================================================================
# dichiarazione_valore
# ============================================================================

def test_dichiarazione_valore_singolo():
    eventi = estrai_eventi(_trascr("ho fatto tre"))
    dichiar = [e for e in eventi if e.tipo == "dichiarazione_valore"]
    assert len(dichiar) == 1
    assert dichiar[0].dati["valori"] == [3]
    assert dichiar[0].confidenza >= 0.7  # ha trigger "ho" + "fatto"


def test_dichiarazione_valore_multipli():
    eventi = estrai_eventi(_trascr("ho tirato sei sei e quattro"))
    dichiar = [e for e in eventi if e.tipo == "dichiarazione_valore"]
    assert len(dichiar) == 1
    assert dichiar[0].dati["valori"] == [6, 6, 4]


def test_dichiarazione_valore_doppio_sei():
    eventi = estrai_eventi(_trascr("ho fatto doppio sei"))
    dichiar = [e for e in eventi if e.tipo == "dichiarazione_valore"]
    assert len(dichiar) == 1
    assert dichiar[0].dati["valori"] == [6, 6]


def test_dichiarazione_valore_tris():
    eventi = estrai_eventi(_trascr("tris di sei"))
    dichiar = [e for e in eventi if e.tipo == "dichiarazione_valore"]
    assert len(dichiar) == 1
    assert dichiar[0].dati["valori"] == [6, 6, 6]


def test_numero_isolato_senza_trigger_e_scartato():
    """'tre' senza contesto = ambiguo, non emettiamo."""
    eventi = estrai_eventi(_trascr("tre"))
    dichiar = [e for e in eventi if e.tipo == "dichiarazione_valore"]
    assert dichiar == []


def test_numero_isolato_in_data():
    """'nel 2024 erano in tre' → 2024 e' un anno, tre e' singolo senza trigger."""
    # Cifra '2024' non e' in 1-6, quindi solo "tre" rimane; senza trigger → scartato
    eventi = estrai_eventi(_trascr("nel 2024 erano in tre"))
    dichiar = [e for e in eventi if e.tipo == "dichiarazione_valore"]
    assert dichiar == []


def test_due_numeri_vicini_senza_trigger():
    """'tre due' senza trigger = confidenza bassa ma emessa."""
    eventi = estrai_eventi(_trascr("tre due"))
    dichiar = [e for e in eventi if e.tipo == "dichiarazione_valore"]
    assert len(dichiar) == 1
    assert dichiar[0].confidenza < 0.7  # bassa


def test_cap_a_6_valori():
    """Piu' di 6 valori → tagliato a 6."""
    eventi = estrai_eventi(_trascr("ho fatto uno due tre quattro cinque sei uno due"))
    dichiar = [e for e in eventi if e.tipo == "dichiarazione_valore"]
    assert len(dichiar[0].dati["valori"]) == 6


# ============================================================================
# menzione_territorio
# ============================================================================

def test_menzione_singolo():
    eventi = estrai_eventi(_trascr("Sono in Kamchatka adesso"))
    menzioni = [e for e in eventi if e.tipo == "menzione_territorio"]
    assert len(menzioni) == 1
    assert menzioni[0].dati["territorio_id"] == "kamchatka"
    assert menzioni[0].dati["territorio_nome"] == "Kamchatka"


def test_menzione_multipli():
    eventi = estrai_eventi(_trascr("Dalla Kamchatka mi muovo verso l'Alaska"))
    ids = [
        e.dati["territorio_id"]
        for e in eventi
        if e.tipo == "menzione_territorio"
    ]
    assert ids == ["kamchatka", "alaska"]


def test_menzione_multi_parola():
    eventi = estrai_eventi(_trascr("Attacco gli Stati Uniti Orientali"))
    ids = [
        e.dati["territorio_id"]
        for e in eventi
        if e.tipo == "menzione_territorio"
    ]
    assert ids == ["stati_uniti_orientali"]


def test_menzione_varianti_fonetiche():
    """Whisper sbaglia trascrizione di nomi esotici."""
    eventi = estrai_eventi(_trascr("La yakutia si difende"))
    ids = [
        e.dati["territorio_id"]
        for e in eventi
        if e.tipo == "menzione_territorio"
    ]
    assert ids == ["jacuzia"]


# ============================================================================
# azione
# ============================================================================

def test_azione_attacco_con_territori():
    """'Kamchatka attacca Alaska' → azione con da/a."""
    eventi = estrai_eventi(_trascr("La Kamchatka attacca l'Alaska"))
    azioni = [e for e in eventi if e.tipo == "azione"]
    assert len(azioni) == 1
    a = azioni[0]
    assert a.dati["azione"] == "attacco"
    assert a.dati["da"] == "kamchatka"
    assert a.dati["a"] == "alaska"
    assert a.confidenza >= 0.7


def test_azione_difesa():
    eventi = estrai_eventi(_trascr("difendo con tre"))
    azioni = [e for e in eventi if e.tipo == "azione"]
    assert len(azioni) == 1
    assert azioni[0].dati["azione"] == "difesa"


def test_azione_rinforzo_con_territorio():
    """Il rinforzo ha SOLO destinazione, non origine: il territorio va in 'a'."""
    eventi = estrai_eventi(_trascr("rinforzo la Mongolia con quattro armate"))
    azioni = [e for e in eventi if e.tipo == "azione"]
    assert len(azioni) == 1
    assert azioni[0].dati["azione"] == "rinforzo"
    assert azioni[0].dati["a"] == "mongolia"
    assert "da" not in azioni[0].dati  # rinforzo non ha origine


def test_azione_passa():
    eventi = estrai_eventi(_trascr("passo il turno"))
    azioni = [e for e in eventi if e.tipo == "azione"]
    assert len(azioni) == 1
    assert azioni[0].dati["azione"] == "passa_turno"


def test_azione_spostamento():
    eventi = estrai_eventi(_trascr("sposto dal Brasile al Perù"))
    azioni = [e for e in eventi if e.tipo == "azione"]
    assert len(azioni) == 1
    a = azioni[0]
    assert a.dati["azione"] == "spostamento"
    assert a.dati["da"] == "brasile"
    assert a.dati["a"] == "peru"


def test_azione_conquista():
    eventi = estrai_eventi(_trascr("ho conquistato la Kamchatka"))
    azioni = [e for e in eventi if e.tipo == "azione"]
    assert azioni[0].dati["azione"] == "conquista"


def test_azione_senza_territori_confidenza_bassa():
    eventi = estrai_eventi(_trascr("io attacco e basta"))
    azioni = [e for e in eventi if e.tipo == "azione"]
    assert len(azioni) == 1
    assert azioni[0].confidenza < 0.6


# ============================================================================
# Scenari combinati
# ============================================================================

def test_scenario_attacco_completo():
    """
    Una frase con TUTTO: azione + territori + valori dadi.
    Genera 3 eventi: dichiarazione_valore + 2 menzioni + 1 azione.
    """
    eventi = estrai_eventi(_trascr(
        "Attacco l'Alaska dalla Kamchatka, ho fatto tre due e uno"
    ))
    tipi = sorted({e.tipo for e in eventi})
    assert tipi == ["azione", "dichiarazione_valore", "menzione_territorio"]

    azione = next(e for e in eventi if e.tipo == "azione")
    assert azione.dati["azione"] == "attacco"
    # "Attacco l'Alaska dalla Kamchatka":
    # "dalla" davanti a Kamchatka = origine, Alaska = bersaglio
    assert azione.dati["da"] == "kamchatka"
    assert azione.dati["a"] == "alaska"

    dichiar = next(e for e in eventi if e.tipo == "dichiarazione_valore")
    assert dichiar.dati["valori"] == [3, 2, 1]


def test_segmenti_multipli():
    """Trascrizione con 2 segmenti distinti."""
    tr = Trascrizione(
        lingua="it",
        durata_sec=10.0,
        segmenti=(
            SegmentoTrascritto(
                testo="Attacco la Kamchatka",
                ts_inizio=0.0, ts_fine=2.0, parole=(),
            ),
            SegmentoTrascritto(
                testo="Ho fatto doppio sei",
                ts_inizio=5.0, ts_fine=7.0, parole=(),
            ),
        ),
        testo_completo="Attacco la Kamchatka. Ho fatto doppio sei.",
    )
    eventi = estrai_eventi(tr)
    # Almeno: 1 azione (con territorio), 1 menzione, 1 dichiarazione
    azioni = [e for e in eventi if e.tipo == "azione"]
    menzioni = [e for e in eventi if e.tipo == "menzione_territorio"]
    dichiar = [e for e in eventi if e.tipo == "dichiarazione_valore"]
    assert len(azioni) == 1
    assert len(menzioni) == 1
    assert len(dichiar) == 1
    # Timestamp preservati dai segmenti originali
    assert azioni[0].ts_inizio == 0.0
    assert dichiar[0].ts_inizio == 5.0


def test_to_dict_serializzabile():
    """Gli eventi devono essere serializzabili a JSON."""
    import json
    eventi = estrai_eventi(_trascr("ho fatto tre due", 0.0, 2.5))
    for e in eventi:
        d = e.to_dict()
        # deve essere JSON-encodable
        s = json.dumps(d)
        assert isinstance(s, str)
