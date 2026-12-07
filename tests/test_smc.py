"""SMC-Signale: Checkliste, Ablauf Sweep -> MSS -> FVG -> Limit -> Ziel, keine Vorschau in die Zukunft,
Meldungen über den Telegram-Briefkasten, niemals Orders, Zeitmaschine."""

import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from smc_szenario import bars

from tradingbot import meldungen
from tradingbot.smc import PUNKTE, Engine, load
from tradingbot.smc.config import SmcConfig, check
from tradingbot.smc.erkennung import FVG
from tradingbot.smc.meldung import text
from tradingbot.smc.rueckblick import durchlauf, zusammenfassung

OHNE_HTF = [p for p in PUNKTE if p != "htf_pda"]


def cfg(**kw) -> SmcConfig:
    c = SmcConfig()
    c.pflicht = list(OHNE_HTF)
    for k, v in kw.items():
        setattr(c, k, v)
    return check(c)


def run(b, c):
    return durchlauf(b, c, b["spread"].to_numpy(float) * 0.01)


# ---------------------------------------------------------------------------------------------- Einstellungen
def test_smc_toml_im_repo_ist_gueltig_und_alle_punkte_pflicht():
    c = load("smc.toml")
    assert c.pflicht == list(PUNKTE)
    assert c.symbol == "XAUUSD" and c.htf_zeitrahmen == ["H1", "H4"]


def test_unbekannte_einstellungen_und_punkte_werden_abgelehnt(tmp_path):
    p = tmp_path / "smc.toml"
    p.write_text('[smc]\nfoo = 1\n', encoding="utf-8")
    with pytest.raises(ValueError, match="unbekannte"):
        load(p)
    p.write_text('[smc]\npflicht = ["sweep", "mond"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="mond"):
        load(p)
    p.write_text('[macro]\nfenster = ["9:50-10:10"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="Format"):
        load(p)


# ---------------------------------------------------------------------------------------------- Ablauf
def test_ganzer_ablauf_bereit_signal_ziel():
    setups, ev = run(bars(), cfg())
    assert [e[0] for e in ev] == ["bereit", "signal", "ende"]
    s = setups[0]
    assert s.side == "VERKAUF"
    assert "London-Hoch" in s.sweep_name
    assert s.fvg == (2597.4, 2599.8)                         # erste FVG: Kerze 1 Tief / Kerze 3 Hoch
    assert s.entry == pytest.approx(2598.6)                  # Mitte der FVG
    assert s.stop > 2603.2                                    # hinter der Sweep-Spitze
    assert s.crv >= 2.0
    for k in OHNE_HTF:
        assert s.checklist[k][0] is True or bool(s.checklist[k][0]), k
    assert s.grund == "Ziel 1" and s.exit_px == pytest.approx(s.ziel1)


def test_ohne_ruecklauf_kein_signal_limit_verfaellt():
    setups, ev = run(bars(retrace=False), cfg())
    kinds = [e[0] for e in ev]
    assert "signal" not in kinds and kinds[0] == "bereit" and "abgelaufen" in kinds


def test_ausserhalb_macro_wird_verworfen_aber_ohne_pflicht_gemeldet():
    _, ev = run(bars(macro=False), cfg())
    assert [e[0] for e in ev] == ["verworfen"]
    setups, ev = run(bars(macro=False), cfg(pflicht=[p for p in OHNE_HTF if p != "macro"]))
    assert "signal" in [e[0] for e in ev]
    assert setups[0].checklist["macro"][0] is False


def test_alle_acht_pflicht_ohne_htf_fvg_kein_signal():
    setups, ev = run(bars(), cfg(pflicht=list(PUNKTE)))
    assert [e[0] for e in ev] == ["verworfen"]
    assert "HTF PDA Delivery" in setups[0].grund


def test_htf_pda_erkennt_offene_bear_fvg_an_der_spitze():
    e = Engine(cfg())
    e.fvgs["H1"] = [FVG("H1", -1, 2602.0, 2605.0, 0)]
    assert e._pda(-1, 2603.2, 1.0).startswith("H1-FVG")
    assert e._pda(-1, 2590.0, 1.0) is None
    assert e._pda(1, 2603.2, 1.0) is None                    # Kauf braucht eine Bull-FVG darunter


def test_volumen_zu_klein_fehlt():
    b = bars()
    b["tick_volume"] = 100
    _, ev = run(b, cfg())
    assert [e[0] for e in ev] == ["verworfen"]


def test_ohne_limit_filled_pflicht_kommt_signal_sofort():
    _, ev = run(bars(retrace=False), cfg(pflicht=[p for p in OHNE_HTF if p != "gefuellt"]))
    assert [e[0] for e in ev][:2] == ["bereit", "signal"]


def test_keine_vorschau_ereignisse_haengen_nicht_von_spaeteren_kerzen_ab():
    b = bars()
    _, full = run(b, cfg())
    for kind, _, i in full:
        _, part = run(b.iloc[:i + 1].reset_index(drop=True), cfg())
        assert (kind, i) in [(k, j) for k, _, j in part]


def test_zusammenfassung_zaehlt():
    setups, _ = run(bars(), cfg())
    out = "\n".join(zusammenfassung(setups, cfg().pflicht))
    assert "SIGNAL: 1" in out and "Ziel 1 1" in out


# ---------------------------------------------------------------------------------------------- Meldungen
def test_meldungstexte():
    c = cfg()
    setups, _ = run(bars(), c)
    s = setups[0]
    sig = text("signal", s, c)
    assert "SMC-SIGNAL XAUUSD VERKAUF" in sig and "KEINE Order" in sig
    assert sig.count("✅") == 7 and "kein Pflichtpunkt" in sig
    assert "beendet: Ziel 1" in text("ende", s, c)


class FakeMT5:
    """Nur Kursabfragen. Jede Order-Funktion fehlt absichtlich – ein Aufruf würde den Test scheitern lassen."""
    TIMEFRAME_M5 = 5

    def __init__(self, df):
        self.df = df
        self.n = 0

    def symbol_select(self, sym, on=True):
        return True

    def symbol_info(self, sym):
        return SimpleNamespace(point=0.01)

    def last_error(self):
        return (0, "ok")

    def copy_rates_from_pos(self, sym, tf, start, count):
        d = self.df.iloc[max(0, self.n - count):self.n]
        srv = (pd.DatetimeIndex(d["time"]).as_unit("ns").asi8 // 10**9) + 7 * 3600 - 5 * 3600   # ny_close: UTC+2
        arr = np.zeros(len(d), dtype=[("time", "<i8"), ("open", "<f8"), ("high", "<f8"), ("low", "<f8"),
                                      ("close", "<f8"), ("tick_volume", "<u8"), ("spread", "<i4"),
                                      ("real_volume", "<u8")])
        arr["time"] = srv
        for k in ("open", "high", "low", "close", "tick_volume", "spread"):
            arr[k] = d[k].to_numpy()
        return arr


def test_live_bot_meldet_ueber_briefkasten_und_nur_einmal(tmp_path):
    from tradingbot.smc.live import SignalBot
    df = bars()
    mt5 = FakeMT5(df)
    c = cfg()
    mt5.n = 250                                             # Einlauf ohne Meldungen
    bot = SignalBot(mt5, c, tmp_path, log=lambda *a: None)
    bot.warmup()
    assert meldungen.collect(tmp_path) == []
    kinds = []
    for n in range(251, len(df) + 1):
        mt5.n = n
        kinds += [e["kind"] for e in bot.tick()]
    assert kinds == ["bereit", "signal", "ende"]
    msgs = meldungen.collect(tmp_path)
    assert len(msgs) == 3 and "SMC-SIGNAL" in msgs[1]
    # Neustart: dasselbe Setup wird nicht noch einmal gemeldet
    bot2 = SignalBot(mt5, c, tmp_path, log=lambda *a: None)
    bot2.warmup()
    assert meldungen.collect(tmp_path) == []
    assert len(json.loads((tmp_path / "smc" / "gesendet.json").read_text())) == 3


def test_macro_fenster_folgt_der_sommerzeit():
    e = Engine(cfg())
    winter = int(pd.Timestamp("2026-01-13 14:55", tz="UTC").timestamp())   # 9:55 New York
    sommer = int(pd.Timestamp("2026-07-14 13:55", tz="UTC").timestamp())   # 9:55 New York (EDT)
    assert e._in_macro(e._ny(winter)) and e._in_macro(e._ny(sommer))
    assert not e._in_macro(e._ny(winter - 2 * 3600))


# ---------------------------------------------------------------------------------------------- Zeitmaschine
def test_zeitmaschine_smc_trades():
    from tradingbot.backtest.costs import scenarios_for
    from tradingbot.instruments import InstrumentSpec
    from tradingbot.zeitmaschine.handel import smc_trades
    from synthetic_store import SPECS
    b = bars()
    b["time_server"] = pd.DatetimeIndex(b["time"]).as_unit("ns").asi8 // 10**9 + 7200
    spec = InstrumentSpec.from_dict(SPECS["XAUUSD"])
    tr = smc_trades(b, spec, scenarios_for("XAUUSD")["basis"], cfg(), lot=0.01)
    assert len(tr) == 1 and tr["r"].iloc[0] > 1.5 and tr["exit_reason"].iloc[0] == "Ziel 1"
