"""
Enrichers: small plug-ins that each answer one question about a trade, a position or the whole portfolio.
Add one by creating a module under trade/, position/ or portfolio/ with a class decorated with @register.
"""

from .base import Context, Enricher, Level, Results, all_enrichers, register
from .runner import run_enrichers

__all__ = ["Context", "Enricher", "Level", "Results", "all_enrichers", "register", "run_enrichers"]
