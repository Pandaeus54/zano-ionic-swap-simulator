"""Zano Ionic Swap Simulator.

A read-only pre-trade simulator for Zano Trade (Ionic Swaps): given a
pair and an amount, it walks the public standing-offer book and
returns a receipt (fill walk, effective price, price impact, depth
share, staleness, crossed-book status) before any wallet is
connected. It never executes a swap, never asks for a seed or a
private key, and never mints anything.
"""

__version__ = "0.1.0"
