"""SMC-Signale: wartet, bis alle Punkte der Setup-Checkliste erfüllt sind, und meldet dann ein Signal (keine Orders).

Beschreibung: docs/smc_signale.md
"""

from .config import PUNKTE, SmcConfig, load
from .erkennung import Engine, Setup

__all__ = ["PUNKTE", "SmcConfig", "load", "Engine", "Setup"]
