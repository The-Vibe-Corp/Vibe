"""ANSI-Farbausgabe für die CLI-Schicht (ARCH-004, GH-230).

Die Darstellung gehört nicht in die Domänen- oder Kernmodule. Dieses Modul
enthält nur die Farbtabelle und den Helfer ``col``; es nutzt ausschließlich die
Standardbibliothek und hat beim Import keine Nebenwirkungen.
"""

import sys

C = {
    "g": "\033[32m",
    "r": "\033[31m",
    "y": "\033[33m",
    "b": "\033[1m",
    "d": "\033[2m",
    "0": "\033[0m",
}


def col(c, s, stream=None):
    return f"{C[c]}{s}{C['0']}" if (stream or sys.stdout).isatty() else s
