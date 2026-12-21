# SPDX-FileCopyrightText: 2026 Contributors to pacreporter <https://github.com/digitaltrails/pacreporter>
# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

"""Pacman+AUR update summary: HTML report + desktop notification"""
__version__ = "1.0.0"

from .pacreporter import main

__all__ = ["main"]