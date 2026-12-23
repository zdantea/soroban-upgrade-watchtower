# Paket Submit — Stellar Hacks: Full Orbit (DoraHacks)

> Deadline: **30 Des 2026 03:00 WIB** · Target submit: **28 Des 2026**
> Pool: $10.000 XLM / 10 tempat. Semua teks di bawah siap tempel (Inggris).
> Placeholder yang WAJIB diganti user sebelum submit: link repo GitHub publik
> dan link video (upload mp4 ke YouTube unlisted / host file, tempel linknya).

---

## 1. Project name / Title
```
Soroban Upgrade Watchtower
```

## 2. Tagline / One-liner
```
An upgrade should never happen silently — Watchtower detects Soroban contract upgrades and records them on-chain.
```

## 3. Track
Pilih track utama yang tersedia di form (sesuaikan nama persis di DoraHacks,
mis. "Main Track" / "Open Track"). Tag/kategori bila diminta:
```
Soroban, Smart Contracts, Developer Tools, Security, Infrastructure
```

## 4. Description (long, siap tempel)
```
## Problem
Upgradeable Soroban contracts can swap their executable Wasm in place — same
contract ID, new code. Users, wallets, and integrators usually find out late,
if ever. A silent upgrade can change the rules of a protocol overnight with
no public, timestamped record of when the code changed.

## Solution
Soroban Upgrade Watchtower makes every upgrade visible and permanently
recorded on-chain:

1. A Soroban registry contract (Rust, soroban-sdk 23) holds the list of
   watched contracts and the latest signed attestation for each: Wasm hash,
   observed ledger, submitted ledger, and the watcher that signed it.
2. A Python watcher (stdlib only) polls Stellar RPC, hand-builds the contract
   instance LedgerKey XDR, calls getLedgerEntries, and decodes each watched
   contract's current executable Wasm hash.
3. On first sight it attests a baseline. When the hash changes, it raises an
   alert (old hash, new hash, ledger) and writes a fresh watcher-signed
   attestation into the registry, emitting an `attested` event anyone can
   index.
4. Anyone can read get_attestation(target) and compare it against the live
   hash — no trust in a website or a tweet required.

## Proven on Stellar testnet
Full end-to-end run on 2026-12-23: deployed the registry and an upgradeable
demo contract, attested the baseline (v1), upgraded the demo in place to v2,
and the watcher detected the executable-hash change and attested the new
hash. 10/10 transactions successful on Horizon (ledgers 6395363–6395372),
version() == 2 after the upgrade.

- Registry: CCVVVACPEQDL3UCCHA3GLHYRIBNHZTJ3FGVX2I3W5Y42DFD7OS3IHQ6O
  https://stellar.expert/explorer/testnet/contract/CCVVVACPEQDL3UCCHA3GLHYRIBNHZTJ3FGVX2I3W5Y42DFD7OS3IHQ6O
- Demo: CCZGQOVR64RAOUQRVJV4C2R74RX3NDNDCYYL3UA3UEDWQUTJBO7AQKHC
  https://stellar.expert/explorer/testnet/contract/CCZGQOVR64RAOUQRVJV4C2R74RX3NDNDCYYL3UA3UEDWQUTJBO7AQKHC
- v1 Wasm hash 1079e40e…0315d88d attested at ledger 6395370;
  upgrade observed at ledger 6395371; v2 hash 5afbf8a7…79d4d8c3 attested at
  ledger 6395372. Every transaction hash is in deployment.json in the repo.

## Honest trust model
Soroban contracts cannot read another contract's Wasm hash on-chain, so the
registry records the watcher's signed claim — attestation trust equals
watcher-key trust. We state this plainly instead of pretending otherwise.
Mitigations: the watcher key is rotatable by the admin (set_watcher),
attestations cannot move backwards in ledger, re-attesting the same hash is
idempotent, and every claim is publicly checkable against RPC. A Wasm hash
identifies the executable; it is not a source-code or audit guarantee.

## Tech
- Registry + demo contracts: Rust / soroban-sdk 23 (registry 5/5 tests green,
  13.7 KB release Wasm; demo 1/1 green on v1 and v2)
- Watcher: Python stdlib only (6/6 unit tests green), raw XDR instance-key
  construction + getLedgerEntries decoding
- Deploy/demo: stellar-sdk end-to-end script, friendbot-funded testnet
- UI: static page rendering registry, alert, and all transactions
- License: MIT

## Roadmap
- Multiple independent watchers with quorum attestations (reduce single-key
  trust)
- Webhook / Telegram / email alert channels and a public attestation explorer
- Mainnet deployment watching popular upgradeable contracts
```

## 5. Short description (bila form minta versi pendek)
```
Watchtower watches Soroban contracts for silent upgrades: a Python watcher polls Stellar RPC for each contract's executable Wasm hash, alerts when it changes, and writes a signed attestation (hash + ledger) into an on-chain registry. Proven end-to-end on testnet — a demo contract upgraded v1→v2 in place, the watcher detected the hash change and attested it; 10/10 transactions successful.
```

## 6. Links
| Kolom form | Isi |
|---|---|
| GitHub / Source code | `<GANTI: https://github.com/zdantea/soroban-upgrade-watchtower>` (repo publik dibuat user, lihat langkah di bawah) |
| Demo video | `<GANTI: link YouTube unlisted / host file>` — file lokal: `demo-video/soroban-upgrade-watchtower-demo.mp4` (32 dtk, silent, caption Inggris) |
| Live demo / Website | opsional: host folder `ui/` (mis. GitHub Pages) lalu tempel linknya; bila tidak, kosongkan / isi link explorer registry |
| Contract (testnet) | `CCVVVACPEQDL3UCCHA3GLHYRIBNHZTJ3FGVX2I3W5Y42DFD7OS3IHQ6O` |

## 7. Team
```
zdantea (solo)
```
Isi alamat wallet penerima hadiah (XLM) sesuai akun DoraHacks user —
**jangan pakai alamat testnet** di deployment.json.

---

## Checklist tap fisik user (urutan)
1. **Buat repo GitHub publik** bernama `soroban-upgrade-watchtower` (kosong,
   tanpa README bawaan), lalu push dari folder ini:
   `git remote add origin https://github.com/zdantea/soroban-upgrade-watchtower.git && git push -u origin main`
   (commit lokal sudah siap; `hidden/keys.json` ter-gitignore, tidak ikut.)
2. **Upload video** `demo-video/soroban-upgrade-watchtower-demo.mp4` ke
   YouTube (unlisted) — salin linknya.
3. (Opsional) Aktifkan GitHub Pages dari folder `ui/` untuk live demo.
4. **DoraHacks**: login/daftar, buka Stellar Hacks: Full Orbit, klik
   Submit BUIDL, tempel teks di atas, ganti 2 placeholder link, isi wallet
   XLM penerima, submit **sebelum 30 Des 2026 03:00 WIB** (target 28 Des).
5. Screenshot halaman "submitted" sebagai bukti, kirim ke assistant.

## Catatan verifikasi
- Semua angka/hash/ledger di atas dari `deployment.json` (run testnet
  2026-12-23, 10/10 tx sukses) — bukan klaim kosong.
- Scan secret repo: pola secret key Stellar (`S` + 55 char) tidak ditemukan
  di luar `hidden/` (gitignored).
- Hollow helper dicoba 2× (gpt-6.2-sol) untuk poles teks: koneksi putus
  (RemoteDisconnected), 0 token terpakai — teks ditulis + diverifikasi manual.
