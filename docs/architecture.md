# Architecture — Soroban Upgrade Watchtower

**Context:** Stellar testnet (mainnet-ready design). The registry contract
stores attestations; the off-chain watcher acts as the oracle that observes
executable hashes via RPC.

## 1. Registry contract (`contracts/watchtower/`, Rust / soroban-sdk 23)

- Persistent storage: `admin`, `watcher`, registrations and attestations
  keyed by target contract address, with TTL extension on writes.
- `Registration`: `enabled`, `label`, `registered_at_ledger`.
- `Attestation`: `wasm_hash: BytesN<32>`, `observed_ledger`,
  `submitted_at_ledger`, `watcher`.
- Public functions:
  - `initialize(admin, watcher)` — succeeds exactly once.
  - `register(target, label)` / `unregister(target)` / `set_watcher(new)` —
    admin auth required.
  - `attest(target, wasm_hash, observed_ledger)` — watcher auth required;
    target must be registered and enabled; `observed_ledger` may not move
    backwards; re-attesting the same hash is idempotent.
  - `get_registration(target)`, `get_attestation(target)` — public getters.
- Events: `registered`, `unregistered`, `watcher_changed`, `attested`
  (target, hash, observed ledger) — indexable by explorers and alert bots.
- Errors: `AlreadyInitialized`, `NotInitialized`, `Unauthorized`, `NotFound`,
  `TargetDisabled`, `InvalidLedger`, `InvalidHash`, `NoChange`.
- The registry never calls RPC: it records the watcher's signed claim.
  Soroban contracts cannot read another contract's Wasm hash on-chain, so
  attestation trust = watcher-key trust (rotatable via `set_watcher`).

## 2. Demo target (`contracts/demo/`)

Minimal upgradeable contract: `version()` returns 1, or 2 when built with
`--features v2` (different Wasm hash). Admin-only
`upgrade(new_wasm_hash)` swaps the executable in place via
`env.deployer().update_current_contract_wasm(...)` — same contract ID, new
code, exactly the silent-upgrade scenario Watchtower detects.

## 3. Watcher (`watcher/watcher.py`, Python stdlib only)

- Config: RPC URL, registry ID, target list, signer identity, poll interval.
- For each target, hand-builds the `LedgerKey::ContractData` XDR with the
  `LedgerKeyContractInstance` key and calls Stellar RPC `getLedgerEntries`.
- Decodes the returned `ContractInstance` XDR and reads `executable`;
  a Wasm executable yields the 32-byte `wasm_hash`; non-Wasm executables
  (e.g. Stellar Asset Contracts) are reported, never treated as "unchanged".
- Diffs against a JSON state file: first sight attests a baseline; a changed
  hash raises an alert (old/new hash, ledger) and submits `attest` with the
  required `observed_ledger`; failures retry without duplicating alerts.

## 4. End-to-end deploy/demo (`scripts/deploy_testnet.py`)

Uses stellar-sdk (no Stellar CLI needed): friendbot-funds admin + watcher,
uploads registry + demo v1 + demo v2 Wasms, creates both contracts,
initializes, registers the demo, attests the baseline, upgrades the demo to
v2 in place, proves the watcher detects the hash change, attests the new
hash, and reads back `get_attestation` + `version() == 2`. Public results go
to `deployment.json` + `ui/data.json`; secret keys stay in gitignored
`hidden/keys.json` and are never printed.

## 5. Risks and limitations

- Public RPC may rate-limit or prune entries; read failures must alert,
  never silently pass as "no change".
- A Wasm hash identifies the executable — not source code, audit status, or
  behavior. Pair attestations with verified-source registries for full trust.
- Single-watcher trust is the main limitation; the roadmap is multiple
  independent watchers with quorum attestations.
