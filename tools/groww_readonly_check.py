"""Read-only Groww connectivity check, run by the owner (never by an AI assistant).

It authenticates with credentials from Keychain and calls only read endpoints:
user profile, margins, positions, holdings and today's CASH orders. It cannot
place, modify or cancel orders: the adapter refuses those in this build.

Output is a summary: counts and capability flags. Money amounts are hidden
unless ``--show-amounts`` is given. Personal identifiers are never printed.

Before running, store credentials (the command prompts; nothing lands in shell history):

    # Option A - today's access token from Groww's Trading APIs page:
    security add-generic-password -s growalgo -a GROWW_ACCESS_TOKEN -U -w
    # Option B - API key + secret (approve the key on Groww's page each day):
    security add-generic-password -s growalgo -a GROWW_API_KEY -U -w
    security add-generic-password -s growalgo -a GROWW_API_SECRET -U -w

Run:  uv run python tools/groww_readonly_check.py [--auth approval] [--show-amounts]
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from growalgo.broker.errors import BrokerError
from growalgo.broker.groww.factory import GrowwAuthMethod, open_groww_broker
from growalgo.config.settings import Settings
from growalgo.domain.trading import Segment
from growalgo.security.redaction import RedactingFilter, redact
from growalgo.security.secrets import KeychainSecretProvider


async def run(auth: GrowwAuthMethod, show_amounts: bool) -> int:
    async with open_groww_broker(KeychainSecretProvider(), auth) as broker:
        try:
            profile = await broker.get_profile()
            print(
                f"profile: NSE={profile.nse_enabled} BSE={profile.bse_enabled} "
                f"DDPI={profile.ddpi_enabled} segments={list(profile.active_segments)}"
            )
            funds = await broker.get_funds()
            cash = f"{funds.available_cash}" if show_amounts else "(hidden; --show-amounts)"
            print(f"funds: available cash {cash}")
            positions = await broker.get_positions()
            holdings = await broker.get_holdings()
            orders = await broker.list_orders(Segment.CASH)
            print(
                f"positions: {len(positions)}  holdings: {len(holdings)}  "
                f"today's CASH orders: {len(orders)}"
            )
        except BrokerError as exc:
            print(f"FAILED: {type(exc).__name__}: {redact(str(exc))}", file=sys.stderr)
            return 1
    print("OK: read-only Groww access works.")
    return 0


def main() -> int:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--auth",
        choices=[m.value for m in GrowwAuthMethod],
        default=settings.groww_auth_method,
    )
    parser.add_argument("--show-amounts", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING)
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactingFilter())
    return asyncio.run(run(GrowwAuthMethod(args.auth), args.show_amounts))


if __name__ == "__main__":
    raise SystemExit(main())
