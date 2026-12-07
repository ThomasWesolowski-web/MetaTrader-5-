"""Rückblick: die SMC-Regeln Kerze für Kerze auf vergangenen M5-Kerzen durchspielen (keine Orders).

Gleiche Engine wie live (erkennung.py). Ergebnis: alle Setups (auch verworfene, mit Grund) und – für die
Zeitmaschine – je gefülltem Signal ein Trade: Einstieg am Limit, Ausstieg bei Ziel 1, Stop oder nach max_dauer_kerzen.
"""

from __future__ import annotations

from collections import Counter

import numpy as np
import pandas as pd

from .config import PUNKTE, SmcConfig
from .erkennung import Engine


def durchlauf(bars: pd.DataFrame, cfg: SmcConfig, spread_price: np.ndarray | None = None, start: int = 0,
              progress=None) -> tuple[list, list]:
    """bars: time (UTC), open, high, low, close, tick_volume, spread (Punkte). spread_price: Spread in Preis je Kerze.
    Gibt (setups, ereignisse) zurück; Setups vor 'start' (Einlaufzeit) werden nicht mitgezählt."""
    t = pd.DatetimeIndex(bars["time"])
    t_sec = (t.as_unit("ns").asi8 // 10**9).astype("int64")
    o, h, l_, c = (bars[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    v = bars["tick_volume"].to_numpy(float) if "tick_volume" in bars else np.zeros(len(bars))
    sp = spread_price if spread_price is not None else np.zeros(len(bars))
    eng = Engine(cfg)
    setups, events = {}, []
    n = len(bars)
    for i in range(n):
        for e in eng.update(int(t_sec[i]), float(o[i]), float(h[i]), float(l_[i]), float(c[i]), float(v[i]), float(sp[i])):
            if i < start:
                continue
            events.append((e["kind"], e["setup"].key, i))
            setups[e["setup"].key] = e["setup"]
        if progress and i % 5000 == 0:
            progress(i, n)
    return list(setups.values()), events


def trade_rows(setups: list, bars: pd.DataFrame) -> list[dict]:
    """Gefüllte und beendete Setups als Zeilen für tradingbot/zeitmaschine/handel._finish (Preisangaben je Einheit)."""
    t = pd.DatetimeIndex(bars["time"])
    ts = bars["time_server"].to_numpy("int64") if "time_server" in bars else (t.as_unit("ns").asi8 // 10**9)
    rows = []
    for s in setups:
        if s.status != "beendet" or s.fill_i is None:
            continue
        rows.append(dict(entry_time=t[s.fill_i], exit_time=t[s.exit_i], direction=s.d, setup="SMC",
                         entry=float(s.fill_px), stop=float(s.stop), risk=abs(s.fill_px - s.stop),
                         gross_px=s.d * (s.exit_px - s.fill_px), exit_px=float(s.exit_px),
                         entry_server=int(ts[s.fill_i]), exit_server=int(ts[s.exit_i]), exit_reason=s.grund))
    return rows


def zusammenfassung(setups: list, pflicht) -> list[str]:
    """Wie oft war welcher Punkt erfüllt, woran scheitern die Setups, wie enden die Signale?"""
    alle = [s for s in setups]
    out = [f"Kandidaten (Sweep + MSS + FVG): {len(alle)}"]
    if not alle:
        return out
    cnt = Counter()
    for s in alle:
        for k, (ok, _) in s.checklist.items():
            if ok:
                cnt[k] += 1
    out.append("  erfüllt: " + ", ".join(f"{PUNKTE[k]} {cnt[k]}" for k in PUNKTE if k != "gefuellt"))
    verw = Counter(s.grund for s in alle if s.status == "verworfen")
    for g, n in verw.most_common(6):
        out.append(f"  verworfen {n}x: {g}")
    bereit = [s for s in alle if s.status != "verworfen"]
    gef = [s for s in bereit if s.fill_i is not None]
    out.append(f"  bereit (alles außer Limit Filled): {len(bereit)}, davon gefüllt = SIGNAL: {len(gef)}")
    ende = Counter(s.grund for s in gef if s.status == "beendet")
    if ende:
        out.append("  Ausgang der Signale: " + ", ".join(f"{g} {n}" for g, n in ende.most_common()))
    return out
