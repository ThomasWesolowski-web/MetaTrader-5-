"""Live-Betrieb der SMC-Signale: liest abgeschlossene M5-Kerzen aus MT5 und meldet Signale. Sendet NIE Orders."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from .. import meldungen
from ..server_time import parse_scheme
from .config import SmcConfig
from .erkennung import Engine
from .meldung import text

WARMUP_BARS = 4000            # ca. 14 Handelstage M5 – genug für H4-FVGs und Vortagesniveaus


class SignalBot:
    def __init__(self, mt5, cfg: SmcConfig, data_root: str | Path, log=print):
        self.mt5 = mt5
        self.cfg = cfg
        self.dir = Path(data_root) / "smc"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.data_root = data_root
        self.log = log
        self.engine: Engine | None = None
        self.last_t: int | None = None
        self.point = 0.01
        self.scheme = parse_scheme(self._scheme_name())
        sent = self.dir / "gesendet.json"
        self.sent: list = json.loads(sent.read_text(encoding="utf-8")) if sent.exists() else []

    def _scheme_name(self) -> str:
        p = Path(self.data_root) / "specs.json"
        try:
            return (json.loads(p.read_text(encoding="utf-8")).get("time_scheme") or {}).get("scheme") or "ny_close"
        except (OSError, ValueError):
            return "ny_close"

    # ------------------------------------------------------------------ Kerzen
    def _rates(self, count: int):
        mt5 = self.mt5
        mt5.symbol_select(self.cfg.symbol, True)
        info = mt5.symbol_info(self.cfg.symbol)
        if info is None:
            raise RuntimeError(f"Symbol {self.cfg.symbol} gibt es in diesem MT5 nicht (smc.toml: symbol, z. B. XAUUSD.r)")
        self.point = float(info.point)
        r = mt5.copy_rates_from_pos(self.cfg.symbol, mt5.TIMEFRAME_M5, 1, count)   # ab 1 = nur abgeschlossene
        if r is None or len(r) == 0:
            raise RuntimeError(f"Keine M5-Kerzen für {self.cfg.symbol}: {mt5.last_error()}")
        utc = self.scheme.to_utc(np.asarray(r["time"], dtype="int64")).as_unit("ns").asi8 // 10**9
        return r, utc

    def _feed(self, r, utc, quiet: bool) -> list[dict]:
        out = []
        for k in range(len(r)):
            t = int(utc[k])
            if self.last_t is not None and t <= self.last_t:
                continue
            ev = self.engine.update(t, float(r["open"][k]), float(r["high"][k]), float(r["low"][k]),
                                    float(r["close"][k]), float(r["tick_volume"][k]),
                                    float(r["spread"][k]) * self.point)
            self.last_t = t
            if not quiet:
                out += ev
        return out

    def warmup(self) -> None:
        self.engine = Engine(self.cfg)
        self.last_t = None
        r, utc = self._rates(WARMUP_BARS)
        self._feed(r, utc, quiet=True)
        self.log(f"Einlauf: {len(r)} M5-Kerzen gelesen, letzte {self._fmt(self.last_t)}")
        s = self.engine.active
        if s is not None:                                     # beim Start schon laufendes Setup einmal melden
            kind = "bereit" if s.status == "wartend" else "signal"
            self._announce(kind, s)

    def tick(self) -> list[dict]:
        if self.engine is None:
            self.warmup()
            return []
        r, utc = self._rates(60)
        new = [int(x) for x in utc if self.last_t is None or int(x) > self.last_t]
        if len(new) >= 55:                                    # PC war aus / lange Pause: neu einlaufen
            self.warmup()
            return []
        ev = self._feed(r, utc, quiet=False)
        for e in ev:
            self._announce(e["kind"], e["setup"])
        return ev

    # ------------------------------------------------------------------ Meldungen
    def _announce(self, kind: str, s) -> None:
        key = f"{kind}:{s.key}"
        msg = text(kind, s, self.cfg)
        self._event(kind, s)
        if key in self.sent:
            return
        self.sent = (self.sent + [key])[-300:]
        (self.dir / "gesendet.json").write_text(json.dumps(self.sent), encoding="utf-8")
        self.log(msg + "\n")
        wanted = (kind == "signal" or (kind == "bereit" and self.cfg.melde_bereit)
                  or (kind in ("ende", "abgelaufen") and self.cfg.melde_ergebnis))
        if wanted and self.cfg.notify:
            meldungen.write(self.data_root, "smc", msg)

    def _event(self, kind: str, s) -> None:
        row = {"zeit": time.strftime("%Y-%m-%d %H:%M:%S"), "art": kind, "key": s.key, "richtung": s.side,
               "einstieg": s.entry, "stop": s.stop, "ziel1": s.ziel1, "grund": s.grund,
               "checkliste": {k: [v[0], v[1]] for k, v in s.checklist.items()}}
        with open(self.dir / "ereignisse.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    @staticmethod
    def _fmt(t):
        from .meldung import uhrzeit
        return uhrzeit(t)
