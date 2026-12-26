# Soroban Upgrade Watchtower

![Soroban Upgrade Watchtower](assets/logo-1200x630.png)

**One problem, narrowly solved:** upgradeable Soroban contracts can swap
their code in place — same contract ID, new Wasm — and nobody gets told.
Watchtower detects that swap and attests it on-chain, ledger by ledger.

Upgrade transparency for Soroban contracts: a registry contract records signed
Wasm-hash attestations for watched contracts, and an off-chain watcher polls
Stellar RPC for each watched contract's instance executable hash, alerts when
it changes (an upgrade happened), and writes a fresh attestation on-chain.

Built for **Stellar Hacks: Full Orbit**.

## Judge quick check (2 minutes, no setup)

1. **Proof it ran:** registry
   [`CCVVVA…IHQ6O`](https://stellar.expert/explorer/testnet/contract/CCVVVACPEQDL3UCCHA3GLHYRIBNHZTJ3FGVX2I3W5Y42DFD7OS3IHQ6O)
   and demo
   [`CCZGQO…AQKHC`](https://stellar.expert/explorer/testnet/contract/CCZGQOVR64RAOUQRVJV4C2R74RX3NDNDCYYL3UA3UEDWQUTJBO7AQKHC)
   on Stellar testnet — a demo contract was upgraded v1→v2 in place, the
   watcher caught the executable-hash change and attested both hashes.
   **10/10 transactions successful**, ledgers 6395363–6395372, every tx hash
   in [`deployment.json`](deployment.json).
2. **See it:** the static proof UI in [`docs/`](docs/index.html) (GitHub
   Pages-ready) renders the registry, the upgrade alert, and all
   transactions; a 32-second silent captioned video is in
   `demo-video/soroban-upgrade-watchtower-demo.mp4`.
3. **Run the tests:** registry 5/5, demo 1/1, watcher 6/6 — commands under
   [Reproduce](#reproduce) below.

> **An upgrade should never happen silently.** Upgradeable Soroban contracts
> can swap their executable Wasm in place — same contract ID, new code. Users
> and integrators usually find out late, if ever. Watchtower makes every
> upgrade visible and timestamped by ledger: the registry stores the latest
> signed attestation for each target, and every attestation emits an
> `attested` event, so the full history lives in the event/transaction record.

## How it works

```
┌────────────────┐  getLedgerEntries   ┌──────────────────┐
│  Python watcher │ ──────────────────▶ │   Stellar RPC     │
│  (off-chain)    │ ◀────────────────── │  contract instance│
└───────┬────────┘   executable hash    └──────────────────┘
        │ hash changed? → alert
        │ attest(target, wasm_hash, observed_ledger)  [watcher-signed]
        ▼
┌────────────────┐        ┌──────────────────┐
│ Registry        │        │ Watched contract  │
│ (Soroban)       │        │ (any Soroban ID)  │
└────────────────┘        └──────────────────┘
```

1. An admin registers contract IDs to watch in the registry.
2. The watcher polls Stellar RPC, hand-builds the instance `LedgerKey` XDR,
   and decodes each contract's current executable Wasm hash.
3. On first sight it attests a baseline; when the hash changes it raises an
   alert and writes a new signed attestation (hash + observed ledger) into
   the registry, emitting an `attested` event anyone can index.
4. Anyone can read `get_attestation(target)` to see the latest attested hash,
   who attested it, and at which ledger — and compare it with the live hash.

**Honest scope / trust model:** Soroban contracts cannot read another
contract's Wasm hash on-chain, so the registry records the watcher's signed
claim — attestation trust equals watcher-key trust. The watcher key is
rotatable by the admin (`set_watcher`), attestations cannot move backwards
in ledger, and every claim is publicly checkable against RPC. A Wasm hash
identifies the executable; it is not a source-code or audit guarantee.
See `docs/architecture.md`.

**Why not just an explorer?** An explorer shows history on one website.
Watchtower puts a signed, ledger-timestamped attestation where other
contracts, wallets, and indexers can read it programmatically
(`get_attestation(target)`) and where anyone can index the `attested`
events without depending on a single site. The watcher also handles
non-Wasm executables explicitly: a Stellar Asset Contract is recognised as
`stellarAsset`, not silently treated as unchanged.

**Limits, stated plainly:** in this deployment the admin and watcher keys
are different keys run by the same operator, so the role separation is not
yet independent oversight. Registration is admin-only, not permissionless.
An alert is currently a local log/state entry, not a delivered webhook or
message. Registry entries use persistent storage with TTL extension on
write (about 100,000 ledgers, roughly 5-6 days); a production deployment
needs a maintenance job that extends TTL before entries can be archived.
The proven live submit path is `scripts/deploy_testnet.py` (stellar-sdk);
the standalone watcher's Stellar-CLI submit path is unit-tested and
dry-run tested, but has not yet been exercised live on testnet.

## Live testnet proof (2026-12-23)

Full end-to-end run on Stellar **testnet**: deployed the registry and an
upgradeable demo, attested the baseline (v1), upgraded the demo in place to
v2, and the watcher detected the hash change and attested the new hash.
**10/10 transactions successful** (ledgers 6395363–6395372),
`version() == 2` after the upgrade.

| Item | Value |
|---|---|
| Registry contract | [`CCVVVACPEQDL3UCCHA3GLHYRIBNHZTJ3FGVX2I3W5Y42DFD7OS3IHQ6O`](https://stellar.expert/explorer/testnet/contract/CCVVVACPEQDL3UCCHA3GLHYRIBNHZTJ3FGVX2I3W5Y42DFD7OS3IHQ6O) |
| Demo contract | [`CCZGQOVR64RAOUQRVJV4C2R74RX3NDNDCYYL3UA3UEDWQUTJBO7AQKHC`](https://stellar.expert/explorer/testnet/contract/CCZGQOVR64RAOUQRVJV4C2R74RX3NDNDCYYL3UA3UEDWQUTJBO7AQKHC) |
| Demo v1 Wasm hash | `1079e40e24d08d04b70d3cf0a4e880aac6cb2854a8eb19c26cda110e0315d88d` |
| Demo v2 Wasm hash | `5afbf8a7852672e8f4ab629b054627422821006f76346bcce42122cf79d4d8c3` |
| Upgrade detected at ledger | 6395371, attested at 6395372 |

Every transaction hash and explorer link is in
[`deployment.json`](deployment.json); the same data drives the static UI in
`ui/`. A silent captioned demo video is in
`demo-video/soroban-upgrade-watchtower-demo.mp4`.

## Components
- `contracts/watchtower/` — Soroban registry (Rust, soroban-sdk 23):
  initialize / register / unregister / set_watcher / attest / getters,
  admin+watcher auth, events, persistent storage with TTL extension.
- `contracts/demo/` — minimal upgradeable demo target. `version()` returns 1;
  built with `--features v2` it returns 2 (different Wasm hash). Admin-only
  `upgrade(new_wasm_hash)` swaps the executable in place via
  `env.deployer().update_current_contract_wasm(...)`.
- `watcher/watcher.py` — stdlib-only Python watcher: builds the instance
  LedgerKey XDR by hand, calls `getLedgerEntries`, decodes the instance
  executable hash, diffs against a JSON state file, alerts, and submits
  `attest` via Stellar CLI (including the required `observed_ledger`).
- `scripts/deploy_testnet.py` — end-to-end testnet demo using stellar-sdk
  (no stellar CLI needed): friendbot-funds admin+watcher, uploads all three
  Wasms, creates registry + demo, initializes, registers, attests the
  baseline hash, upgrades the demo to v2, proves the watcher detects the
  hash change, attests the new hash, and reads back `get_attestation` +
  `version() == 2`. Writes public results to `deployment.json` + `ui/data.json`.
  Secret keys live only in `hidden/keys.json` (gitignored, never printed).
- `ui/index.html` — static English testnet-proof snapshot UI (not a live
  registry reader) rendering registry, watched demo,
  upgrade alert, and testnet transactions from `ui/data.json`.
- `tests/` — watcher unit tests (strkey, key shape, XDR extraction, alert
  logic, attest command regression).

## Reproduce
```bash
export PATH=$HOME/.cargo/bin:$PATH
# contract tests (registry 5/5, demo 1/1)
(cd contracts/watchtower && cargo test)
(cd contracts/demo && cargo test)
# watcher tests (6/6)
python3 -m unittest discover -s tests -v
# build Wasms
(cd contracts/watchtower && cargo build --target wasm32v1-none --release)
(cd contracts/demo && cargo build --target wasm32v1-none --release)
cp contracts/demo/target/wasm32v1-none/release/watchtower_demo.wasm /tmp/demo_v1.wasm
(cd contracts/demo && cargo build --target wasm32v1-none --release --features v2)
mkdir -p artifacts
cp contracts/demo/target/wasm32v1-none/release/watchtower_demo.wasm artifacts/watchtower_demo_v2.wasm
cp /tmp/demo_v1.wasm contracts/demo/target/wasm32v1-none/release/watchtower_demo.wasm
# deploy + full upgrade-detection demo on TESTNET (friendbot funds only)
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/deploy_testnet.py
# view the UI
python3 -m http.server -d ui 8000   # http://localhost:8000
```

Watcher standalone (dry-run): copy `config/targets.example.json`, then
`python3 watcher/watcher.py --targets config/targets.json --state state.json --interval 0 --dry-run`

## Status (2026-12-23)
- Registry: 5/5 unit tests green, release Wasm 13.7 KB,
  sha256 `5cb75820d78bd0a314d6f9d88a06bdf56b590080ac79315972cf126c0ca2386b`.
- Demo: 1/1 test green (v1 and v2). Wasm sha256 v1
  `1079e40e24d08d04b70d3cf0a4e880aac6cb2854a8eb19c26cda110e0315d88d`,
  v2 `5afbf8a7852672e8f4ab629b054627422821006f76346bcce42122cf79d4d8c3`
  (hashes differ, as required for upgrade detection).
- Watcher: 6/6 unit tests green; previously verified live against testnet RPC
  (instance entry fetched/decoded; native SAC correctly identified as
  stellarAsset, not Wasm). Bugs fixed 2026-12-23: `attest` invocation now
  passes `observed_ledger`; first observation now attests a baseline.
- Deploy script: API-verified offline against stellar-sdk 17.1.0
  (note: in this SDK `scval.to_*` builds values, `scval.from_*` parses them;
  tx status enums compare via `.value`).
- **Testnet run DONE 2026-12-23** (`scripts/deploy_testnet.py`, exit 0):
  registry `CCVVVACPEQDL3UCCHA3GLHYRIBNHZTJ3FGVX2I3W5Y42DFD7OS3IHQ6O`,
  demo `CCZGQOVR64RAOUQRVJV4C2R74RX3NDNDCYYL3UA3UEDWQUTJBO7AQKHC`,
  10/10 txs successful on Horizon (ledgers 6395363–6395372), watcher
  detected the v1→v2 Wasm-hash change and attested both hashes,
  `version() == 2` after upgrade. Full proof in `deployment.json` /
  `ui/data.json`. Friendbot note: it drops connections
  (RemoteDisconnected) yet the funding tx still lands — `ensure_funded`
  now retries with backoff and re-checks Horizon after every failure,
  treating friendbot 400 "already funded" as success.
## Security notes
- No secrets in this repo: testnet keys generated by the deploy script live
  only in `hidden/keys.json`, which is gitignored. Public keys/contract IDs
  in `deployment.json` are safe to share.
- Admin-only: `register` / `unregister` / `set_watcher`. Watcher-only:
  `attest`, and only for registered, enabled targets.
- `attest` rejects a backwards `observed_ledger`; re-attesting the same hash
  is idempotent.

## Roadmap
- Multiple independent watchers + quorum attestations (reduce single-key trust).
- Webhook/Telegram/email alert channels and a public attestation explorer.
- Mainnet deployment with a hosted watcher for popular upgradeable contracts.

## License
MIT — see [LICENSE](LICENSE).
