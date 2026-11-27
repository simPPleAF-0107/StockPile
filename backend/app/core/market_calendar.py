"""
ArthNex AI — Market Calendar for Indian Exchanges

NSE/BSE trading hours, holidays, and session utilities.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Optional
import zoneinfo


IST = zoneinfo.ZoneInfo("Asia/Kolkata")

# NSE market hours
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)
PRE_OPEN_START = time(9, 0)
PRE_OPEN_END = time(9, 15)

# Known NSE holidays (2024-2027) — update annually
# Format: set of date objects
NSE_HOLIDAYS = {
    # 2024
    date(2024, 1, 26), date(2024, 3, 25), date(2024, 3, 29),
    date(2024, 4, 11), date(2024, 4, 14), date(2024, 4, 17),
    date(2024, 4, 21), date(2024, 5, 1), date(2024, 5, 23),
    date(2024, 6, 17), date(2024, 7, 17), date(2024, 8, 15),
    date(2024, 10, 1), date(2024, 10, 2), date(2024, 10, 12),
    date(2024, 11, 1), date(2024, 11, 15), date(2024, 12, 25),
    # 2025
    date(2025, 1, 26), date(2025, 2, 26), date(2025, 3, 14),
    date(2025, 3, 31), date(2025, 4, 10), date(2025, 4, 14),
    date(2025, 4, 18), date(2025, 5, 1), date(2025, 8, 15),
    date(2025, 8, 27), date(2025, 10, 2), date(2025, 10, 21),
    date(2025, 10, 22), date(2025, 11, 5), date(2025, 12, 25),
    # 2026
    date(2026, 1, 26), date(2026, 2, 17), date(2026, 3, 20),
    date(2026, 3, 30), date(2026, 4, 3), date(2026, 4, 14),
    date(2026, 5, 1), date(2026, 5, 13), date(2026, 7, 7),
    date(2026, 8, 15), date(2026, 8, 17), date(2026, 10, 2),
    date(2026, 10, 10), date(2026, 10, 12), date(2026, 10, 25),
    date(2026, 11, 25), date(2026, 12, 25),
    # 2027
    date(2027, 1, 26), date(2027, 3, 11), date(2027, 3, 22),
    date(2027, 3, 26), date(2027, 4, 14), date(2027, 5, 1),
    date(2027, 5, 2), date(2027, 5, 14), date(2027, 6, 26),
    date(2027, 8, 15), date(2027, 10, 2), date(2027, 10, 29),
    date(2027, 11, 15), date(2027, 12, 25),
}


class IndianMarketCalendar:
    """NSE/BSE market calendar and session utilities."""

    def is_trading_day(self, d: date) -> bool:
        """Check if a date is a trading day (not weekend or holiday)."""
        if d.weekday() >= 5:  # Saturday=5, Sunday=6
            return False
        if d in NSE_HOLIDAYS:
            return False
        return True

    def next_trading_day(self, d: date) -> date:
        """Get the next trading day after the given date."""
        current = d + timedelta(days=1)
        while not self.is_trading_day(current):
            current += timedelta(days=1)
        return current

    def previous_trading_day(self, d: date) -> date:
        """Get the previous trading day before the given date."""
        current = d - timedelta(days=1)
        while not self.is_trading_day(current):
            current -= timedelta(days=1)
        return current

    def trading_days_between(self, start: date, end: date) -> list[date]:
        """Get all trading days between start and end (inclusive)."""
        days = []
        current = start
        while current <= end:
            if self.is_trading_day(current):
                days.append(current)
            current += timedelta(days=1)
        return days

    def trading_days_count(self, start: date, end: date) -> int:
        """Count trading days between start and end."""
        return len(self.trading_days_between(start, end))

    def is_market_open(self) -> bool:
        """Check if the market is currently open."""
        now = datetime.now(IST)
        if not self.is_trading_day(now.date()):
            return False
        current_time = now.time()
        return MARKET_OPEN <= current_time <= MARKET_CLOSE

    def market_status(self) -> dict:
        """Get current market status."""
        now = datetime.now(IST)
        d = now.date()
        t = now.time()

        if not self.is_trading_day(d):
            next_td = self.next_trading_day(d)
            return {
                "status": "CLOSED",
                "reason": "Weekend" if d.weekday() >= 5 else "Holiday",
                "next_open": next_td.isoformat(),
            }

        if t < PRE_OPEN_START:
            return {"status": "PRE_MARKET", "opens_at": "09:00"}
        elif t < MARKET_OPEN:
            return {"status": "PRE_OPEN_SESSION", "opens_at": "09:15"}
        elif t <= MARKET_CLOSE:
            return {"status": "OPEN", "closes_at": "15:30"}
        else:
            next_td = self.next_trading_day(d)
            return {
                "status": "CLOSED",
                "reason": "After hours",
                "next_open": next_td.isoformat(),
            }
