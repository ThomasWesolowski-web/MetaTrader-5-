# SMC-Signale – Checkliste abwarten, dann Signal

Der Bot beobachtet Gold (XAUUSD) auf M5 und wartet, bis **alle Punkte der Setup-Checkliste** erfüllt sind.
Erst dann kommt ein Signal in deine Telegram-„Gespeicherten Nachrichten“.

**Es werden KEINE Orders gesendet** – weder auf dem Demo- noch auf dem Live-Konto. Der Bot liest nur Kurse aus
dem offenen MT5. Ob und wie du handelst, entscheidest du selbst.

Die Regeln sind eine eigene Umsetzung der allgemeinen ICT/SMC-Begriffe, kein Nachbau eines bestimmten Indikators.

## Die Checkliste (Beispiel Verkauf, Kauf spiegelbildlich)

| Punkt | Was der Bot prüft |
|---|---|
| Liquidity Sweep | Eine Kerze sticht über ein Hoch, auf dem Liquidität liegt (Vortageshoch, Asien-Hoch 20–24 Uhr NY, London-Hoch 2–5 Uhr NY, nicht abgeholtes H1-Hoch), und schließt binnen 3 Kerzen wieder darunter. |
| HTF PDA Delivery | Die Spitze des Sweeps läuft in eine offene **Bear-FVG auf H1 oder H4**, die schon vorher da war. |
| MSS | Binnen 1 Stunde schließt eine Kerze unter dem letzten M5-Tief vor der Spitze (Market Structure Shift). |
| First Presented FVG | Die **erste** Bear-FVG im Abverkauf nach der Spitze (Lücke zwischen Kerze 1 und 3). |
| Macro Window | Sweep oder MSS liegen in einem ICT-Macro-Fenster (New-Yorker Zeit, z. B. 9:50–10:10 = 15:50–16:10 deutscher Zeit). |
| Volume Influx | Das höchste Tick-Volumen im Abverkauf ist mindestens 1,5-mal so hoch wie der Schnitt der 20 Kerzen davor. |
| Limit Entry | Limit in der Mitte der FVG, Stop knapp über der Sweep-Spitze, Abstand 0,5 bis 6 ATR. |
| Clear Targets | Unter dem Einstieg liegt ein Ziel mit mindestens **2 R**: offene FVG auf M15/M30 („15M FVG“, „30M FVG“), ein nicht abgeholtes M5-Tief („IRL“) oder ein Liquiditätsniveau. |
| Limit Filled | Der Kurs kommt binnen 2 Stunden an das Limit zurück, ohne vorher Ziel 1 zu erreichen. |

## Welche Meldungen kommen

1. **🟡 Setup bereit** – alles erfüllt außer „Limit Filled“. Mit Limit, Stop, Zielen und der Checkliste.
2. **🎯 SMC-SIGNAL** – das Limit wurde gefüllt, jetzt sind alle Pflichtpunkte ✅.
3. **🟢/🔴 beendet** – Ziel 1 oder Stop erreicht (mit Ergebnis in R), oder **⚪ verfallen**, wenn das Limit nicht gefüllt wurde.

Abschalten kannst du 1. und 3. in `smc.toml` (`melde_bereit`, `melde_ergebnis`).

## Einrichten – Schritt für Schritt

1. Neueste Version holen: Im Ordner `C:\Users\Cora\MetaTrader-5-` wie gewohnt aktualisieren und **INSTALLIEREN.bat** doppelklicken.
2. MetaTrader 5 öffnen und eingeloggt lassen (Vantage live reicht – es wird nur gelesen).
3. Die **Telegram-Signale** müssen laufen, denn sie schicken die Meldungen in Telegram.
4. Probe: Eingabeaufforderung im Ordner `C:\Trading\TradingBot` öffnen und eingeben:
   `.venv\Scripts\python.exe smc_signale.py --test-meldung`
   → In Telegram „Gespeicherte Nachrichten“ erscheint eine Probe-Meldung.
5. Starten: **Trading starten** (Desktop) startet die SMC-Signale automatisch mit (Fenster „Trading - SMC-Signale“).
   Oder einzeln: **SMC_START.bat** doppelklicken.
6. Beenden: **Trading stoppen** oder im Fenster Strg+C.

Weitere Befehle (im Ordner `C:\Trading\TradingBot`):

- `.venv\Scripts\python.exe smc_signale.py --jetzt` – zeigt das aktuelle Setup mit Checkliste
- `.venv\Scripts\python.exe smc_signale.py --rueckblick 120` – spielt die Regeln auf den letzten 120 Tagen durch
- **ZEITMASCHINE.bat**, Taste **7** – voller Bericht mit Kosten, Monte Carlo und Ruin-Risiko

## Einstellungen (smc.toml)

- `pflicht` – welche Punkte Pflicht sind. Standard: alle acht. Nimmst du einen Punkt heraus, wird er weiter
  mit ✅/❌ angezeigt, verhindert das Signal aber nicht mehr.
- `symbol` – Name beim Broker, z. B. `"XAUUSD"` oder `"XAUUSD.r"`.
- `terminal_pfad` – welches MT5 gelesen wird (leer = das zuletzt genutzte).
- `[macro] fenster` – die Macro-Zeiten in New-Yorker Zeit.
- `[ziele] min_crv` – Mindest-Chance/Risiko für „Clear Targets“ (Standard 2).

## Was die Zeitmaschine dazu sagt (Stand 7.12.2026)

Gerechnet auf deinen echten Gold-M5-Kerzen vom 17.07.2025 bis 25.11.2026, 0,01 Lot, Kosten „konservativ“:

| Pflichtpunkte | Signale | Gewinnrate | Ergebnis |
|---|---|---|---|
| alle 8 | 1 | – | +4 $ (zu wenige für ein Urteil) |
| ohne Macro und Volumen | 39 | 31 % | −64 $, Rückgang 53 % |
| nur Sweep, FVG, Limit, Ziele | 96 | 26 % | −341 $ |

Mit allen acht Pflichtpunkten kommt in 16 Monaten nur **ein einziges Signal** – die Punkte zusammen sind sehr
selten. Lockert man sie, kommen mehr Signale, aber auf diesen Daten **ohne Vorteil nach Kosten**. Deshalb: erst
beobachten, nicht blind handeln.
