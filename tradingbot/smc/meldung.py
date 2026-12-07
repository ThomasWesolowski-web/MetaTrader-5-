"""Texte der SMC-Signale für Telegram ("Gespeicherte Nachrichten") und das Konsolenfenster."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .config import PUNKTE

BERLIN = ZoneInfo("Europe/Berlin")
ZEICHEN = {True: "✅", False: "❌", None: "⏳"}


def uhrzeit(t: int | None) -> str:
    if t is None:
        return "-"
    return datetime.fromtimestamp(t, tz=timezone.utc).astimezone(BERLIN).strftime("%d.%m. %H:%M")


def checkliste(s, pflicht) -> list[str]:
    out = []
    for k, name in PUNKTE.items():
        ok, text = s.checklist.get(k, (False, ""))
        extra = "" if k in pflicht else " (kein Pflichtpunkt)"
        out.append(f"{ZEICHEN[ok if ok is None else bool(ok)]} {name} – {text}{extra}")
    return out


def _kopf(s, symbol: str) -> str:
    z = (f"Ziel 1 {s.ziel1:.2f} ({s.ziel1_name}, {s.crv:.1f} R)" if s.ziel1 is not None else "Ziel 1 –")
    z2 = f" | Ziel 2 {s.ziel2:.2f} ({s.ziel2_name})" if s.ziel2 is not None else ""
    return f"{symbol} {s.side} | Limit {s.entry:.2f} | Stop {s.stop:.2f} | {z}{z2}"


def text(kind: str, s, cfg) -> str:
    symbol, pflicht = cfg.symbol, cfg.pflicht
    if kind == "bereit":
        lines = [f"🟡 SMC-Setup bereit – {symbol} {s.side} (Signal kommt erst, wenn das Limit gefüllt ist)",
                 _kopf(s, symbol), f"erkannt {uhrzeit(s.t_armed)}, Limit gültig bis {uhrzeit(s.t_armed + cfg.limit_gueltig_kerzen * 300)}", ""]
        lines += checkliste(s, pflicht)
    elif kind == "signal":
        lines = [f"🎯 SMC-SIGNAL {symbol} {s.side} – alle Pflichtpunkte erfüllt",
                 _kopf(s, symbol),
                 f"Einstieg {s.fill_px:.2f} um {uhrzeit(s.fill_t)}" if s.fill_px is not None else
                 "Einstieg zum Marktpreis", ""]
        lines += checkliste(s, pflicht)
        lines += ["", "Nur ein Signal – der Bot sendet KEINE Order."]
    elif kind == "abgelaufen":
        lines = [f"⚪ SMC-Setup {symbol} {s.side} verfallen – {s.grund}", _kopf(s, symbol)]
    elif kind == "ende":
        r = s.d * (s.exit_px - s.fill_px) / max(abs(s.fill_px - s.stop), 1e-9)
        icon = "🟢" if r > 0 else "🔴"
        lines = [f"{icon} SMC-Signal {symbol} {s.side} beendet: {s.grund} bei {s.exit_px:.2f} ({r:+.1f} R)",
                 f"Einstieg {s.fill_px:.2f} um {uhrzeit(s.fill_t)}, Ende {uhrzeit(s.exit_t)}"]
    else:  # verworfen
        lines = [f"SMC-Setup {symbol} {s.side} verworfen – {s.grund}", _kopf(s, symbol)] + checkliste(s, pflicht)
    return "\n".join(lines)
