"""Erkennung der SMC-Signale: Kerze für Kerze auf M5, nur abgeschlossene Kerzen, keine Orders.

Eigene Umsetzung allgemeiner ICT/SMC-Begriffe (keine Kopie eines fremden Indikators). Ablauf für einen VERKAUF
(Kauf spiegelbildlich):

1 Liquidity Sweep    Eine M5-Kerze sticht über ein Liquiditätsniveau (Vortageshoch, Asien-/London-Hoch, nicht
                     abgeholtes H1-Hoch) und binnen sweep_rueckkehr_kerzen schließt eine Kerze wieder darunter.
2 HTF PDA Delivery   Die Spitze des Sweeps läuft in eine offene Bear-FVG auf H1 oder H4 (htf_zeitrahmen), die schon
                     vor dem Sweep bestand – der Kurs wurde in ein Angebotsgebiet des höheren Zeitrahmens geliefert.
   MSS               Binnen mss_max_kerzen schließt eine Kerze unter dem letzten M5-Tief vor der Spitze
                     (Market Structure Shift).
3 First Presented FVG Die erste Bear-FVG (Lücke zwischen Kerze 1 und 3) im Abverkauf von der Spitze bis kurz nach
                     dem MSS, mindestens min_fvg_atr x ATR hoch und seitdem noch nicht bis zum Einstieg angelaufen.
4 Macro Window       Sweep oder MSS liegen in einem ICT-Macro-Fenster (New-Yorker Zeit, macro_fenster).
6 Volume Influx      Höchstes Tick-Volumen im Abverkauf >= volumen_faktor x Schnitt der Kerzen vor dem Sweep.
7 Limit Entry        Limit in der FVG (einstieg_im_fvg, 0.5 = Mitte), Stop stop_puffer_atr über der Sweep-Spitze,
                     Abstand zwischen min_stop_atr und max_stop_atr.
8 Clear Targets      Unter dem Einstieg liegt ein Ziel mit mindestens min_crv: offene FVG auf M15/M30 ("15M FVG",
                     "30M FVG"), nicht abgeholtes M5-Tief ("IRL") oder Liquiditätsniveau (z. B. "Asien-Tief").
5 Limit Filled       Der Kurs kommt binnen limit_gueltig_kerzen an den Einstieg zurück (ohne vorher Ziel 1 zu
                     erreichen). Erst dann ist die Checkliste komplett -> SIGNAL.

Ereignisse aus Engine.update(): "bereit" (alles außer Limit Filled erfüllt), "verworfen" (ein Pflichtpunkt fehlt),
"signal" (Limit gefüllt), "abgelaufen" (Limit nicht gefüllt), "ende" (Ziel, Stop oder Zeit – für den Rückblick).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .config import PUNKTE, SmcConfig

NY = ZoneInfo("America/New_York")
M5 = 300
TF_SEC = {"M15": 900, "M30": 1800, "H1": 3600, "H4": 14400}
FVG_LEBEN = {"M15": 2 * 86400, "M30": 3 * 86400, "H1": 7 * 86400, "H4": 20 * 86400}
ZIEL_NAME = {"M15": "15M FVG", "M30": "30M FVG", "H1": "1H FVG", "H4": "4H FVG"}


@dataclass
class FVG:
    tf: str
    d: int            # +1 = Bull-FVG (Lücke nach oben, Unterstützung), -1 = Bear-FVG (Widerstand)
    lo: float
    hi: float
    t: int            # Zeitpunkt, ab dem sie bekannt ist (Schluss der 3. Kerze)
    touched: bool = False
    dead: bool = False


@dataclass
class Level:
    price: float
    side: int         # +1 = Hoch (Buyside), -1 = Tief (Sellside)
    name: str
    t: int
    expires: int
    taken: bool = False


@dataclass
class Setup:
    key: str
    d: int
    entry: float
    stop: float
    ziel1: float | None
    ziel2: float | None
    ziel1_name: str
    ziel2_name: str
    atr: float
    fvg: tuple
    sweep_name: str
    sweep_price: float
    checklist: dict                       # Punkt -> (True/False/None, Text)
    t_armed: int
    i_armed: int
    status: str = "wartend"               # wartend, offen, beendet, abgelaufen, verworfen
    fill_i: int | None = None
    fill_t: int | None = None
    fill_px: float | None = None
    exit_i: int | None = None
    exit_t: int | None = None
    exit_px: float | None = None
    grund: str = ""

    @property
    def side(self) -> str:
        return "KAUF" if self.d == 1 else "VERKAUF"

    @property
    def crv(self) -> float:
        if self.ziel1 is None:
            return 0.0
        return abs(self.ziel1 - self.entry) / max(abs(self.entry - self.stop), 1e-9)

    def fehlend(self, pflicht) -> list[str]:
        return [k for k in pflicht if k != "gefuellt" and not self.checklist.get(k, (False,))[0]]


@dataclass
class _Cand:
    d: int
    level: float
    name: str
    start_i: int
    ext: float
    ext_i: int
    pda: str | None
    stage: str = "mss"           # mss -> fvg
    mss_level: float | None = None
    mss_i: int | None = None


@dataclass
class _Pending:
    d: int
    levels: list
    start_i: int
    deadline: int


class _Agg:
    """Baut aus M5-Kerzen die Kerzen eines höheren Zeitrahmens (Brokerzeit = New York + 7 Std.)."""

    def __init__(self, tf_sec: int):
        self.tf = tf_sec
        self.key = None
        self.cur = None
        self.done: list = []      # [(key, o, h, l, c)] die letzten 5 abgeschlossenen

    def push(self, srv: int, o, h, l_, c) -> tuple | None:
        key = srv - srv % self.tf
        out = None
        if self.key is not None and key != self.key:
            out = self._close()
        if self.cur is None:
            self.key, self.cur = key, [o, h, l_, c]
        else:
            self.cur[1] = max(self.cur[1], h)
            self.cur[2] = min(self.cur[2], l_)
            self.cur[3] = c
        if (srv + M5) % self.tf == 0:              # letzte M5-Kerze des Zeitfensters
            out2 = self._close()
            return out2 if out is None else out2   # (out wäre eine Lücke davor; die neue Kerze ist wichtiger)
        return out

    def _close(self):
        bar = (self.key, *self.cur)
        self.done = (self.done + [bar])[-5:]
        self.key, self.cur = None, None
        return bar


def _minutes(s: str) -> int:
    return int(s[:2]) * 60 + int(s[3:5])


class Engine:
    def __init__(self, cfg: SmcConfig):
        self.cfg = cfg
        self.i = -1
        self.t: list[int] = []
        self.o: list[float] = []
        self.h: list[float] = []
        self.l: list[float] = []
        self.c: list[float] = []
        self.v: list[float] = []
        self.macro: list[bool] = []
        self.atr = None
        self.swing_hi: list = []           # [(i, preis)] bestätigte M5-Hochs
        self.swing_lo: list = []
        tfs = sorted(set(cfg.htf_zeitrahmen) | set(cfg.ziel_zeitrahmen), key=lambda x: TF_SEC[x])
        self.aggs = {tf: _Agg(TF_SEC[tf]) for tf in tfs + (["H1"] if "H1" not in tfs else [])}
        self.fvgs: dict[str, list[FVG]] = {tf: [] for tf in self.aggs}
        self.levels: list[Level] = []
        self.pending: list[_Pending] = []
        self.cands: dict[int, _Cand | None] = {1: None, -1: None}
        self.active: Setup | None = None
        self.day_key = None
        self.day_hl = None
        self.sess = {"Asien": None, "London": None}
        self.per_day: dict = {}
        self.seen: set[str] = set()
        self.macros = [(_minutes(w[:5]), _minutes(w[6:])) for w in cfg.macro_fenster]

    # ------------------------------------------------------------------ Hilfen
    def _ny(self, t: int) -> datetime:
        return datetime.fromtimestamp(t, tz=timezone.utc).astimezone(NY)

    def _in_macro(self, ny: datetime) -> bool:
        a = ny.hour * 60 + ny.minute
        b = a + 5
        return any(a < e and b > s for s, e in self.macros)

    # ------------------------------------------------------------------ Haupteinstieg
    def update(self, t: int, o: float, h: float, l_: float, c: float, v: float = 0.0, sp: float = 0.0) -> list[dict]:
        """Eine abgeschlossene M5-Kerze (t = Eröffnungszeit, UTC-Sekunden; Kurse Bid; sp = Spread in Preis)."""
        ev: list[dict] = []
        self.i += 1
        i = self.i
        ny = self._ny(t)
        self.t.append(t)
        self.o.append(o)
        self.h.append(h)
        self.l.append(l_)
        self.c.append(c)
        self.v.append(float(v))
        self.macro.append(self._in_macro(ny))
        prev_c = self.c[-2] if i > 0 else c
        tr = max(h - l_, abs(h - prev_c), abs(l_ - prev_c))
        self.atr = tr if self.atr is None else self.atr + (tr - self.atr) / 14
        a = max(self.atr, 1e-9)

        # 1) laufendes Setup (Einstieg, Ziel, Stop) mit dieser Kerze
        if self.active is not None:
            ev += self._manage(i, t, o, h, l_, c, sp)

        # 2) Sweeps/MSS/FVG mit dem Stand VOR dieser Kerze für die HTF-FVGs, dann HTF-Zustände fortschreiben
        self._swings(i)
        ev += self._detect(i, t, h, l_, c, sp, a, ny)
        self._update_fvgs(t, h, l_, c)
        self._sessions(t, ny, h, l_)
        srv = t + int(ny.utcoffset().total_seconds()) + 7 * 3600
        for tf, agg in self.aggs.items():
            bar = agg.push(srv, o, h, l_, c)
            if bar is not None:
                self._htf_closed(tf, agg, t + M5)
        return ev

    # ------------------------------------------------------------------ Struktur
    def _swings(self, i: int) -> None:
        k = self.cfg.swing_k
        j = i - k
        if j - k < 0:
            return
        hs, ls = self.h[j - k:i + 1], self.l[j - k:i + 1]
        if self.h[j] == max(hs) and hs.index(max(hs)) == k:
            self.swing_hi.append((j, self.h[j]))
        if self.l[j] == min(ls) and ls.index(min(ls)) == k:
            self.swing_lo.append((j, self.l[j]))
        self.swing_hi = self.swing_hi[-60:]
        self.swing_lo = self.swing_lo[-60:]

    def _mss_level(self, cand: _Cand) -> float | None:
        if cand.d == -1:
            xs = [p for j, p in self.swing_lo if cand.ext_i - 60 <= j < cand.ext_i and p < cand.ext]
            if xs:
                return xs[-1]
            lo = max(0, cand.ext_i - 20)
            return min(self.l[lo:cand.ext_i]) if cand.ext_i > lo else None
        xs = [p for j, p in self.swing_hi if cand.ext_i - 60 <= j < cand.ext_i and p > cand.ext]
        if xs:
            return xs[-1]
        lo = max(0, cand.ext_i - 20)
        return max(self.h[lo:cand.ext_i]) if cand.ext_i > lo else None

    def _pda(self, d: int, price: float, a: float) -> str | None:
        """Liegt die Sweep-Spitze in einer offenen HTF-FVG gegen die alte Richtung? (Verkauf: Bear-FVG oben)"""
        tol = self.cfg.htf_toleranz_atr * a
        for tf in self.cfg.htf_zeitrahmen:
            for f in reversed(self.fvgs.get(tf, [])):
                if f.dead or f.d != d:
                    continue
                if d == -1 and f.lo - tol <= price <= f.hi + 0.5 * a:
                    return f"{tf}-FVG {f.lo:.2f}-{f.hi:.2f}"
                if d == 1 and f.lo - 0.5 * a <= price <= f.hi + tol:
                    return f"{tf}-FVG {f.lo:.2f}-{f.hi:.2f}"
        return None

    # ------------------------------------------------------------------ Erkennung
    def _detect(self, i, t, h, l_, c, sp, a, ny) -> list[dict]:
        cfg = self.cfg
        ev = []
        # a) neue Sweeps: Kerze sticht durch ein Niveau
        for side in (1, -1):
            hit = [lv for lv in self.levels if not lv.taken and lv.side == side and lv.expires > t
                   and ((side == 1 and h > lv.price) or (side == -1 and l_ < lv.price))]
            for lv in hit:
                lv.taken = True
            if hit:
                self.pending.append(_Pending(-side, hit, i, i + cfg.sweep_rueckkehr_kerzen - 1))
        # b) offene Sweeps: zurück auf der anderen Seite geschlossen?
        keep = []
        for p in self.pending:
            outer = max(lv.price for lv in p.levels) if p.d == -1 else min(lv.price for lv in p.levels)
            back = c < outer if p.d == -1 else c > outer
            if back:
                lo = p.start_i
                ext = max(self.h[lo:i + 1]) if p.d == -1 else min(self.l[lo:i + 1])
                seg = self.h[lo:i + 1] if p.d == -1 else self.l[lo:i + 1]
                ext_i = lo + seg.index(ext)
                lv_main = max(p.levels, key=lambda x: x.price) if p.d == -1 else min(p.levels, key=lambda x: x.price)
                names = " + ".join(dict.fromkeys(lv.name for lv in sorted(p.levels, key=lambda x: -x.price * p.d)))
                pda = None
                for j in range(lo, i + 1):           # Spitze jeder Kerze gegen die HTF-FVGs vor dem Sweep
                    pda = pda or self._pda(p.d, self.h[j] if p.d == -1 else self.l[j], a)
                cand = _Cand(p.d, lv_main.price, f"{names} {lv_main.price:.2f}", lo, ext, ext_i, pda)
                cand.mss_level = self._mss_level(cand)
                if cand.mss_level is not None:
                    self.cands[p.d] = cand
            elif i < p.deadline:
                keep.append(p)
        self.pending = keep
        # c) Kandidaten: MSS und erste FVG
        for d in (1, -1):
            cand = self.cands[d]
            if cand is None or cand.start_i == i and cand.mss_level is None:
                continue
            if cand.stage == "mss":
                if (d == -1 and h > cand.ext) or (d == 1 and l_ < cand.ext):
                    cand.ext, cand.ext_i = (h if d == -1 else l_), i
                    cand.pda = cand.pda or self._pda(d, cand.ext, a)
                    cand.mss_level = self._mss_level(cand)
                if (d == -1 and c > cand.level) or (d == 1 and c < cand.level) or cand.mss_level is None:
                    self.cands[d] = None                       # Sweep gescheitert: wieder jenseits geschlossen
                    continue
                if (d == -1 and c < cand.mss_level) or (d == 1 and c > cand.mss_level):
                    cand.stage, cand.mss_i = "fvg", i
                elif i - cand.start_i >= cfg.mss_max_kerzen:
                    self.cands[d] = None
                    continue
            if cand.stage == "fvg":
                if (d == -1 and c > cand.ext) or (d == 1 and c < cand.ext):
                    self.cands[d] = None
                    continue
                f = self._first_fvg(cand, i, a)
                if f is not None:
                    self.cands[d] = None
                    ev += self._arm(cand, f, i, t, c, sp, a, ny)
                elif i - cand.mss_i >= cfg.fvg_nach_mss_kerzen:
                    self.cands[d] = None
        return ev

    def _first_fvg(self, cand: _Cand, i: int, a: float):
        cfg = self.cfg
        last = min(i, cand.mss_i + cfg.fvg_nach_mss_kerzen)
        for j in range(cand.ext_i + 2, last + 1):
            if cand.d == -1:
                lo, hi = self.h[j], self.l[j - 2]
            else:
                lo, hi = self.h[j - 2], self.l[j]
            if hi - lo < cfg.min_fvg_atr * a:
                continue
            entry = (lo + cfg.einstieg_im_fvg * (hi - lo)) if cand.d == -1 else (hi - cfg.einstieg_im_fvg * (hi - lo))
            later = range(j + 1, i + 1)
            if any((self.h[k] >= entry) if cand.d == -1 else (self.l[k] <= entry) for k in later):
                continue                                    # schon angelaufen – nicht mehr "frisch"
            return j, lo, hi, entry
        return None

    def _targets(self, d: int, entry: float, i: int) -> list[tuple[float, str]]:
        out = []
        for tf in self.cfg.ziel_zeitrahmen:
            for f in self.fvgs.get(tf, []):
                if f.dead or f.touched:
                    continue
                if d == -1 and f.hi < entry:
                    out.append((f.hi, ZIEL_NAME[tf]))
                elif d == 1 and f.lo > entry:
                    out.append((f.lo, ZIEL_NAME[tf]))
        swings = self.swing_lo if d == -1 else self.swing_hi
        for j, p in swings:
            if j < i - 150:
                continue
            seg = self.l[j + 1:i + 1] if d == -1 else self.h[j + 1:i + 1]
            if d == -1 and p < entry and (not seg or min(seg) > p):
                out.append((p, "IRL"))
            elif d == 1 and p > entry and (not seg or max(seg) < p):
                out.append((p, "IRL"))
        for lv in self.levels:
            if lv.taken or lv.side != d or lv.expires <= self.t[i]:
                continue
            if (d == -1 and lv.price < entry) or (d == 1 and lv.price > entry):
                out.append((lv.price, lv.name))
        out.sort(key=lambda x: abs(x[0] - entry))
        return out

    def _arm(self, cand: _Cand, f, i, t, c, sp, a, ny) -> list[dict]:
        cfg = self.cfg
        j, lo, hi, entry = f
        d = cand.d
        key = f"{d}_{self.t[j]}"
        if key in self.seen:
            return []
        self.seen.add(key)
        stop = cand.ext + (cfg.stop_puffer_atr * a + sp) if d == -1 else cand.ext - cfg.stop_puffer_atr * a
        risk = abs(entry - stop)
        ck: dict = {}
        ck["sweep"] = (True, cand.name)
        ck["htf_pda"] = (cand.pda is not None, cand.pda or f"keine offene {'/'.join(cfg.htf_zeitrahmen)}-FVG an der Spitze")
        ck["fvg"] = (True, f"{lo:.2f}-{hi:.2f}")
        mac = any(self.macro[cand.start_i:cand.mss_i + 1])
        ck["macro"] = (mac, "Sweep/MSS im Macro-Fenster" if mac else "Sweep/MSS außerhalb der Macro-Fenster")
        ck["gefuellt"] = (None, f"wartet auf {entry:.2f}")
        n = cfg.volumen_schnitt_kerzen
        base = self.v[max(0, cand.start_i - n):cand.start_i]
        avg = sum(base) / len(base) if base else 0.0
        peak = max(self.v[cand.ext_i:cand.mss_i + 1] or [0.0])
        fak = peak / avg if avg > 0 else 0.0
        ck["volumen"] = (fak >= cfg.volumen_faktor, f"{fak:.1f}x Schnitt (mind. {cfg.volumen_faktor:g}x)")
        ok_stop = cfg.min_stop_atr * a <= risk <= cfg.max_stop_atr * a
        ck["limit"] = (ok_stop, f"Limit {entry:.2f}, Stop {stop:.2f}" + ("" if ok_stop else
                                                                         f" – Stop {risk / a:.1f} ATR, erlaubt "
                                                                         f"{cfg.min_stop_atr:g}-{cfg.max_stop_atr:g}"))
        tg = self._targets(d, entry, i)
        z1 = z2 = None
        n1 = n2 = ""
        for k, (p, name) in enumerate(tg):
            r = abs(p - entry) / max(risk, 1e-9)
            if cfg.min_crv <= r <= cfg.max_crv:
                z1, n1 = p, name
                rest = [x for x in tg[k + 1:] if abs(x[0] - entry) > abs(p - entry) + 0.1 * a]
                if rest:
                    z2, n2 = rest[0]
                break
        if z1 is not None:
            ck["ziele"] = (True, f"{n1} {z1:.2f} ({abs(z1 - entry) / risk:.1f} R)"
                           + (f", dann {n2} {z2:.2f}" if z2 is not None else ""))
        else:
            near = ", ".join(f"{nm} {p:.2f}" for p, nm in tg[:2]) or "keins"
            ck["ziele"] = (False, f"kein Ziel mit mind. {cfg.min_crv:g} R (nächste: {near})")
        s = Setup(key, d, round(entry, 2), round(stop, 2), z1, z2, n1, n2, a, (lo, hi), cand.name, cand.level, ck,
                  t + M5, i)
        day = ny.date()
        busy = self.active is not None
        weekend = ny.weekday() == 5 or (ny.weekday() == 4 and ny.hour >= 16) or (ny.weekday() == 6 and ny.hour < 18)
        missing = s.fehlend(cfg.pflicht)
        if missing or busy or weekend or self.per_day.get(day, 0) >= cfg.max_signale_pro_tag:
            s.status = "verworfen"
            s.grund = (("fehlt: " + ", ".join(PUNKTE[m] for m in missing)) if missing else
                       "ein anderes Setup läuft noch" if busy else "Wochenende" if weekend else
                       f"schon {cfg.max_signale_pro_tag} Signale heute")
            return [{"kind": "verworfen", "setup": s, "i": i}]
        self.per_day[day] = self.per_day.get(day, 0) + 1
        self.active = s
        if "gefuellt" not in cfg.pflicht:                 # Signal sofort, Einstieg zum nächsten Eröffnungskurs
            s.status = "offen"
            return [{"kind": "bereit", "setup": s, "i": i}, {"kind": "signal", "setup": s, "i": i}]
        return [{"kind": "bereit", "setup": s, "i": i}]

    # ------------------------------------------------------------------ laufendes Setup
    def _manage(self, i, t, o, h, l_, c, sp) -> list[dict]:
        s = self.active
        cfg = self.cfg
        ev = []
        d = s.d
        if s.status == "wartend":
            if t - self.t[i - 1] > 3 * 3600:                    # Wochenende/Lücke: Limit nicht mehr gültig
                s.status, s.grund = "abgelaufen", "Handelspause"
            else:
                touched = (h >= s.entry) if d == -1 else (l_ + sp <= s.entry)
                reached = s.ziel1 is not None and ((l_ + sp <= s.ziel1) if d == -1 else (h >= s.ziel1))
                if touched:
                    px = max(s.entry, o) if d == -1 else min(s.entry, o + sp)
                    s.status, s.fill_i, s.fill_t, s.fill_px = "offen", i, t, px
                    s.checklist["gefuellt"] = (True, f"gefüllt {px:.2f}")
                    ev.append({"kind": "signal", "setup": s, "i": i})
                elif reached:
                    s.status, s.grund = "abgelaufen", "Ziel 1 ohne Einstieg erreicht"
                elif i - s.i_armed >= cfg.limit_gueltig_kerzen:
                    s.status, s.grund = "abgelaufen", f"Limit nach {cfg.limit_gueltig_kerzen * 5} Min. nicht gefüllt"
            if s.status == "abgelaufen":
                s.checklist["gefuellt"] = (False, s.grund)
                ev.append({"kind": "abgelaufen", "setup": s, "i": i})
                self.active = None
                return ev
        if s.status == "offen":
            if s.fill_px is None:                               # Signal ohne "Limit Filled": Einstieg am Markt
                s.fill_i, s.fill_t, s.fill_px = i, t, (o if d == -1 else o + sp)
            stop_hit = (l_ <= s.stop) if d == 1 else (h + sp >= s.stop)
            if stop_hit:
                gap = (o <= s.stop) if d == 1 else (o + sp >= s.stop)
                px = (o if d == 1 else o + sp) if gap else s.stop
                self._finish(s, i, t, px, "Stop (Lücke)" if gap else "Stop")
            elif i > s.fill_i and s.ziel1 is not None and ((l_ + sp <= s.ziel1) if d == -1 else (h >= s.ziel1)):
                self._finish(s, i, t, s.ziel1, "Ziel 1")
            elif i - s.fill_i >= cfg.max_dauer_kerzen or t - self.t[i - 1] > 3 * 3600:
                self._finish(s, i, t, c + (sp if d == -1 else 0.0), "Zeit")
            if s.status == "beendet":
                ev.append({"kind": "ende", "setup": s, "i": i})
                self.active = None
        return ev

    def _finish(self, s: Setup, i, t, px, why) -> None:
        s.status, s.exit_i, s.exit_t, s.exit_px, s.grund = "beendet", i, t, float(px), why

    # ------------------------------------------------------------------ HTF und Liquidität
    def _update_fvgs(self, t, h, l_, c) -> None:
        for tf, lst in self.fvgs.items():
            keep = []
            for f in lst:
                if t - f.t > FVG_LEBEN[tf]:
                    continue
                if f.d == 1:
                    f.touched = f.touched or l_ <= f.hi
                    f.dead = f.dead or c < f.lo
                else:
                    f.touched = f.touched or h >= f.lo
                    f.dead = f.dead or c > f.hi
                if not f.dead:
                    keep.append(f)
            self.fvgs[tf] = keep[-40:]

    def _htf_closed(self, tf: str, agg: _Agg, t_known: int) -> None:
        b = agg.done
        if len(b) >= 3:
            (_, _, h1, l1, _), _, (_, _, h3, l3, _) = b[-3:]
            if l3 > h1:
                self.fvgs[tf].append(FVG(tf, 1, h1, l3, t_known))
            elif h3 < l1:
                self.fvgs[tf].append(FVG(tf, -1, h3, l1, t_known))
        if tf == "H1" and self.cfg.h1_swings and len(b) >= 5:
            hs = [x[2] for x in b[-5:]]
            ls = [x[3] for x in b[-5:]]
            if hs[2] == max(hs) and hs.index(max(hs)) == 2:
                self.levels.append(Level(hs[2], 1, "H1-Hoch", t_known, t_known + 2 * 86400))
            if ls[2] == min(ls) and ls.index(min(ls)) == 2:
                self.levels.append(Level(ls[2], -1, "H1-Tief", t_known, t_known + 2 * 86400))

    def _sessions(self, t: int, ny: datetime, h: float, l_: float) -> None:
        cfg = self.cfg
        end = t + M5
        # Handelstag beginnt 17 Uhr New York
        dk = (ny.date().toordinal() + (1 if ny.hour >= 17 else 0))
        if self.day_key is None:
            self.day_key, self.day_hl = dk, [h, l_]
        elif dk != self.day_key:
            if cfg.vortag and self.day_hl:
                self.levels = [lv for lv in self.levels if not lv.name.startswith("Vortag")]
                self.levels.append(Level(self.day_hl[0], 1, "Vortageshoch", end, end + 86400))
                self.levels.append(Level(self.day_hl[1], -1, "Vortagestief", end, end + 86400))
            self.day_key, self.day_hl = dk, [h, l_]
        else:
            self.day_hl = [max(self.day_hl[0], h), min(self.day_hl[1], l_)]
        hm = ny.hour * 60 + ny.minute
        for name, (s0, s1), on in (("Asien", (20 * 60, 24 * 60), cfg.asien), ("London", (2 * 60, 5 * 60), cfg.london)):
            if not on:
                continue
            inside = s0 <= hm < s1
            cur = self.sess[name]
            if inside:
                self.sess[name] = [max(cur[0], h), min(cur[1], l_)] if cur else [h, l_]
            elif cur is not None:
                self.levels.append(Level(cur[0], 1, f"{name}-Hoch", end, end + 86400))
                self.levels.append(Level(cur[1], -1, f"{name}-Tief", end, end + 86400))
                self.sess[name] = None
        self.levels = [lv for lv in self.levels if lv.expires > t and not lv.taken][-40:]
