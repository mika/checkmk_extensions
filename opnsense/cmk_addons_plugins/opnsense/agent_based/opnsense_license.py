#!/usr/bin/env python3
"""OPNsense Business Edition license expiry.

The agent reads product.product_license from core/firmware/info (cached,
refreshed every few hours), e.g.:
    {"product_id": "opnsense-business",
     "license": {"valid_to": "2030-08-29"}, "fetched": 1797615107}
Community Edition has no product_license: no service is discovered.
"""
import json
import time
from datetime import datetime, timedelta

from cmk.agent_based.v2 import (
    AgentSection,
    CheckPlugin,
    Result,
    Service,
    State,
    check_levels,
    render,
)

# Warn if refreshing fails and the cached license data is older than this.
MAX_DATA_AGE_S = 86400


def parse_opnsense_license(string_table):
    if not string_table:
        return {}
    try:
        data = json.loads(string_table[0][0])
    except (ValueError, IndexError):
        return {}
    return data if isinstance(data, dict) else {}


agent_section_opnsense_license = AgentSection(
    name="opnsense_license",
    parse_function=parse_opnsense_license,
)


def _valid_to(section):
    lic = section.get("license")
    if isinstance(lic, dict):
        return lic.get("valid_to")
    return None


def _expiry_ts(valid_to):
    """End of the valid_to day (local time) as epoch, or None."""
    try:
        day = datetime.strptime(str(valid_to)[:10], "%Y-%m-%d")
    except ValueError:
        return None
    return (day + timedelta(days=1)).timestamp()


def discover_opnsense_license(section):
    if _valid_to(section):
        yield Service()


def check_opnsense_license(params, section):
    now = time.time()
    valid_to = _valid_to(section)
    if not valid_to:
        yield Result(state=State.UNKNOWN,
                     summary="No license information%s"
                     % (": %s" % section["error"] if section.get("error") else ""))
        return

    expiry = _expiry_ts(valid_to)
    if expiry is None:
        yield Result(state=State.UNKNOWN,
                     summary="Cannot parse license end date %r" % valid_to)
        return

    yield Result(state=State.OK, summary="Valid until %s" % valid_to)
    remaining = expiry - now
    if remaining <= 0:
        yield Result(state=State.CRIT,
                     summary="License expired %s ago"
                     % render.timespan(-remaining))
    else:
        yield from check_levels(
            remaining,
            levels_lower=params.get("levels_remaining"),
            render_func=render.timespan,
            label="Remaining",
        )

    if section.get("product_id"):
        yield Result(state=State.OK, notice="Product: %s" % section["product_id"])
    age = max(0, now - (section.get("fetched") or 0))
    yield Result(state=State.OK,
                 notice="License data read from OPNsense %s ago"
                 % render.timespan(age))
    if section.get("error"):
        # The last known end date is still shown; only complain once it
        # is clearly stale (the agent retries every 15 minutes).
        text = "Refreshing license data failed: %s" % section["error"]
        if age > MAX_DATA_AGE_S:
            yield Result(state=State.WARN, summary=text)
        else:
            yield Result(state=State.OK, notice=text)


check_plugin_opnsense_license = CheckPlugin(
    name="opnsense_license",
    service_name="OPNsense License",
    discovery_function=discover_opnsense_license,
    check_function=check_opnsense_license,
    check_default_parameters={
        "levels_remaining": ("fixed", (30 * 86400.0, 14 * 86400.0)),
    },
    check_ruleset_name="opnsense_license",
)
