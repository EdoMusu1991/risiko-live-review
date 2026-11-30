"""Test del lookup territori."""

import pytest
from app.audio.dati.territori_risiko import (
    TERRITORI,
    cerca_territorio,
    estrai_territori_da_frase,
    ID_VERSO_TERRITORIO,
)


def test_42_territori():
    """La scatola classica ha esattamente 42 territori."""
    assert len(TERRITORI) == 42


def test_id_unici():
    """Tutti gli id devono essere unici (chiavi del dict ID_VERSO_TERRITORIO)."""
    ids = [t.id for t in TERRITORI]
    assert len(ids) == len(set(ids))


def test_continenti_corretti():
    """Conteggio territori per continente: 9+4+7+6+12+4=42."""
    from collections import Counter
    counter = Counter(t.continente for t in TERRITORI)
    assert counter == {
        "nord_america": 9,
        "sud_america": 4,
        "europa": 7,
        "africa": 6,
        "asia": 12,
        "oceania": 4,
    }


# ---- Lookup singolo ----

@pytest.mark.parametrize("input_text, expected_id", [
    ("Alaska", "alaska"),
    ("alaska", "alaska"),
    ("ALASKA", "alaska"),
    ("Kamchatka", "kamchatka"),
    ("kamciatca", "kamchatka"),       # variante fonetica
    ("Jacuzia", "jacuzia"),
    ("yakutia", "jacuzia"),           # nome inglese
    ("Perù", "peru"),                 # accento
    ("peru", "peru"),
    ("Quebec", "quebec"),
    ("kebec", "quebec"),
    ("Sud-Est Asiatico", "sud_est_asiatico"),
    ("sud est asiatico", "sud_est_asiatico"),
    ("sudest asiatico", "sud_est_asiatico"),
    ("Stati Uniti Occidentali", "stati_uniti_occidentali"),
    ("usa ovest", "stati_uniti_occidentali"),
    ("Territori del Nord-Ovest", "territori_nord_ovest"),
    ("Africa Orientale", "africa_orientale"),
    ("Europa Meridionale", "europa_meridionale"),
    ("Nuova Guinea", "nuova_guinea"),
    ("Medio Oriente", "medio_oriente"),
    ("medioriente", "medio_oriente"),
])
def test_cerca_territorio_match(input_text, expected_id):
    assert cerca_territorio(input_text) == expected_id


@pytest.mark.parametrize("input_text", [
    "Roma",
    "Milano",
    "California",      # non e' un territorio Risiko classico
    "Yellowstone",
    "",
    "abc xyz",
])
def test_cerca_territorio_no_match(input_text):
    assert cerca_territorio(input_text) is None


# ---- Estrazione da frase ----

def test_estrai_territori_singolo():
    """Frase con un singolo territorio."""
    risultati = estrai_territori_da_frase("Attacco la Kamchatka con tre armate")
    ids = [r[0] for r in risultati]
    assert ids == ["kamchatka"]


def test_estrai_territori_multipli():
    """Frase con piu' territori in sequenza."""
    risultati = estrai_territori_da_frase(
        "La Kamchatka attacca l'Alaska e poi sposto in Cita"
    )
    ids = [r[0] for r in risultati]
    assert ids == ["kamchatka", "alaska", "cita"]


def test_estrai_territori_multi_parola():
    """Nomi multi-token come 'Sud-Est Asiatico' e 'Stati Uniti Occidentali'."""
    risultati = estrai_territori_da_frase(
        "Dal Sud-Est Asiatico attacco gli Stati Uniti Occidentali"
    )
    ids = [r[0] for r in risultati]
    assert "sud_est_asiatico" in ids
    assert "stati_uniti_occidentali" in ids


def test_estrai_territori_varianti_fonetiche():
    """Whisper trascrive male: dobbiamo riconoscerlo lo stesso."""
    risultati = estrai_territori_da_frase("La iacuzia attacca la kamciatca")
    ids = [r[0] for r in risultati]
    assert "jacuzia" in ids
    assert "kamchatka" in ids


def test_estrai_territori_nessuno():
    """Frase senza territori → lista vuota."""
    assert estrai_territori_da_frase("Ho fatto tre con un dado") == []


def test_estrai_territori_greedy_lunghi_prima():
    """
    'Stati Uniti Occidentali' non deve essere matchato come 'Stati' + 'Uniti'
    + 'Occidentali' separati (che non sono territori comunque, ma il principio
    sta nel greedy lungo-prima).
    """
    risultati = estrai_territori_da_frase("attacco Australia Orientale")
    ids = [r[0] for r in risultati]
    assert ids == ["australia_orientale"]


def test_estrai_territori_posizioni():
    """Verifica indici dei token."""
    # "ho attaccato alaska da kamchatka"
    # token: 0=ho 1=attaccato 2=alaska 3=da 4=kamchatka
    risultati = estrai_territori_da_frase("ho attaccato alaska da kamchatka")
    assert risultati == [("alaska", 2, 3), ("kamchatka", 4, 5)]


def test_id_verso_territorio_completo():
    """Ogni id ha una entry nel reverse map."""
    for t in TERRITORI:
        assert t.id in ID_VERSO_TERRITORIO
        assert ID_VERSO_TERRITORIO[t.id] is t
