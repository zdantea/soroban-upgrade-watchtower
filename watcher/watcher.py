#!/usr/bin/env python3
"""Soroban Upgrade Watchtower — Python 3.12, standard library only."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


DEFAULT_RPC = "https://soroban-testnet.stellar.org"

# XDR enum constants used to construct the LedgerKey for a contract instance.
LEDGER_KEY_CONTRACT_DATA = 6
SC_ADDRESS_CONTRACT = 1
SC_VAL_LEDGER_KEY_CONTRACT_INSTANCE = 20

# ContractDataDurability in stellar-xdr: temporary = 0, persistent = 1.
# Contract instances live in persistent storage.
DURABILITY_PERSISTENT = 1

# XDR enum constants used while decoding LedgerEntry and SCVal.
LEDGER_ENTRY_CONTRACT_DATA = 6
SC_VAL_CONTRACT_INSTANCE = 19
SC_CONTRACT_EXECUTABLE_WASM = 0


def _crc16_xmodem(data: bytes) -> int:
    """CRC16-XMODEM, used by Stellar StrKey."""
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def strkey_decode_contract(value: str) -> bytes:
    """Decode a Stellar contract StrKey (C...); return its 32-byte payload."""
    if not isinstance(value, str) or not value.startswith("C"):
        raise ValueError("contract ID must be a C... StrKey")
    try:
        raw = base64.b32decode(value.upper() + "=" * ((8 - len(value) % 8) % 8))
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"invalid contract StrKey base32: {exc}") from exc

    if len(raw) != 35:
        raise ValueError(f"invalid contract StrKey length: expected 35 bytes, got {len(raw)}")
    payload, checksum = raw[:-2], raw[-2:]
    if payload[0] != 16:
        raise ValueError("StrKey version byte is not the contract version (16)")
    expected = _crc16_xmodem(payload).to_bytes(2, "little")
    if checksum != expected:
        raise ValueError("invalid contract StrKey CRC16-XMODEM checksum")
    return payload[1:]


def build_instance_ledger_key_xdr(contract_id: str) -> bytes:
    """Encode LedgerKey{contractData: instance, durability: persistent} as XDR."""
    contract = strkey_decode_contract(contract_id)
    # All fields here are fixed-width 32-bit XDR integers or a fixed opaque[32].
    return b"".join(
        (
            LEDGER_KEY_CONTRACT_DATA.to_bytes(4, "big"),
            SC_ADDRESS_CONTRACT.to_bytes(4, "big"),
            contract,
            SC_VAL_LEDGER_KEY_CONTRACT_INSTANCE.to_bytes(4, "big"),
            DURABILITY_PERSISTENT.to_bytes(4, "big"),
        )
    )


class _XDRReader:
    """Small sequential XDR reader for the SCVal variants needed by this watcher."""

    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def take(self, size: int) -> bytes:
        if size < 0 or self.offset + size > len(self.data):
            raise ValueError("truncated XDR data")
        out = self.data[self.offset : self.offset + size]
        self.offset += size
        return out

    def u32(self) -> int:
        return int.from_bytes(self.take(4), "big")

    def u64(self) -> int:
        return int.from_bytes(self.take(8), "big")

    def opaque(self, fixed_size: int | None = None) -> bytes:
        size = self.u32() if fixed_size is None else fixed_size
        value = self.take(size)
        padding = (-size) % 4
        if padding:
            self.take(padding)
        return value

    def string(self) -> bytes:
        return self.opaque()

    def optional(self, read_value: Any) -> Any | None:
        present = self.u32()
        if present not in (0, 1):
            raise ValueError(f"invalid XDR optional discriminant: {present}")
        return read_value() if present else None

    def address(self) -> None:
        # SCAddress: account(0) carries PublicKey, contract(1) carries Hash.
        kind = self.u32()
        if kind == 0:
            public_key_type = self.u32()
            if public_key_type != 0:  # PublicKeyType::ed25519
                raise ValueError(f"unsupported PublicKey type in SCAddress: {public_key_type}")
            self.take(32)
        elif kind == 1:
            self.take(32)
        else:
            raise ValueError(f"unknown SCAddress discriminant: {kind}")

    def scval(self, depth: int = 0) -> None:
        # The protocol data is recursive; cap recursion to reject malformed input.
        if depth > 128:
            raise ValueError("SCVal nesting exceeds safety limit")
        kind = self.u32()

        if kind in (0, 1):  # bool, void
            if kind == 0:
                value = self.u32()
                if value not in (0, 1):
                    raise ValueError(f"invalid SCVal bool: {value}")
        elif kind == 2:  # error: SCErrorType + enum value
            self.u32()
            self.u32()
        elif kind in (3, 4):  # u32, i32
            self.u32()
        elif kind in (5, 6, 7, 8):  # u64, i64, timepoint, duration
            self.u64()
        elif kind == 9:  # u128
            self.take(16)
        elif kind == 10:  # i128
            self.take(16)
        elif kind == 11:  # u256
            self.take(32)
        elif kind == 12:  # i256
            self.take(32)
        elif kind == 13:  # bytes
            self.opaque()
        elif kind in (14, 15):  # string, symbol
            self.string()
        elif kind == 16:  # vec: optional sequence of SCVal
            def read_vec() -> None:
                count = self.u32()
                if count > 1_000_000:
                    raise ValueError("SCVal vector exceeds safety limit")
                for _ in range(count):
                    self.scval(depth + 1)
            self.optional(read_vec)
        elif kind == 17:  # map: optional sequence of SCMapEntry{key,val}
            def read_map() -> None:
                count = self.u32()
                if count > 1_000_000:
                    raise ValueError("SCVal map exceeds safety limit")
                for _ in range(count):
                    self.scval(depth + 1)
                    self.scval(depth + 1)
            self.optional(read_map)
        elif kind == 18:  # address
            self.address()
        elif kind == SC_VAL_LEDGER_KEY_CONTRACT_INSTANCE:  # no payload
            return
        elif kind == SC_VAL_CONTRACT_INSTANCE:
            self.contract_instance()
        else:
            raise ValueError(f"unsupported SCVal discriminant: {kind}")

    def contract_instance(self) -> bytes | None:
        # SCContractInstance{executable, storage}. Executable is a union:
        # wasm(0) + 32-byte hash, or stellarAsset(1) with no payload.
        executable = self.u32()
        wasm_hash: bytes | None
        if executable == SC_CONTRACT_EXECUTABLE_WASM:
            wasm_hash = self.take(32)
        elif executable == 1:  # SCContractExecutable::stellarAsset
            wasm_hash = None
        else:
            raise ValueError(f"unknown SCContractExecutable discriminant: {executable}")

        # storage is an optional SCMap (sequence of SCMapEntry{key,val}).
        def read_storage() -> None:
            count = self.u32()
            if count > 1_000_000:
                raise ValueError("contract instance storage exceeds safety limit")
            for _ in range(count):
                self.scval(depth=1)
                self.scval(depth=1)

        self.optional(read_storage)
        return wasm_hash


def extract_wasm_hash_from_entry_xdr(entry_xdr: bytes) -> str:
    """Extract the Wasm hash from an XDR LedgerEntry containing contract instance."""
    reader = _XDRReader(entry_xdr)
    # RPC getLedgerEntries returns LedgerEntryData XDR (no lastModifiedLedgerSeq prefix)
    entry_type = reader.u32()
    if entry_type != LEDGER_ENTRY_CONTRACT_DATA:
        raise ValueError(f"LedgerEntry is not ContractData (type {entry_type})")

    ext = reader.u32()  # ContractDataEntry.ext union: v0=0, v1=1
    if ext not in (0, 1):
        raise ValueError(f"unknown ContractDataEntry.ext discriminant: {ext}")
    if ext == 1:
        reader.u32()  # v1 flags

    reader.address()
    reader.scval()  # key
    reader.u32()  # ContractDataDurability
    value_type = reader.u32()
    if value_type != SC_VAL_CONTRACT_INSTANCE:
        raise ValueError(f"ContractData value is not SCV_CONTRACT_INSTANCE (type {value_type})")
    wasm_hash = reader.contract_instance()
    if wasm_hash is None:
        raise ValueError("contract instance uses stellarAsset executable, not Wasm")
    return wasm_hash.hex()


def decide_alert(previous_hash: str | None, current_hash: str) -> bool:
    """Pure decision: alert only when a known value changes to another value."""
    return previous_hash is not None and previous_hash.lower() != current_hash.lower()


def _rpc_get_ledger_entry(rpc_url: str, key_xdr: bytes) -> tuple[dict[str, Any] | None, int | None]:
    """Return (entry, latest_ledger). latest_ledger is the observation ledger
    recorded in the on-chain attestation."""
    request_body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getLedgerEntries",
            "params": {"keys": [base64.b64encode(key_xdr).decode("ascii")]},
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        rpc_url,
        data=request_body,
        headers={"Content-Type": "application/json", "User-Agent": "soroban-watchtower/0.1"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if "error" in payload:
        raise RuntimeError(f"RPC error: {payload['error']}")
    result = payload.get("result", {})
    entries = result.get("entries", [])
    latest = result.get("latestLedger")
    if not entries:
        return None, latest
    return entries[0], latest


def _load_json(path: str, description: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {description} {path!r}: {exc}") from exc


def _save_state(path: str, state: dict[str, str]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2, sort_keys=True)
        handle.write("\n")
    temporary.replace(target)


def _invoke_attest(
    registry: str, source: str, target_id: str, wasm_hash: str, observed_ledger: int
) -> None:
    # Registry ABI: attest(target: Address, wasm_hash: BytesN<32>,
    # observed_ledger: u32). BytesN<32> is passed as a hex string.
    command = [
        "stellar",
        "contract",
        "invoke",
        "--id",
        registry,
        "--source",
        source,
        "--network",
        "testnet",
        "--",
        "attest",
        "--target",
        target_id,
        "--wasm-hash",
        wasm_hash,
        "--observed-ledger",
        str(observed_ledger),
    ]
    subprocess.run(command, check=True)


def _poll_once(args: argparse.Namespace, targets: list[dict[str, str]], state: dict[str, str]) -> bool:
    changed_state = False
    for target in targets:
        contract_id = target["id"]
        label = target.get("label", contract_id)
        key = build_instance_ledger_key_xdr(contract_id)
        entry, latest_ledger = _rpc_get_ledger_entry(args.rpc, key)
        if entry is None:
            print(
                json.dumps(
                    {"type": "missing_entry", "id": contract_id, "label": label},
                    separators=(",", ":"),
                ),
                flush=True,
            )
            continue

        encoded_xdr = entry.get("xdr")
        if not isinstance(encoded_xdr, str):
            raise ValueError(f"RPC entry for {contract_id} has no XDR string")
        try:
            entry_xdr = base64.b64decode(encoded_xdr, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"invalid entry XDR base64 for {contract_id}: {exc}") from exc

        current_hash = extract_wasm_hash_from_entry_xdr(entry_xdr)
        previous_hash = state.get(contract_id)
        observed_ledger = latest_ledger or entry.get("lastModifiedLedgerSeq") or 0
        is_upgrade = decide_alert(previous_hash, current_hash)
        is_first_seen = previous_hash is None
        if is_upgrade or is_first_seen:
            alert = {
                "type": "wasm_upgrade" if is_upgrade else "initial_observation",
                "id": contract_id,
                "label": label,
                "previous_wasm_hash": previous_hash,
                "wasm_hash": current_hash,
                "observed_ledger": observed_ledger,
            }
            print(json.dumps(alert, separators=(",", ":")), flush=True)
            if not args.dry_run:
                if not args.registry or not args.source:
                    raise ValueError("--registry and --source are required to invoke attest")
                # Attest the first observation too, so the registry holds a
                # baseline hash before any upgrade happens.
                _invoke_attest(
                    args.registry, args.source, contract_id, current_hash, observed_ledger
                )

        if previous_hash != current_hash:
            state[contract_id] = current_hash
            changed_state = True

    if changed_state:
        _save_state(args.state, state)
    return changed_state


def main() -> int:
    parser = argparse.ArgumentParser(description="Watch Soroban contract instance Wasm hashes.")
    parser.add_argument("--rpc", default=DEFAULT_RPC, help=f"JSON-RPC endpoint (default: {DEFAULT_RPC})")
    parser.add_argument("--registry", help="registry contract ID used for attest invocation")
    parser.add_argument("--targets", required=True, help='JSON file containing [{"id": "...", "label": "..."}]')
    parser.add_argument("--state", required=True, help="JSON file storing the last observed Wasm hashes")
    parser.add_argument("--interval", type=float, default=60.0, help="poll interval in seconds; 0 means once")
    parser.add_argument("--source", help="Stellar CLI source identity for attest invocation")
    parser.add_argument("--dry-run", action="store_true", help="report upgrades without invoking attest")
    args = parser.parse_args()

    if args.interval < 0:
        parser.error("--interval must be >= 0")

    try:
        targets = _load_json(args.targets, "targets file")
        if not isinstance(targets, list):
            raise ValueError("targets file must contain a JSON array")
        for index, target in enumerate(targets):
            if not isinstance(target, dict) or not isinstance(target.get("id"), str):
                raise ValueError(f"target at index {index} must be an object with a string id")
            strkey_decode_contract(target["id"])
            if "label" in target and not isinstance(target["label"], str):
                raise ValueError(f"target label at index {index} must be a string")

        try:
            state = _load_json(args.state, "state file")
        except ValueError:
            if Path(args.state).exists():
                raise
            state = {}
        if not isinstance(state, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in state.items()
        ):
            raise ValueError("state file must be a JSON object mapping contract IDs to hash strings")

        while True:
            _poll_once(args, targets, state)
            if args.interval == 0:
                break
            time.sleep(args.interval)
    except (ValueError, RuntimeError, OSError, urllib.error.URLError, subprocess.CalledProcessError) as exc:
        print(f"watchtower: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
