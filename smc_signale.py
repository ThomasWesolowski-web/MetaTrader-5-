"""SMC-Signale: wartet, bis alle Punkte der Setup-Checkliste erfüllt sind, und meldet dann ein Signal in Telegram.

Es werden KEINE Orders gesendet – weder Demo noch Live. Der Bot liest nur Kurse aus dem offenen MT5.
Beschreibung: docs/smc_signale.md   Einstellungen: smc.toml

Aufruf (am einfachsten SMC_START.bat doppelklicken):
    python smc_signale.py                    # läuft dauerhaft, Strg+C beendet
    python smc_signale.py --jetzt            # zeigt den aktuellen Stand der Checkliste (letztes Setup)
    python smc_signale.py --rueckblick 120   # Regeln auf den letzten 120 Tagen durchspielen (aus MT5)
    python smc_signale.py --test-meldung     # eine Probe-Meldung in Telegram ablegen
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from tradingbot import meldungen  # noqa: E402
from tradingbot.config import load_config  # noqa: E402
from tradingbot.smc import load  # noqa: E402
from tradingbot.smc.live import SignalBot  # noqa: E402
from tradingbot.smc.meldung import text  # noqa: E402

TICK_S = 10
RETRY_S = 60
STOP_FILE = "stop.anfrage"


def connect(path: str):
    from tradingbot.mt5_client import MT5Client, MT5Error
    client = MT5Client(terminal_path=path)
    while True:
        try:
            client.connect()
            acc = client.account_info()
            print(f"MT5: Konto {acc.get('login')}, {acc.get('server')} – nur Kurse lesen, KEINE Orders")
            return client
        except MT5Error as e:
            print(f"MT5 noch nicht bereit: {e}\nNeuer Versuch in {RETRY_S} s (Strg+C beendet) ...")
            time.sleep(RETRY_S)


def rueckblick(mt5, cfg, tage: int, data_root) -> None:
    import pandas as pd

    from tradingbot.smc.rueckblick import durchlauf, zusammenfassung
    bot = SignalBot(mt5, cfg, data_root, log=lambda *_: None)
    r, utc = bot._rates(min(99_000, tage * 288 + 4000))
    bars = pd.DataFrame({"time": pd.to_datetime(utc, unit="s", utc=True), "open": r["open"], "high": r["high"],
                         "low": r["low"], "close": r["close"], "tick_volume": r["tick_volume"],
                         "spread": r["spread"]})
    setups, _ = durchlauf(bars, cfg, bars["spread"].to_numpy(float) * bot.point, start=min(4000, len(bars) // 3))
    print(f"Rückblick {cfg.symbol} M5: {bars.time.iloc[0]:%d.%m.%Y} bis {bars.time.iloc[-1]:%d.%m.%Y}")
    print("\n".join(zusammenfassung(setups, cfg.pflicht)))
    for s in [s for s in setups if s.fill_i is not None][-15:]:
        r_ = s.d * (s.exit_px - s.fill_px) / abs(s.fill_px - s.stop) if s.exit_px is not None else 0
        print(f"  {pd.Timestamp(s.fill_t, unit='s', tz='Europe/Berlin'):%d.%m.%Y %H:%M} {s.side:7s} "
              f"Einstieg {s.fill_px:.2f} Stop {s.stop:.2f} Ziel {s.ziel1 or 0:.2f} -> {s.grund} {r_:+.1f} R")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SMC-Signale (Checkliste, nur Meldungen, keine Orders)")
    ap.add_argument("--config", default=str(ROOT / "smc.toml"))
    ap.add_argument("--jetzt", action="store_true", help="aktuellen Stand zeigen und beenden")
    ap.add_argument("--rueckblick", type=int, metavar="TAGE", help="Regeln auf vergangenen Tagen durchspielen")
    ap.add_argument("--test-meldung", action="store_true", help="Probe-Meldung in Telegram ablegen")
    ap.add_argument("--einmal", action="store_true", help="nur einen Durchlauf")
    a = ap.parse_args(argv)

    cfg0 = load_config(str(ROOT / "config.toml"))
    cfg = load(a.config, data_root=str(cfg0.data_root))
    if a.test_meldung:
        meldungen.write(cfg.data_root, "smc", "🧪 SMC-Signale: Probe-Meldung – die Verbindung zu Telegram klappt.")
        print("Probe-Meldung abgelegt – die Telegram-Signale schicken sie beim nächsten Durchlauf.")
        return 0
    if not (a.jetzt or a.rueckblick) and not cfg.active:
        print("SMC-Signale sind ausgeschaltet (smc.toml: aktiv = false).")
        return 0
    stop_file = Path(cfg.data_root) / "smc" / STOP_FILE
    stop_file.parent.mkdir(parents=True, exist_ok=True)
    if not (a.jetzt or a.rueckblick):
        from beobachtung_ausfuehren import single_instance
        lock = single_instance(Path(cfg.data_root) / "smc" / "smc.lock")
        if lock is None:
            print("Die SMC-Signale laufen bereits in einem anderen Fenster – kein zweiter Start.")
            return 3
    client = connect(cfg.terminal_path or cfg0.terminal_path)
    try:
        if a.rueckblick:
            rueckblick(client.mt5, cfg, a.rueckblick, cfg.data_root)
            return 0
        bot = SignalBot(client.mt5, cfg, cfg.data_root)
        bot.warmup()
        if a.jetzt:
            s = bot.engine.active
            print(text("bereit" if s and s.status == "wartend" else "signal", s, cfg) if s else
                  "Gerade kein aktives Setup – der Bot wartet auf Sweep, MSS und FVG.")
            return 0
        print(f"SMC-Signale {cfg.symbol} M5 – Pflichtpunkte: {', '.join(cfg.pflicht)}. Nur Meldungen, KEINE Orders.")
        stop_file.unlink(missing_ok=True)
        while not stop_file.exists():
            try:
                bot.tick()
            except Exception as e:                                   # noqa: BLE001 – weiterlaufen
                print(f"{time.strftime('%H:%M:%S')}  FEHLER: {e!r}")
            if a.einmal:
                break
            time.sleep(TICK_S)
        stop_file.unlink(missing_ok=True)
        print("Beendet.")
        return 0
    except KeyboardInterrupt:
        print("\nBeendet (Strg+C).")
        return 0
    finally:
        client.shutdown()


if __name__ == "__main__":
    sys.exit(main())
