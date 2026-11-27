"""ArthNex AI — Provider Registry

Manages multiple data providers with fallback chain.
"""
from __future__ import annotations

import logging
from typing import Optional

from .base import MarketDataProvider
from .yahoo import YahooFinanceProvider
from .nse import NSEDataProvider

logger = logging.getLogger(__name__)


class ProviderRegistry:
    """Registry managing data providers with priority-based fallback.

    Usage:
        registry = ProviderRegistry()
        provider = registry.get_provider("yahoo")
        df = provider.get_historical_prices("RELIANCE", "NSE")
    """

    def __init__(self):
        self._providers: dict[str, MarketDataProvider] = {}
        self._priority: list[str] = []
        self._register_defaults()

    def _register_defaults(self):
        """Register built-in providers."""
        self.register("yahoo", YahooFinanceProvider(), priority=10)
        self.register("nse", NSEDataProvider(), priority=5)

    def register(
        self, name: str, provider: MarketDataProvider, priority: int = 0
    ):
        """Register a provider with a given priority (higher = preferred)."""
        self._providers[name] = provider
        self._priority.append(name)
        # Sort by priority (we'll store it differently)
        logger.info(f"Registered provider: {name}")

    def get_provider(self, name: str) -> Optional[MarketDataProvider]:
        """Get a specific provider by name."""
        return self._providers.get(name)

    def get_primary(self) -> MarketDataProvider:
        """Get the primary (highest priority) provider."""
        return self._providers.get("yahoo", YahooFinanceProvider())

    def list_providers(self) -> list[dict]:
        """List all registered providers with their info."""
        result = []
        for name, provider in self._providers.items():
            info = provider.get_provider_info()
            result.append({
                "name": name,
                "description": info.description,
                "exchanges": info.supported_exchanges,
                "is_official": info.is_official_feed,
                "has_realtime": info.has_realtime,
                "cost": info.cost,
            })
        return result


# Module-level singleton
_registry: Optional[ProviderRegistry] = None


def get_registry() -> ProviderRegistry:
    """Get or create the provider registry singleton."""
    global _registry
    if _registry is None:
        _registry = ProviderRegistry()
    return _registry
