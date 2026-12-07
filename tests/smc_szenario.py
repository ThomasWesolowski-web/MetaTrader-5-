"""Künstlicher Gold-Verlauf für die Tests der SMC-Signale: Sweep über das Asien-/London-Hoch im Macro-Fenster
(8:50-9:10 New York), MSS nach unten mit hohem Volumen, erste Bear-FVG, Rücklauf ins Limit, Abverkauf zum Ziel."""

import math

import pandas as pd

START = pd.Timestamp("2026-01-12 12:00", tz="UTC")      # Montag; New York = UTC-5


def bars(retrace: bool = True, crash: bool = True, macro: bool = True) -> pd.DataFrame:
    rows = []
    t = START
    p = 2600.0

    def add(o, h, l_, c, v=100):
        nonlocal t
        rows.append((t, o, h, l_, c, v, 20))
        t += pd.Timedelta(minutes=5)

    k = 0
    # Montag: ruhig, um 15 Uhr UTC ein Tief bei 2588 (wird zum Vortagestief), dann Seitwärts bis Dienstag
    sweep_at = pd.Timestamp("2026-01-13 13:45" if macro else "2026-01-13 17:30", tz="UTC")
    while t < sweep_at:
        if pd.Timestamp("2026-01-12 15:00", tz="UTC") <= t < pd.Timestamp("2026-01-12 16:00", tz="UTC"):
            m = (t - pd.Timestamp("2026-01-12 15:00", tz="UTC")).seconds / 3600
            c = 2600 - 12 * math.sin(math.pi * m)
            add(p, max(p, c) + 0.3, min(p, c) - 0.3, c)
            p = c
            continue
        c = 2600 + 0.8 * math.sin(k / 3)
        k += 1
        add(p, max(p, c) + 0.3, min(p, c) - 0.3, c)
        p = c
    # Sweep: über das Hoch (~2601.1) hinaus, Schluss wieder darunter
    add(p, 2601.6, p - 0.2, 2601.4)
    add(2601.4, 2603.0, 2601.2, 2602.6)
    add(2602.6, 2603.2, 2600.4, 2600.6)                  # Spitze 2603.2, Schluss unter dem Niveau
    # Verdrängung nach unten mit Volumen: Kerze 1 (Tief 2599.8), Kerze 2, Kerze 3 (Hoch 2597.4) -> Bear-FVG
    add(2600.6, 2600.8, 2599.8, 2600.0, 120)
    add(2600.0, 2600.5, 2595.0, 2595.4, 450)
    add(2595.4, 2597.4, 2594.6, 2595.0, 300)
    add(2595.0, 2595.6, 2594.2, 2594.6, 150)
    if retrace:
        add(2594.6, 2597.0, 2594.4, 2596.8)
        add(2596.8, 2599.0, 2596.5, 2598.2)              # läuft in die FVG (Mitte ~2598.6) und darüber
        add(2598.2, 2598.4, 2596.0, 2596.2)
    if crash:
        for c in (2594, 2592, 2590, 2588, 2585, 2583):
            add(p := rows[-1][4], max(p, c) + 0.3, min(p, c) - 0.3, c)
    for _ in range(30):
        c = rows[-1][4]
        add(c, c + 0.3, c - 0.3, c)
    return pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "tick_volume", "spread"])
