"""Einstellungen der SMC-Signale aus smc.toml (Beschreibung: docs/smc_signale.md).

Die SMC-Signale senden NIE Orders – sie lesen nur Kurse aus MT5 und melden Signale in Telegram.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

# Die acht Punkte der Checkliste (Schlüssel in smc.toml -> Anzeigename)
PUNKTE = {
    "sweep": "Liquidity Sweep",
    "htf_pda": "HTF PDA Delivery",
    "fvg": "First Presented FVG",
    "macro": "Macro Window",
    "gefuellt": "Limit Filled",
    "volumen": "Volume Influx",
    "limit": "Limit Entry",
    "ziele": "Clear Targets",
}

# ICT-Macro-Zeitfenster in New-Yorker Ortszeit (Sommer-/Winterzeit wird automatisch berücksichtigt)
MACROS = ["02:33-03:00", "04:03-04:30", "08:50-09:10", "09:50-10:10", "10:50-11:10", "11:50-12:10",
          "13:10-13:40", "15:15-15:45"]


@dataclass
class SmcConfig:
    # [smc]
    active: bool = True
    notify: bool = True
    terminal_path: str = ""
    symbol: str = "XAUUSD"
    pflicht: list = field(default_factory=lambda: list(PUNKTE))
    melde_bereit: bool = True                 # schon melden, wenn nur noch "Limit Filled" fehlt
    melde_ergebnis: bool = True               # melden, wenn Ziel oder Stop erreicht ist
    max_signale_pro_tag: int = 3
    # [liquiditaet]
    vortag: bool = True                       # Vortageshoch/-tief
    asien: bool = True                        # Asien-Hoch/-Tief (20-24 Uhr New York)
    london: bool = True                       # London-Hoch/-Tief (2-5 Uhr New York)
    h1_swings: bool = True                    # nicht abgeholte H1-Hochs/-Tiefs der letzten 2 Tage
    sweep_rueckkehr_kerzen: int = 3           # binnen so vieler M5-Kerzen wieder auf der anderen Seite schließen
    # [struktur]
    swing_k: int = 2                          # M5-Hoch/-Tief = höchste/tiefste Kerze von 2 links und 2 rechts
    mss_max_kerzen: int = 12                  # MSS binnen 12 M5-Kerzen (1 Std.) nach dem Sweep
    fvg_nach_mss_kerzen: int = 3              # FVG darf bis zu 3 Kerzen nach dem MSS entstehen
    min_fvg_atr: float = 0.15                 # FVG mindestens 0,15 x ATR(M5) hoch
    # [htf]
    htf_zeitrahmen: list = field(default_factory=lambda: ["H1", "H4"])
    htf_toleranz_atr: float = 0.25            # Sweep-Spitze darf so knapp vor der HTF-FVG enden
    # [macro]
    macro_fenster: list = field(default_factory=lambda: list(MACROS))
    # [volumen]
    volumen_faktor: float = 1.5               # Tick-Volumen der Verdrängung >= 1,5 x Schnitt der 20 Kerzen davor
    volumen_schnitt_kerzen: int = 20
    # [einstieg]
    einstieg_im_fvg: float = 0.5              # 0 = vorderer Rand, 0.5 = Mitte (CE), 1 = hinterer Rand
    stop_puffer_atr: float = 0.2              # Stop so weit hinter der Sweep-Spitze
    min_stop_atr: float = 0.5
    max_stop_atr: float = 6.0
    limit_gueltig_kerzen: int = 24            # Limit verfällt nach 24 M5-Kerzen (2 Std.)
    max_dauer_kerzen: int = 96                # Rückblick/Zeitmaschine: nach 8 Std. zum Marktpreis raus
    # [ziele]
    min_crv: float = 2.0                      # Ziel 1 mindestens 2 x so weit wie der Stop
    max_crv: float = 10.0
    ziel_zeitrahmen: list = field(default_factory=lambda: ["M15", "M30"])
    # intern
    data_root: str = "data"
    base_dir: Path = Path(".")


SECTIONS = {
    "smc": {"aktiv": "active", "benachrichtigen": "notify", "terminal_pfad": "terminal_path", "symbol": "symbol",
            "pflicht": "pflicht", "melde_bereit": "melde_bereit", "melde_ergebnis": "melde_ergebnis",
            "max_signale_pro_tag": "max_signale_pro_tag"},
    "liquiditaet": {k: k for k in ("vortag", "asien", "london", "h1_swings", "sweep_rueckkehr_kerzen")},
    "struktur": {k: k for k in ("swing_k", "mss_max_kerzen", "fvg_nach_mss_kerzen", "min_fvg_atr")},
    "htf": {"zeitrahmen": "htf_zeitrahmen", "toleranz_atr": "htf_toleranz_atr"},
    "macro": {"fenster": "macro_fenster"},
    "volumen": {"faktor": "volumen_faktor", "schnitt_kerzen": "volumen_schnitt_kerzen"},
    "einstieg": {k: k for k in ("einstieg_im_fvg", "stop_puffer_atr", "min_stop_atr", "max_stop_atr",
                                "limit_gueltig_kerzen", "max_dauer_kerzen")},
    "ziele": {"min_crv": "min_crv", "max_crv": "max_crv", "zeitrahmen": "ziel_zeitrahmen"},
}


def _cast(attr_type: str, v):
    if attr_type == "list":
        if not isinstance(v, list):
            raise ValueError(f"Liste erwartet, z. B. [\"H1\", \"H4\"], nicht {v!r}")
        return [str(x) for x in v]
    return {"bool": bool, "int": int, "float": float, "str": str}[attr_type](v)


def load(path: str | Path, data_root: str = "data") -> SmcConfig:
    path = Path(path)
    d = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    c = SmcConfig(data_root=data_root, base_dir=path.resolve().parent)
    types = {f.name: (f.type if isinstance(f.type, str) else f.type.__name__) for f in fields(SmcConfig)}
    for sec, keys in SECTIONS.items():
        raw = d.get(sec, {})
        unknown = set(raw) - set(keys)
        if unknown:
            raise ValueError(f"smc.toml [{sec}]: unbekannte Einstellung(en) {', '.join(sorted(unknown))}")
        for k, attr in keys.items():
            if k in raw:
                setattr(c, attr, _cast(types[attr], raw[k]))
    check(c)
    return c


def check(c: SmcConfig) -> SmcConfig:
    bad = [p for p in c.pflicht if p not in PUNKTE]
    if bad:
        raise ValueError(f"smc.toml pflicht: unbekannt {bad} – erlaubt: {', '.join(PUNKTE)}")
    for tf in c.htf_zeitrahmen + c.ziel_zeitrahmen:
        if tf not in ("M15", "M30", "H1", "H4"):
            raise ValueError(f"smc.toml: Zeitrahmen {tf} – erlaubt sind M15, M30, H1, H4")
    for w in c.macro_fenster:
        a, _, b = w.partition("-")
        if not (len(a) == 5 and len(b) == 5 and a[2] == b[2] == ":"):
            raise ValueError(f"smc.toml [macro]: Fenster {w!r} – Format \"09:50-10:10\" (New-Yorker Zeit)")
    c.einstieg_im_fvg = min(max(c.einstieg_im_fvg, 0.0), 1.0)
    c.sweep_rueckkehr_kerzen = max(1, c.sweep_rueckkehr_kerzen)
    c.swing_k = max(1, c.swing_k)
    return c
