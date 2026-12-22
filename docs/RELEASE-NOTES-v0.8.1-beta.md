# v0.8.1-beta — reliability patch and optional Home Assistant dashboard

This experimental pre-release includes the locally developed November reliability fixes and the previously unreleased optional Home Assistant UI. It is not the experimental v0.9 shadow observer, which is not included. One application, one Modbus writer; EVCC remains solely responsible for EV charging.

## What changed

- **KOSTAL 1040 readback:** a bounded lower (more restrictive) return may be accepted following a second independent read. The allowed lower deviation is the larger of the configured normal tolerance and 2% of the requested cap (the latter capped at 150 W). The upper tolerance is unchanged; out-of-range or failed confirmation remains a fault. This is a local software policy, not a manufacturer guarantee.
- **Transient EVCC power-balance failures:** revoke intelligent permission immediately; pause an existing qualifying planned budget instead of discarding it for a temporary meter inconsistency. Unverified time is debited conservatively at the 20 kW validation limit, capped by the remaining allocation. Recovery requires 60 seconds of stable valid measurements plus all existing forecast, plan, charging and SoC constraints. No new budget is granted during recovery. Other failures remain fail-closed.
- **Wallbox phase-switch offsets:** values from -100 W to 0 W are treated as zero, even when EVCC has not yet cleared its charging flag; positive charging power remains mandatory for an extra budget.
- **Night ledger:** retain the one-positive-allocation rule; a zero-valued ordinary ledger may receive its first positive allocation, but migrated ledger entries (including zero) remain immutable. Existing v0.8.0-beta migration acknowledgements remain valid without rewriting them.
- **Optional integrated HA dashboard:** configure the read-only status export and card, including a safety-reserve helper. Display mode selection does not switch the backend operating mode. No new battery writer. The status bridge accepts both patch versions during upgrades.

## Upgrade from 0.8.0-beta

See [Patch upgrade instructions](https://github.com/DarkMoonPanther/evcc-kostal-battery-guard/blob/v0.8.1-beta/docs/UPGRADE-v0.8.1-beta.md). Disconnect the vehicle, ensure no active guard session or competing controller, back up installed code/unit/config and preserve all current state and ledger files. Do not initialize a new ledger or reinstall as a new host. The service unit name and installation paths stay unchanged. Update any local HA consumers that strictly check the version string. Verify the fresh status and physical operation before relying on the update.

## Validation and limitations

Local Python 3.13 regression run: 140 discovered, 137 passed, 3 optional legacy-parity tests skipped. Offline regression tests include restrictive readback, failure/recovery, migration integrity and optional UI safety. The enhanced behavior has been used on one local G3 installation; neither all firmware/device combinations nor physical power-loss failback are proven. The integrated patch build itself needs a controlled live acceptance check on each installation. The public source contains synthetic/aggregated examples only, not private configs, credentials, raw logs or household ledgers. Existing release tags remain immutable.

Please report anonymized firmware, EVCC version and observed behavior; never include private credentials or identifiable logs.
