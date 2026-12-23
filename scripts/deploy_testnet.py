#!/usr/bin/env python3
"""End-to-end Stellar TESTNET demo for the Soroban Upgrade Watchtower.

Testnet only. No mainnet, no real funds: admin/watcher accounts are funded
by friendbot. Secret keys live ONLY in hidden/keys.json (gitignored) and
are never printed. Public results (contract IDs, Wasm hashes, tx hashes,
explorer links) go to deployment.json and ui/data.json.

Flow:
  1. fund admin + watcher via friendbot (if needed)
  2. upload registry Wasm, demo v1 Wasm, demo v2 Wasm
  3. create registry + demo contracts, initialize, register(demo)
  4. watcher reads demo instance Wasm hash from RPC, attests baseline
  5. admin upgrades demo in place to v2
  6. watcher re-reads, detects the hash change, attests the new hash
  7. read back get_attestation + demo version() as proof

Requires: pip install stellar-sdk (see requirements.txt)
Run:      .venv/bin/python scripts/deploy_testnet.py
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "watcher"))
import watcher as watcher_mod  # noqa: E402

from stellar_sdk import Keypair, Network, SorobanServer, TransactionBuilder, scval, xdr  # noqa: E402

RPC_URL = "https://soroban-testnet.stellar.org"
HORIZON = "https://horizon-testnet.stellar.org"
FRIENDBOT = "https://friendbot.stellar.org"
PASSPHRASE = Network.TESTNET_NETWORK_PASSPHRASE
EXPLORER = "https://stellar.expert/explorer/testnet"

REGISTRY_WASM = ROOT / "contracts/watchtower/target/wasm32v1-none/release/watchtower_registry.wasm"
DEMO_V1_WASM = ROOT / "contracts/demo/target/wasm32v1-none/release/watchtower_demo.wasm"
DEMO_V2_WASM = ROOT / "artifacts/watchtower_demo_v2.wasm"
KEYS_FILE = ROOT / "hidden/keys.json"
DEPLOYMENT_FILE = ROOT / "deployment.json"
UI_DATA_FILE = ROOT / "ui/data.json"

server = SorobanServer(RPC_URL)
tx_log: list[dict] = []


def load_or_create_keys() -> dict[str, Keypair]:
    KEYS_FILE.parent.mkdir(parents=True, exist_ok=True)
    if KEYS_FILE.exists():
        raw = json.loads(KEYS_FILE.read_text())
        return {name: Keypair.from_secret(secret) for name, secret in raw.items()}
    keys = {"admin": Keypair.random(), "watcher": Keypair.random()}
    KEYS_FILE.write_text(json.dumps({n: k.secret for n, k in keys.items()}, indent=2))
    KEYS_FILE.chmod(0o600)
    return keys


def _account_exists(pub: str) -> bool:
    """Horizon is the source of truth for classic account existence."""
    req = urllib.request.Request(
        f"{HORIZON}/accounts/{pub}", headers={"User-Agent": "Mozilla/5.0"}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def ensure_funded(kp: Keypair, name: str) -> None:
    if _account_exists(kp.public_key):
        print(f"{name} {kp.public_key} already funded")
        return
    # Friendbot is flaky (403 / RemoteDisconnected observed 2026-12-23, yet
    # the funding tx still landed). Retry with backoff and ALWAYS re-check
    # Horizon after a failure before retrying: a 400 "already funded" or a
    # visible account means success, not an error.
    last_err: Exception | None = None
    for attempt in range(1, 7):
        print(f"funding {name} {kp.public_key} via friendbot (attempt {attempt}) ...")
        req = urllib.request.Request(
            f"{FRIENDBOT}/?addr={kp.public_key}",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                r.read()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 400 and "already funded" in body:
                print(f"{name}: friendbot says already funded")
            else:
                last_err = RuntimeError(f"friendbot HTTP {e.code}: {body[:200]}")
                print(f"{name}: {last_err}")
        except Exception as e:  # RemoteDisconnected, timeouts, resets
            last_err = e
            print(f"{name}: friendbot connection error: {e!r}")
        for _ in range(15):
            if _account_exists(kp.public_key):
                print(f"{name} funded")
                return
            time.sleep(2)
        time.sleep(min(5 * attempt, 30))
    raise RuntimeError(f"{name} account not funded after retries: {last_err!r}")


def return_value(get_tx) -> xdr.SCVal | None:
    if not get_tx.result_meta_xdr:
        return None
    meta = xdr.TransactionMeta.from_xdr(get_tx.result_meta_xdr)
    soroban_meta = None
    for attr in ("v3", "v4"):
        part = getattr(meta, attr, None)
        if part is not None and getattr(part, "soroban_meta", None) is not None:
            soroban_meta = part.soroban_meta
            break
    return soroban_meta.return_value if soroban_meta else None


def submit(label: str, source: Keypair, build_op) -> tuple[str, xdr.SCVal | None, int]:
    """Build one Soroban op, prepare (simulate+assemble), sign, send, poll."""
    account = server.load_account(source.public_key)
    builder = TransactionBuilder(account, PASSPHRASE, base_fee=1000)
    build_op(builder)
    tx = builder.set_timeout(300).build()
    tx = server.prepare_transaction(tx)
    tx.sign(source)
    sent = server.send_transaction(tx)
    if sent.status.value not in ("PENDING", "DUPLICATE"):
        raise RuntimeError(f"{label}: send status {sent.status} {sent.error_result_xdr}")
    result = server.poll_transaction(sent.hash, max_attempts=60)
    if result.status.value != "SUCCESS":
        raise RuntimeError(f"{label}: tx {sent.hash} status {result.status}")
    print(f"{label}: tx {sent.hash} ledger {result.ledger}")
    tx_log.append(
        {"step": label, "tx": sent.hash, "ledger": result.ledger,
         "explorer": f"{EXPLORER}/tx/{sent.hash}"}
    )
    return sent.hash, return_value(result), result.ledger


def upload_wasm(label: str, source: Keypair, path: Path) -> str:
    wasm = path.read_bytes()
    expected = hashlib.sha256(wasm).hexdigest()
    _, rv, _ = submit(label, source, lambda b: b.append_upload_contract_wasm_op(wasm))
    on_chain = scval.from_bytes(rv).hex() if rv is not None else expected
    if on_chain != expected:
        raise RuntimeError(f"{label}: wasm hash mismatch {on_chain} != {expected}")
    print(f"{label}: wasm hash {expected} ({len(wasm)} bytes)")
    return expected


def create_contract(label, source, wasm_hash_hex, constructor_args=None) -> str:
    _, rv, _ = submit(
        label, source,
        lambda b: b.append_create_contract_op(
            bytes.fromhex(wasm_hash_hex), source.public_key,
            constructor_args=constructor_args,
        ),
    )
    contract_id = scval.from_address(rv).address
    print(f"{label}: contract {contract_id}")
    return contract_id


def invoke(label, source, contract_id, fn, params=None):
    return submit(
        label, source,
        lambda b: b.append_invoke_contract_function_op(contract_id, fn, params or []),
    )


def simulate_read(contract_id: str, fn: str, params, source_pub: str):
    account = server.load_account(source_pub)
    tx = (
        TransactionBuilder(account, PASSPHRASE, base_fee=1000)
        .append_invoke_contract_function_op(contract_id, fn, params)
        .set_timeout(60)
        .build()
    )
    sim = server.simulate_transaction(tx)
    if sim.error:
        raise RuntimeError(f"simulate {fn}: {sim.error}")
    return sim.results[0].xdr if sim.results else None


def observe_demo_hash(demo_id: str) -> tuple[str, int]:
    """Use the real watcher code path to read the instance Wasm hash."""
    key = watcher_mod.build_instance_ledger_key_xdr(demo_id)
    entry, latest = watcher_mod._rpc_get_ledger_entry(RPC_URL, key)
    if entry is None:
        raise RuntimeError("demo instance entry not found on RPC")
    import base64

    wasm_hash = watcher_mod.extract_wasm_hash_from_entry_xdr(base64.b64decode(entry["xdr"]))
    return wasm_hash, int(latest or entry.get("lastModifiedLedgerSeq") or 0)


def main() -> int:
    for p in (REGISTRY_WASM, DEMO_V1_WASM, DEMO_V2_WASM):
        if not p.exists():
            print(f"missing wasm: {p}\nBuild first (see README).", file=sys.stderr)
            return 1

    keys = load_or_create_keys()
    admin, watcher_kp = keys["admin"], keys["watcher"]
    ensure_funded(admin, "admin")
    ensure_funded(watcher_kp, "watcher")

    registry_hash = upload_wasm("upload registry wasm", admin, REGISTRY_WASM)
    demo_v1_hash = upload_wasm("upload demo v1 wasm", admin, DEMO_V1_WASM)
    demo_v2_hash = upload_wasm("upload demo v2 wasm", admin, DEMO_V2_WASM)
    if demo_v1_hash == demo_v2_hash:
        raise RuntimeError("demo v1 and v2 wasm hashes are identical; v2 build is wrong")

    registry_id = create_contract("create registry", admin, registry_hash)
    demo_id = create_contract(
        "create demo", admin, demo_v1_hash,
        constructor_args=[scval.to_address(admin.public_key)],
    )

    invoke("initialize registry", admin, registry_id, "initialize",
           [scval.to_address(admin.public_key), scval.to_address(watcher_kp.public_key)])
    invoke("register demo target", admin, registry_id, "register",
           [scval.to_address(demo_id), scval.to_symbol("demo")])

    # Baseline: watcher observes v1 hash and attests it.
    baseline_hash, baseline_ledger = observe_demo_hash(demo_id)
    print(f"watcher baseline: {baseline_hash} @ ledger {baseline_ledger}")
    if baseline_hash != demo_v1_hash:
        raise RuntimeError("baseline hash != demo v1 wasm hash")
    invoke("attest baseline (watcher)", watcher_kp, registry_id, "attest",
           [scval.to_address(demo_id), scval.to_bytes(bytes.fromhex(baseline_hash)),
            scval.to_uint32(baseline_ledger)])

    # The upgrade event.
    invoke("upgrade demo to v2 (admin)", admin, demo_id, "upgrade",
           [scval.to_bytes(bytes.fromhex(demo_v2_hash))])

    # Watcher must detect the change and attest the new hash.
    new_hash, new_ledger = observe_demo_hash(demo_id)
    print(f"watcher after upgrade: {new_hash} @ ledger {new_ledger}")
    if not watcher_mod.decide_alert(baseline_hash, new_hash):
        raise RuntimeError("watcher did NOT detect the upgrade")
    if new_hash != demo_v2_hash:
        raise RuntimeError("post-upgrade hash != demo v2 wasm hash")
    invoke("attest upgrade (watcher)", watcher_kp, registry_id, "attest",
           [scval.to_address(demo_id), scval.to_bytes(bytes.fromhex(new_hash)),
            scval.to_uint32(new_ledger)])

    # Read back proof.
    att_xdr = simulate_read(registry_id, "get_attestation",
                            [scval.to_address(demo_id)], admin.public_key)
    version_xdr = simulate_read(demo_id, "version", [], admin.public_key)
    version = scval.from_uint32(xdr.SCVal.from_xdr(version_xdr)) if version_xdr else None
    print(f"demo version() after upgrade: {version}")
    if version != 2:
        raise RuntimeError("demo version() != 2 after upgrade")

    deployment = {
        "network": "testnet",
        "rpc": RPC_URL,
        "admin": admin.public_key,
        "watcher": watcher_kp.public_key,
        "registry_contract": registry_id,
        "demo_contract": demo_id,
        "registry_wasm_hash": registry_hash,
        "demo_v1_wasm_hash": demo_v1_hash,
        "demo_v2_wasm_hash": demo_v2_hash,
        "baseline": {"wasm_hash": baseline_hash, "observed_ledger": baseline_ledger},
        "upgrade_alert": {
            "type": "wasm_upgrade", "id": demo_id, "label": "demo",
            "previous_wasm_hash": baseline_hash, "wasm_hash": new_hash,
            "observed_ledger": new_ledger,
        },
        "demo_version_after_upgrade": version,
        "attestation_xdr": att_xdr,
        "transactions": tx_log,
        "explorer": {
            "registry": f"{EXPLORER}/contract/{registry_id}",
            "demo": f"{EXPLORER}/contract/{demo_id}",
        },
    }
    DEPLOYMENT_FILE.write_text(json.dumps(deployment, indent=2) + "\n")
    UI_DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    UI_DATA_FILE.write_text(json.dumps(deployment, indent=2) + "\n")
    print(json.dumps(deployment, indent=2))
    print("OK: deployment.json + ui/data.json written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
