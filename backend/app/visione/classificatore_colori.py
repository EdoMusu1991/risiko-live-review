# ruff: noqa
# mypy: ignore-errors
# Copiato SENZA modifiche da risiko_webapp/classificatore_colori.py (servizio "risiko-scores"
# usato da risiko_dashboard per il riconoscimento carri) il 23/10/2026.
# Se lo migliori nella webapp, ricopialo qui: non modificarlo solo da una parte.

"""
classificatore_colori.py — v3
Classificazione colori adattiva via K-means su LAB.

CAMBIAMENTI v2 → v3:
- Rispetta `num_giocatori` come VERITÀ dichiarata dall'utente (non come limite).
  Se num_giocatori=4, usa esattamente k=3 cromatici (o 4 se non ci sono neri in foto).
- L'auto-detect è SOLO un fallback: se num_giocatori è esplicitamente passato,
  si usa quello. Si usa l'euristica solo se num_giocatori >= 6 (default, "non so").
- L'euristica fallback è silhouette score, non match_cost (che premiava k troppo piccoli).
"""

import itertools
import numpy as np
import cv2

COLORI_BGR = {
    "nero":   np.array([ 20,  20,  20], dtype=np.uint8),
    "rosso":  np.array([  0,   0, 200], dtype=np.uint8),
    "verde":  np.array([ 40, 140,  40], dtype=np.uint8),
    "blu":    np.array([120,  40,  15], dtype=np.uint8),  
    "viola":  np.array([160,  95, 150], dtype=np.uint8),   # misurato sui carri viola veri (prima era magenta e il viola finiva nel blu)
    "giallo": np.array([  0, 210, 220], dtype=np.uint8),
}

COLORI_CROMATICI = ["rosso", "verde", "blu", "viola", "giallo"]

# Un carro è "nero" solo se è sia scuro (L basso) sia grigio (cromaticità bassa).
# Un blu scuro ha L basso ma a/b spostati dal centro neutro (128,128).
# Il nero vero ha cromaticità vicina a (128,128).
SOGLIA_L_NERO = 70       # L massima per considerare un carro "scuro"
SOGLIA_CROMA_NERO = 15   # distanza massima da (128,128) in spazio ab per essere grigio

# Soglia: margine minimo tra distanza dal 1° cluster e dal 2°, relativo al 1°.
# 0.2 = cluster 2 almeno il 20% più lontano del cluster 1 → classificazione sicura.
# Alzando → più carri marcati "incerto". Abbassando → più carri marcati "sicuro".
MARGINE_MIN_SICURO = 0.2


def _is_nero(L: float, a: float, b: float) -> bool:
    """Nero vero = scuro E grigio. Un blu scuro (L basso ma a/b lontani da 128) NON è nero."""
    if L >= SOGLIA_L_NERO:
        return False
    cromaticità = ((a - 128) ** 2 + (b - 128) ** 2) ** 0.5
    return cromaticità < SOGLIA_CROMA_NERO


def _bgr_to_lab(bgr: np.ndarray) -> np.ndarray:
    arr = bgr.reshape(1, 1, 3).astype(np.uint8)
    lab = cv2.cvtColor(arr, cv2.COLOR_BGR2LAB)[0, 0]
    return lab.astype(np.float32)


COLORI_LAB = {nome: _bgr_to_lab(bgr) for nome, bgr in COLORI_BGR.items()}


def ritaglia_carro(img: np.ndarray, det: dict) -> np.ndarray:
    x, y = det["x"], det["y"]
    w, h = det["width"], det["height"]
    x1 = max(0, int(x - w / 2))
    y1 = max(0, int(y - h / 2))
    x2 = min(img.shape[1], int(x + w / 2))
    y2 = min(img.shape[0], int(y + h / 2))
    return img[y1:y2, x1:x2]


def estrai_colore_lab(patch: np.ndarray, frazione_centrale: float = 0.6) -> np.ndarray | None:
    """Valore LAB principale del carro: mediana sul 60% centrale del box."""
    if patch.size == 0 or min(patch.shape[:2]) < 4:
        return None
    h, w = patch.shape[:2]
    dx = int(w * (1 - frazione_centrale) / 2)
    dy = int(h * (1 - frazione_centrale) / 2)
    center = patch[dy:h - dy, dx:w - dx] if (h - 2 * dy > 0 and w - 2 * dx > 0) else patch
    lab = cv2.cvtColor(center, cv2.COLOR_BGR2LAB)
    return np.median(lab.reshape(-1, 3), axis=0).astype(np.float32)


def estrai_due_campioni_lab(patch: np.ndarray, frazione_centrale: float = 0.6):
    """
    Estrae DUE valori LAB indipendenti dallo stesso carro:
      - metà SUPERIORE del ritaglio 60% centrale
      - metà INFERIORE del ritaglio 60% centrale

    Questo serve come validazione: se i due campioni finiscono nello stesso
    cluster colore, la classificazione è SICURA. Se finiscono in cluster
    diversi (es. metà in luce, metà in ombra), il carro è INCERTO.

    Ritorna (lab_sopra, lab_sotto) o (None, None) se patch troppo piccola.
    """
    if patch.size == 0 or min(patch.shape[:2]) < 6:
        return None, None
    h, w = patch.shape[:2]
    dx = int(w * (1 - frazione_centrale) / 2)
    dy = int(h * (1 - frazione_centrale) / 2)
    y1, y2 = dy, h - dy
    x1, x2 = dx, w - dx
    if y2 - y1 < 4 or x2 - x1 < 4:
        return None, None
    center = patch[y1:y2, x1:x2]
    h_c = center.shape[0]
    mid = h_c // 2
    if mid < 2 or (h_c - mid) < 2:
        return None, None
    sopra = center[:mid, :]
    sotto = center[mid:, :]
    lab_sopra = cv2.cvtColor(sopra, cv2.COLOR_BGR2LAB)
    lab_sotto = cv2.cvtColor(sotto, cv2.COLOR_BGR2LAB)
    med_sopra = np.median(lab_sopra.reshape(-1, 3), axis=0).astype(np.float32)
    med_sotto = np.median(lab_sotto.reshape(-1, 3), axis=0).astype(np.float32)
    return med_sopra, med_sotto


def _kmeans_2d(punti: np.ndarray, k: int, n_iter: int = 30):
    if len(punti) <= k:
        labels = np.arange(len(punti))
        return labels, punti.copy(), 0.0
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, n_iter, 1.0)
    compactness, labels, centers = cv2.kmeans(
        punti.astype(np.float32), k, None, criteria, 10, cv2.KMEANS_PP_CENTERS
    )
    return labels.flatten(), centers, float(compactness)


def _assegna_cluster_a_colori(centers_ab: np.ndarray,
                              colori_disponibili: list[str]):
    """Matching 1-a-1 cluster → colore Risiko, costo minimo."""
    k = len(centers_ab)
    refs_ab = np.array([COLORI_LAB[c][1:3] for c in colori_disponibili], dtype=np.float32)
    D = np.linalg.norm(centers_ab[:, None, :] - refs_ab[None, :, :], axis=2)

    if k > len(colori_disponibili):
        assegnazione: dict[int, str] = {}
        usati: set[int] = set()
        costo_tot = 0.0
        for ci in np.argsort(D.min(axis=1)):
            for idx in np.argsort(D[ci]):
                if int(idx) not in usati:
                    assegnazione[int(ci)] = colori_disponibili[int(idx)]
                    costo_tot += float(D[ci, idx])
                    usati.add(int(idx))
                    break
        return assegnazione, costo_tot

    migliore_perm = None
    costo_min = float("inf")
    for perm in itertools.permutations(range(len(colori_disponibili)), k):
        costo = sum(D[ci, perm[ci]] for ci in range(k))
        if costo < costo_min:
            costo_min = costo
            migliore_perm = perm
    return ({ci: colori_disponibili[migliore_perm[ci]] for ci in range(k)}, float(costo_min))


def _silhouette(punti_ab: np.ndarray, labels: np.ndarray, k: int) -> float:
    """
    Silhouette score medio. +1 = cluster compatti e ben separati, 0 = overlap, -1 = pessimo.
    Versione semplificata (media su punti, non pesata).
    """
    if k <= 1 or len(punti_ab) <= k:
        return 0.0
    sil = []
    for i in range(len(punti_ab)):
        own = labels[i]
        own_points = punti_ab[labels == own]
        if len(own_points) <= 1:
            sil.append(0.0)
            continue
        a = np.mean(np.linalg.norm(own_points - punti_ab[i], axis=1))
        b_vals = []
        for other in range(k):
            if other == own:
                continue
            other_points = punti_ab[labels == other]
            if len(other_points) == 0:
                continue
            b_vals.append(np.mean(np.linalg.norm(other_points - punti_ab[i], axis=1)))
        if not b_vals:
            sil.append(0.0)
            continue
        b = min(b_vals)
        sil.append((b - a) / max(a, b))
    return float(np.mean(sil))


def _auto_detect_k(punti_ab: np.ndarray, k_max: int, log) -> int:
    return _auto_detect_k_clamped(punti_ab, 2, k_max, log)


def _auto_detect_k_clamped(punti_ab: np.ndarray, k_min: int, k_max: int, log) -> int:
    """
    Fallback usato quando num_giocatori non è specificato.
    Prova k da k_min a k_max, sceglie quello con silhouette massima.
    """
    if len(punti_ab) < 4:
        return k_min
    k_max = min(k_max, len(punti_ab) - 1, len(COLORI_CROMATICI))
    k_min = min(k_min, k_max)

    def _log(m):
        if log is not None:
            log.info(m)

    risultati = []
    for k in range(k_min, k_max + 1):
        labels, centers, compact = _kmeans_2d(punti_ab, k)
        sil = _silhouette(punti_ab, labels, k)
        match_cost = _assegna_cluster_a_colori(centers, COLORI_CROMATICI)[1]
        risultati.append((k, sil, match_cost, compact))
        _log(f"    k={k}: silhouette={sil:+.3f}  match_cost={match_cost:6.1f}  compact={compact:.0f}")

    if not risultati:
        return k_min
    # Silhouette max = cluster meglio separati
    k_best = max(risultati, key=lambda r: r[1])[0]
    _log(f"    → k auto-detected (silhouette max): {k_best}")
    return k_best


def calcola_qualita_foto(
    classificazioni: dict,
    dets: list,
    img: np.ndarray,
    colori_attivi: list | None = None,
    num_conflitti_core: int = 0,
    log=None,
) -> dict:
    """
    Calcola un indice di qualità della foto basato su segnali del clustering colori.
    Ritorna un dict con:
      - livello: "ok" | "attenzione" | "critico"
      - problemi: lista di stringhe umane da mostrare all'utente
      - metriche: dict interno con i valori numerici (per debug/log)

    Segnali usati:
      A) dist_media_cluster_da_ideale: quanto i centri K-means sono lontani
         dai colori LAB "puri" di riferimento. Alto = luce altera i colori.
      B) dist_minima_tra_cluster: distanza minima tra due centri cluster.
         Bassa = cluster sovrapposti, classificazione ambigua.
      C) percent_incerti: frazione di carri marcati "INCERTO" dal K-means.
         Alta = molti carri vicino ai confini tra cluster.
      D) num_conflitti_core: territori con carri di colori diversi nel core
         (passato dall'esterno perché dipende dai poligoni territori).
    """
    def _log(msg):
        if log is not None:
            log.info(msg)

    metriche = {}
    problemi = []
    segnali_warning = 0

    # --- A) distanza media cluster da ideale ---
    # Ricostruisco i centri dai carri stessi: media dei LAB per ogni colore assegnato
    colore_a_punti = {}
    for idx, (colore, sicuro) in classificazioni.items():
        if idx >= len(dets):
            continue
        det = dets[idx]
        patch = ritaglia_carro(img, det)
        lab = estrai_colore_lab(patch)
        if lab is None:
            continue
        colore_a_punti.setdefault(colore, []).append(lab[1:3])

    dist_da_ideale = []
    centri_reali = {}
    for colore, punti in colore_a_punti.items():
        if len(punti) < 2:
            continue
        arr = np.array(punti, dtype=np.float32)
        centro = arr.mean(axis=0)
        centri_reali[colore] = centro
        if colore == "nero":
            ideale = np.array([128.0, 128.0])
        elif colore in COLORI_LAB:
            ideale = COLORI_LAB[colore][1:3]
        else:
            continue
        dist_da_ideale.append(np.linalg.norm(centro - ideale))

    if dist_da_ideale:
        dist_media = float(np.mean(dist_da_ideale))
        metriche["dist_media_cluster_da_ideale"] = round(dist_media, 1)
        if dist_media > 35:
            problemi.append(
                f"La luce sta alterando molto i colori (distanza media dai colori ideali: {dist_media:.0f}, dovrebbe essere sotto 25). "
                f"Il sistema fatica a riconoscere i giocatori."
            )
            segnali_warning += 2  # segnale forte
        elif dist_media > 25:
            problemi.append(
                f"La luce non è ottimale: i colori rilevati sono parecchio diversi dai colori puri (distanza media: {dist_media:.0f})."
            )
            segnali_warning += 1

    # --- B) distanza minima tra centri cluster ---
    if len(centri_reali) >= 2:
        colori_list = list(centri_reali.keys())
        centri_arr = np.array([centri_reali[c] for c in colori_list])
        min_dist = float("inf")
        coppia_vicina = None
        for i in range(len(colori_list)):
            for j in range(i + 1, len(colori_list)):
                d = float(np.linalg.norm(centri_arr[i] - centri_arr[j]))
                if d < min_dist:
                    min_dist = d
                    coppia_vicina = (colori_list[i], colori_list[j])
        metriche["dist_minima_tra_cluster"] = round(min_dist, 1)
        metriche["coppia_cluster_piu_vicina"] = list(coppia_vicina) if coppia_vicina else None
        if min_dist < 40 and coppia_vicina:
            problemi.append(
                f"I colori {coppia_vicina[0]} e {coppia_vicina[1]} sono quasi indistinguibili in questa foto (distanza tra cluster: {min_dist:.0f})."
            )
            segnali_warning += 1

    # --- C) percentuale carri incerti ---
    if classificazioni:
        tot = len(classificazioni)
        incerti = sum(1 for _, sicuro in classificazioni.values() if not sicuro)
        pct = incerti / tot
        metriche["percent_incerti"] = round(pct * 100, 1)
        metriche["carri_incerti"] = incerti
        metriche["carri_totali"] = tot
        if pct > 0.20:
            problemi.append(
                f"{incerti} carri su {tot} ({pct*100:.0f}%) sono stati classificati con poca sicurezza."
            )
            segnali_warning += 1
        elif pct > 0.12:
            segnali_warning += 0  # solo nota, non ancora un problema

    # --- D) conflitti nei core (passati dall'esterno) ---
    metriche["conflitti_core"] = num_conflitti_core
    if num_conflitti_core >= 4:
        problemi.append(
            f"{num_conflitti_core} territori hanno carri di colori diversi nello stesso core: possibile confusione nella classificazione."
        )
        segnali_warning += 1

    # --- Aggregazione finale ---
    if segnali_warning >= 3:
        livello = "critico"
    elif segnali_warning >= 1:
        livello = "attenzione"
    else:
        livello = "ok"

    _log(f"\n  QUALITÀ FOTO: livello={livello.upper()}, segnali={segnali_warning}")
    for k, v in metriche.items():
        _log(f"    {k}: {v}")
    for p in problemi:
        _log(f"    ⚠ {p}")

    return {"livello": livello, "problemi": problemi, "metriche": metriche}


def _valida_sopra_sotto(lab_sopra, lab_sotto, centers):
    """
    Data la coppia (sopra, sotto) di campioni LAB di un carro e la lista dei
    centri cluster, ritorna True se entrambi i campioni finiscono nello stesso
    cluster. Se True → la classificazione del carro è coerente/robusta.
    Se False → il carro è ambiguo (colore diverso tra metà alta e bassa),
    segnale che la luce ha alterato i pixel e va marcato INCERTO.
    """
    if lab_sopra is None or lab_sotto is None:
        return True  # senza dati di validazione, non posso bocciare
    ab_sopra = np.array([lab_sopra[1], lab_sopra[2]], dtype=np.float32)
    ab_sotto = np.array([lab_sotto[1], lab_sotto[2]], dtype=np.float32)
    dist_sopra = np.linalg.norm(centers - ab_sopra, axis=1)
    dist_sotto = np.linalg.norm(centers - ab_sotto, axis=1)
    return int(np.argmin(dist_sopra)) == int(np.argmin(dist_sotto))


def classifica_carri_kmeans(
    dets: list,
    img: np.ndarray,
    num_giocatori: int = 6,
    colori_attivi: list | None = None,
    log=None,
) -> dict:
    """
    Classifica i carri in base ai colori in partita.

    Args:
        num_giocatori: Usato solo se colori_attivi non è fornito.
        colori_attivi: Lista autoritativa dei colori in partita.
                       Se contiene "nero", il nero è trattato come cluster
                       K-means a sé con k = num_cromatici + 1, e poi l'etichetta
                       "nero" viene assegnata al cluster con a/b più vicino al
                       centro neutro (128, 128). Questo evita di fidarsi di una
                       soglia L rigida: i neri vengono distinti dai blu scuri
                       in base alla loro cromaticità relativa agli altri cluster.
    """
    def _log(msg):
        if log is not None:
            log.info(msg)

    if not dets:
        return {}

    campioni = []
    # Dizionario idx→(lab_sopra, lab_sotto) usato per la validazione finale
    validazioni = {}
    for i, det in enumerate(dets):
        patch = ritaglia_carro(img, det)
        lab = estrai_colore_lab(patch)
        if lab is not None:
            campioni.append((i, float(lab[0]), float(lab[1]), float(lab[2])))
            lab_sopra, lab_sotto = estrai_due_campioni_lab(patch)
            if lab_sopra is not None and lab_sotto is not None:
                validazioni[i] = (lab_sopra, lab_sotto)

    if not campioni:
        return {}

    _log(f"\n  K-MEANS ADATTIVO v7: {len(campioni)} campioni + {len(validazioni)} validazioni sopra/sotto")
    if colori_attivi:
        _log(f"  Colori attivi (da UI): {colori_attivi}")
    else:
        _log(f"  num_giocatori dichiarati={num_giocatori} (nessuna lista colori)")

    if colori_attivi is not None:
        nero_in_lista = "nero" in colori_attivi
        colori_cromatici_attivi = [c for c in colori_attivi if c != "nero"]
        if not colori_cromatici_attivi:
            colori_cromatici_attivi = COLORI_CROMATICI
    else:
        nero_in_lista = None
        colori_cromatici_attivi = COLORI_CROMATICI

    # ── STRATEGIA NERO ────────────────────────────────────────────────────
    # ── STRATEGIA UNIFICATA v6 ─────────────────────────────────────────────
    # Faccio K-means su TUTTI i carri con k = num_giocatori (o quanti ne dichiara
    # la lista colori). Poi guardo quale cluster è più vicino al centro neutro
    # (128,128):
    # - Se è molto vicino (dist < SOGLIA_NERO_AUTO) → è il cluster "nero"
    # - Altrimenti → non c'è nero, tutti i cluster sono cromatici
    # Questo evita di fidarsi di soglie L/cromaticità rigide per filtrare
    # i neri prima del K-means.

    SOGLIA_NERO_AUTO = 35  # distanza massima dal neutro per considerare "nero"

    risultato = {}
    tutti_punti_ab = np.array([[c[2], c[3]] for c in campioni], dtype=np.float32)

    # Determino k totale (num cluster) e se "nero" è forzatamente in lista
    if colori_attivi is not None:
        k_tot = len(colori_attivi)  # lista autoritativa (4-5 colori)
        nero_forzato = nero_in_lista
        nero_forzatamente_assente = not nero_in_lista
    elif 3 <= num_giocatori <= 5:
        k_tot = num_giocatori
        nero_forzato = False
        nero_forzatamente_assente = False
    else:
        k_tot = None  # auto-detect fallback
        nero_forzato = False
        nero_forzatamente_assente = False

    if k_tot is not None and k_tot >= 2:
        k_tot = min(k_tot, len(campioni))
        _log(f"  K-means su TUTTI i {len(campioni)} carri con k={k_tot}")

        labels, centers, _ = _kmeans_2d(tutti_punti_ab, k_tot)
        for ci, (a, b) in enumerate(centers):
            n_c = int((labels == ci).sum())
            dist_neutro = ((a - 128) ** 2 + (b - 128) ** 2) ** 0.5
            _log(f"    Cluster {ci}: centro=(a={a:.1f}, b={b:.1f}) "
                 f"carri={n_c}  dist_da_neutro={dist_neutro:.1f}")

        # Distanze dal neutro
        dist_da_neutro = np.linalg.norm(centers - np.array([128.0, 128.0]), axis=1)
        idx_candidato_nero = int(np.argmin(dist_da_neutro))
        dist_candidato = float(dist_da_neutro[idx_candidato_nero])

        # Decido se il cluster più vicino al neutro è davvero "nero"
        if nero_forzatamente_assente:
            c_e_nero = False
            _log(f"  Nero NON è tra i colori attivi dichiarati → nessun cluster nero")
        elif nero_forzato:
            c_e_nero = True
            _log(f"  Nero è dichiarato in lista → Cluster {idx_candidato_nero} "
                 f"etichettato NERO (dist={dist_candidato:.1f})")
        else:
            # Flusso A: auto-rilevo se il cluster più vicino al neutro è nero
            c_e_nero = dist_candidato < SOGLIA_NERO_AUTO
            _log(f"  Cluster più vicino al neutro: {idx_candidato_nero} "
                 f"(dist={dist_candidato:.1f}, soglia={SOGLIA_NERO_AUTO}) → "
                 f"{'NERO rilevato automaticamente' if c_e_nero else 'nessun nero in gioco'}")

        # Costruisco cluster_a_colore
        if c_e_nero:
            altri_idx = [ci for ci in range(k_tot) if ci != idx_candidato_nero]
            altri_centers = centers[altri_idx]
            cluster_a_colore_parz, _ = _assegna_cluster_a_colori(
                altri_centers, colori_cromatici_attivi
            )
            cluster_a_colore = {idx_candidato_nero: "nero"}
            for pos_in_altri, original_ci in enumerate(altri_idx):
                cluster_a_colore[original_ci] = cluster_a_colore_parz[pos_in_altri]
        else:
            cluster_a_colore, _ = _assegna_cluster_a_colori(
                centers, colori_cromatici_attivi
            )

        for ci, col in cluster_a_colore.items():
            if col == "nero":
                refs_ab = np.array([128.0, 128.0])
            else:
                refs_ab = COLORI_LAB[col][1:3]
            dist = np.linalg.norm(centers[ci] - refs_ab)
            _log(f"    Cluster {ci} → {col.upper()}  (distanza dall'ideale: {dist:.1f})")

        # Pre-calcolo per il controllo outlier: per ogni cluster, distanza media
        # e std dei suoi carri dal centro. Un carro che dista molto dalla media
        # del proprio cluster è un outlier → sospetto anche se il K-means era
        # confidente sull'assegnazione.
        dist_per_cluster = {ci: [] for ci in range(len(centers))}
        for (idx, _, a, b), lbl in zip(campioni, labels):
            d = float(np.linalg.norm(centers[int(lbl)] - np.array([a, b])))
            dist_per_cluster[int(lbl)].append(d)
        soglia_outlier = {}
        for ci, lista in dist_per_cluster.items():
            if len(lista) < 3:
                soglia_outlier[ci] = float("inf")  # troppo pochi dati per valutare
                continue
            arr = np.array(lista)
            soglia_outlier[ci] = float(arr.mean() + 2.0 * arr.std())
        for ci, s in soglia_outlier.items():
            col = cluster_a_colore.get(ci, "?")
            if s != float("inf"):
                _log(f"    Soglia outlier cluster {ci} ({col.upper()}): {s:.1f}")

        # Pre-calcolo: se nero E verde sono entrambi in gioco, identifico i loro
        # cluster e la "zona di confine" tra i due centri. Un carro che cade
        # nella zona grigia tra nero e verde (entro un margine dal punto medio)
        # è sistematicamente ambiguo → lo marco INCERTO a prescindere dal
        # margine K-means, perché è il caso d'errore più frequente nel Risiko
        # (verde scuro in ombra letto come nero o viceversa).
        cluster_nero_id = None
        cluster_verde_id = None
        for ci, col in cluster_a_colore.items():
            if col == "nero":
                cluster_nero_id = ci
            elif col == "verde":
                cluster_verde_id = ci

        zona_confine_nv = None
        if cluster_nero_id is not None and cluster_verde_id is not None:
            centro_nero = centers[cluster_nero_id]
            centro_verde = centers[cluster_verde_id]
            punto_medio = (centro_nero + centro_verde) / 2.0
            dist_centri = float(np.linalg.norm(centro_verde - centro_nero))
            # La "zona grigia" è un cerchio attorno al punto medio con raggio
            # pari al 25% della distanza tra i due centri. Chi cade dentro è
            # ambiguo.
            raggio_ambiguo = 0.25 * dist_centri
            zona_confine_nv = (punto_medio, raggio_ambiguo)
            _log(f"    Zona ambigua nero↔verde: punto_medio=({punto_medio[0]:.1f},{punto_medio[1]:.1f}), raggio={raggio_ambiguo:.1f}")

        # Propagazione con quadrupla verifica: margine K-means + sopra/sotto + outlier + zona nero/verde
        n_bocciati_validazione = 0
        n_bocciati_outlier = 0
        n_bocciati_zona_nv = 0
        for (idx, _, a, b), lbl in zip(campioni, labels):
            colore = cluster_a_colore[int(lbl)]
            dists = np.linalg.norm(centers - np.array([a, b], dtype=np.float32), axis=1)
            ordered = np.sort(dists)
            margine = (ordered[1] - ordered[0]) / (ordered[0] + 1e-6) if len(ordered) > 1 else 10.0
            sicuro_margine = margine > MARGINE_MIN_SICURO
            # Controllo 2: i due campioni sopra/sotto finiscono nello stesso cluster?
            lab_so, lab_su = validazioni.get(idx, (None, None))
            coerente_sopra_sotto = _valida_sopra_sotto(lab_so, lab_su, centers)
            if not coerente_sopra_sotto:
                n_bocciati_validazione += 1
            # Controllo 3: il carro è un outlier del suo cluster?
            dist_dal_centro = float(dists[int(lbl)])
            non_outlier = dist_dal_centro <= soglia_outlier[int(lbl)]
            if not non_outlier:
                n_bocciati_outlier += 1
            # Controllo 4: se il carro è stato assegnato a nero o verde, e cade
            # nella "zona grigia" tra i due centri, è strutturalmente ambiguo.
            fuori_zona_nv = True
            if zona_confine_nv is not None and colore in ("nero", "verde"):
                punto_medio, raggio = zona_confine_nv
                dist_dal_medio = float(np.linalg.norm(np.array([a, b]) - punto_medio))
                if dist_dal_medio < raggio:
                    fuori_zona_nv = False
                    n_bocciati_zona_nv += 1
            # Un carro è SICURO solo se passa TUTTI E QUATTRO i controlli
            sicuro = sicuro_margine and coerente_sopra_sotto and non_outlier and fuori_zona_nv
            risultato[idx] = (colore, sicuro)
        if n_bocciati_validazione > 0:
            _log(f"  Validazione sopra/sotto: {n_bocciati_validazione} carri marcati INCERTO")
        if n_bocciati_outlier > 0:
            _log(f"  Validazione outlier cluster: {n_bocciati_outlier} carri lontani dalla media del loro cluster → INCERTO")
        if n_bocciati_zona_nv > 0:
            _log(f"  Zona ambigua nero↔verde: {n_bocciati_zona_nv} carri nella zona grigia → INCERTO (richiede conferma)")


        # ── STEP "PIÙ CURA" ─────────────────────────────────────────────────
        # Se l'utente ha dichiarato un colore ma K-means gli ha dato zero o
        # pochissimi carri (< 2), il sistema potrebbe aver ridistribuito quei
        # carri su cluster vicini. Recupero quelli classificati "INCERTO" che
        # sono più vicini al LAB ideale del colore sotto-rappresentato.
        if colori_attivi is not None:
            colori_assegnati = list(cluster_a_colore.values())
            conteggio_per_colore = {}
            for c in colori_assegnati:
                conteggio_per_colore[c] = sum(1 for _, (col, _) in risultato.items() if col == c)

            for colore in colori_attivi:
                if colore not in colori_assegnati:
                    continue  # non ha proprio un cluster, skip
                if conteggio_per_colore[colore] >= 2:
                    continue  # ne ha abbastanza

                # Colore sotto-rappresentato: cerco tra gli INCERTI
                ideale = (np.array([128.0, 128.0]) if colore == "nero"
                          else COLORI_LAB[colore][1:3])
                candidati_riassegnabili = []
                for i, (col_ass, sicuro) in risultato.items():
                    if sicuro or col_ass == colore:
                        continue
                    campione = next((c for c in campioni if c[0] == i), None)
                    if campione is None:
                        continue
                    _, _, a, b = campione
                    dist_al_colore = np.linalg.norm(np.array([a, b]) - ideale)
                    cluster_center = centers[[k for k,v in cluster_a_colore.items() if v==col_ass][0]]
                    dist_al_cluster = np.linalg.norm(np.array([a, b]) - cluster_center)
                    # Riassegno solo se il colore ideale è chiaramente più vicino
                    if dist_al_colore < dist_al_cluster * 0.9:
                        candidati_riassegnabili.append((i, dist_al_colore, col_ass))

                if candidati_riassegnabili:
                    candidati_riassegnabili.sort(key=lambda x: x[1])
                    _log(f"  ↗ Più cura per {colore.upper()}: recupero "
                         f"{len(candidati_riassegnabili)} carro/i dagli INCERTI")
                    for i, dist, col_prec in candidati_riassegnabili:
                        _log(f"     carro #{i} da {col_prec.upper()}→{colore.upper()} (dist_colore={dist:.1f})")
                        risultato[i] = (colore, False)  # sicuro=False, è un recupero

        return risultato

    # ── RAMO FALLBACK LEGACY (num_giocatori fuori range e niente lista) ──
    # Usa la vecchia euristica con soglia L+cromaticità. Percorso eseguito
    # solo se num_giocatori è fuori [4,5] (praticamente mai nel flusso normale).
    neri = [c for c in campioni if _is_nero(c[1], c[2], c[3])]
    cromatici = [c for c in campioni if not _is_nero(c[1], c[2], c[3])]
    _log(f"  Rilevati da soglia L+cromaticità: Neri: {len(neri)}   Cromatici: {len(cromatici)}")

    if colori_attivi is not None:
        # nero NON in lista → i neri rilevati sono falsi positivi, riassegnali
        nero_e_giocatore = False
        if len(neri) > 0:
            _log(f"  → {len(neri)} carri 'neri' riassegnati ai cromatici "
                 f"(nero NON è tra i giocatori attivi)")
            cromatici = cromatici + neri
    else:
        # Legacy: euristica su numero neri
        SOGLIA_NERI_GIOCATORE = 3
        nero_e_giocatore = len(neri) >= SOGLIA_NERI_GIOCATORE
        if nero_e_giocatore:
            for idx, L, _, _ in neri:
                margine = (SOGLIA_L_NERO - L) / SOGLIA_L_NERO
                risultato[idx] = ("nero", margine > 0.25)
        else:
            if len(neri) > 0:
                _log(f"  (solo {len(neri)} neri < {SOGLIA_NERI_GIOCATORE}: riassegnati)")
            cromatici = cromatici + neri

    if not cromatici:
        return risultato

    punti_ab = np.array([[c[2], c[3]] for c in cromatici], dtype=np.float32)

    # Scelta K cromatici.
    # Nel Risiko classico i giocatori sono sempre tra 4 e 5.
    # Quindi il numero di cluster CROMATICI è sempre tra 3 e 5:
    #   - 4 giocatori senza nero → 4 cromatici
    #   - 4 giocatori con nero   → 3 cromatici
    #   - 5 giocatori senza nero → 5 cromatici
    #   - 5 giocatori con nero   → 4 cromatici
    K_MIN, K_MAX = 3, 5
    if colori_attivi is not None:
        k_crom = len(colori_cromatici_attivi)
    elif 3 <= num_giocatori <= 5:
        neri_presenti = 1 if nero_e_giocatore else 0
        k_crom = num_giocatori - neri_presenti
    else:
        # Auto-detect nel range permesso
        k_max = min(K_MAX, len(cromatici), len(COLORI_CROMATICI))
        k_min_auto = min(K_MIN, k_max)
        _log(f"  Auto-detect k cromatici nel range [{k_min_auto}..{k_max}]:")
        k_crom = _auto_detect_k_clamped(punti_ab, k_min_auto, k_max, log)
    k_crom = max(K_MIN, min(k_crom, K_MAX, len(cromatici), len(colori_cromatici_attivi) or len(COLORI_CROMATICI)))
    _log(f"  K cromatici scelto = {k_crom}")

    labels, centers, _ = _kmeans_2d(punti_ab, k_crom)
    _log(f"  K-means finale con k={k_crom}:")
    for ci, (a, b) in enumerate(centers):
        n_c = int((labels == ci).sum())
        _log(f"    Cluster {ci}: centro=(a={a:.1f}, b={b:.1f})  carri={n_c}")

    cluster_a_colore, _ = _assegna_cluster_a_colori(centers, colori_cromatici_attivi)
    for ci, col in cluster_a_colore.items():
        refs_ab = COLORI_LAB[col][1:3]
        dist = np.linalg.norm(centers[ci] - refs_ab)
        _log(f"    Cluster {ci} → {col.upper()}  (distanza dal colore ideale: {dist:.1f})")

    # Soglia outlier per cluster (ramo legacy)
    dist_per_cluster = {ci: [] for ci in range(len(centers))}
    for (idx, _, a, b), lbl in zip(cromatici, labels):
        d = float(np.linalg.norm(centers[int(lbl)] - np.array([a, b])))
        dist_per_cluster[int(lbl)].append(d)
    soglia_outlier = {}
    for ci, lista in dist_per_cluster.items():
        if len(lista) < 3:
            soglia_outlier[ci] = float("inf")
        else:
            arr = np.array(lista)
            soglia_outlier[ci] = float(arr.mean() + 2.0 * arr.std())

    n_bocciati_validazione = 0
    n_bocciati_outlier = 0
    for (idx, _, a, b), lbl in zip(cromatici, labels):
        colore = cluster_a_colore[int(lbl)]
        dists = np.linalg.norm(centers - np.array([a, b], dtype=np.float32), axis=1)
        ordered = np.sort(dists)
        margine = (ordered[1] - ordered[0]) / (ordered[0] + 1e-6) if len(ordered) > 1 else 10.0
        sicuro_margine = margine > MARGINE_MIN_SICURO
        lab_so, lab_su = validazioni.get(idx, (None, None))
        coerente_sopra_sotto = _valida_sopra_sotto(lab_so, lab_su, centers)
        if not coerente_sopra_sotto:
            n_bocciati_validazione += 1
        dist_dal_centro = float(dists[int(lbl)])
        non_outlier = dist_dal_centro <= soglia_outlier[int(lbl)]
        if not non_outlier:
            n_bocciati_outlier += 1
        sicuro = sicuro_margine and coerente_sopra_sotto and non_outlier
        risultato[idx] = (colore, sicuro)
    if n_bocciati_validazione > 0:
        _log(f"  Validazione sopra/sotto (ramo legacy): {n_bocciati_validazione} carri INCERTO")
    if n_bocciati_outlier > 0:
        _log(f"  Validazione outlier (ramo legacy): {n_bocciati_outlier} carri INCERTO")

    return risultato