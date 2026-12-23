#!/usr/bin/env python3
"""Render the silent captioned demo video frames (Pillow) from deployment.json.

Usage: python3 demo-video/make_video.py [frames_dir]
Then:  ffmpeg -framerate 1/4 -i frames/scene%02d.png -c:v libx264 -r 30 \
         -pix_fmt yuv420p -movflags +faststart demo.mp4
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/watchtower-frames")
OUT.mkdir(parents=True, exist_ok=True)
D = json.loads((ROOT / "deployment.json").read_text())

W, H = 1280, 720
BG, CARD, INK, MUT, ACC, OK, BAD, LINE = (
    (11, 16, 32), (20, 27, 51), (232, 236, 248), (147, 160, 196),
    (255, 180, 84), (74, 222, 128), (248, 113, 113), (38, 48, 90))
F = "/usr/share/fonts/truetype/dejavu/"
def font(name, size): return ImageFont.truetype(F + name, size)
B = lambda s: font("DejaVuSans-Bold.ttf", s)
R = lambda s: font("DejaVuSans.ttf", s)
M = lambda s: font("DejaVuSansMono.ttf", s)

def short(h): return h[:10] + "..." + h[-8:]

def scene(num, kicker, title, caption):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 8], fill=ACC)
    d.text((70, 52), kicker.upper(), font=B(24), fill=ACC)
    d.text((70, 92), title, font=B(52), fill=INK)
    # caption bar
    d.rectangle([0, H - 118, W, H], fill=(5, 8, 18))
    d.rectangle([0, H - 118, W, H - 114], fill=ACC)
    words, lines, line = caption.split(), [], ""
    for w in words:
        if d.textlength(line + " " + w, font=R(30)) > W - 140:
            lines.append(line); line = w
        else:
            line = (line + " " + w).strip()
    lines.append(line)
    y = H - 98
    for ln in lines[:2]:
        d.text((70, y), ln, font=R(30), fill=INK); y += 40
    d.text((W - 150, 52), f"{num} / 8", font=R(24), fill=MUT)
    return img, d

def card(d, x, y, w, h, title=None, color=LINE):
    d.rounded_rectangle([x, y, x + w, y + h], 16, fill=CARD, outline=color, width=2)
    if title:
        d.text((x + 28, y + 22), title, font=B(28), fill=INK)

def row(d, x, y, k, v, vc=INK, vf=None):
    d.text((x, y), k, font=R(26), fill=MUT)
    d.text((x + 300, y), v, font=vf or M(26), fill=vc)

scenes = []

# 1 Title
img, d = scene(1, "Stellar Hacks: Full Orbit - Testnet",
               "Soroban Upgrade Watchtower",
               "An upgrade should never happen silently. Watchtower detects Soroban contract upgrades and records them on-chain.")
d.text((70, 190), "Upgrade transparency for Soroban contracts", font=R(34), fill=MUT)
card(d, 70, 270, 1140, 250)
row(d, 110, 310, "Registry", short(D["registry_contract"]))
row(d, 110, 370, "Watched demo", short(D["demo_contract"]))
row(d, 110, 430, "Result", "Upgrade v1 -> v2 detected + attested", OK, B(30))
scenes.append(img)

# 2 Problem
img, d = scene(2, "The problem", "Same contract ID. New code.",
               "Upgradeable Soroban contracts can swap their Wasm in place. Users and integrators may never notice.")
card(d, 70, 210, 520, 300, "Before upgrade")
d.text((110, 290), "version() = 1", font=M(36), fill=INK)
d.text((110, 360), short(D["demo_v1_wasm_hash"]), font=M(28), fill=MUT)
d.text((618, 320), "=>", font=B(54), fill=BAD)
card(d, 690, 210, 520, 300, "After upgrade", BAD)
d.text((730, 290), "version() = 2", font=M(36), fill=INK)
d.text((730, 360), short(D["demo_v2_wasm_hash"]), font=M(28), fill=MUT)
scenes.append(img)

# 3 How it works
img, d = scene(3, "How it works", "Watch. Alert. Attest.",
               "A Python watcher polls Stellar RPC for each contract's executable hash, alerts on change, and writes a signed attestation.")
for i, (t, s) in enumerate([("1  WATCH", "getLedgerEntries\ninstance Wasm hash"),
                            ("2  ALERT", "hash changed?\nold vs new + ledger"),
                            ("3  ATTEST", "registry.attest()\nwatcher-signed, on-chain")]):
    x = 70 + i * 395
    card(d, x, 230, 350, 260, t, ACC if i == 1 else LINE)
    for j, ln in enumerate(s.split("\n")):
        d.text((x + 28, 310 + j * 44), ln, font=R(27), fill=MUT)
    if i < 2:
        d.text((x + 352, 330), ">", font=B(44), fill=ACC)
scenes.append(img)

# 4 Deploy
img, d = scene(4, "Live on Stellar testnet", "Deployed end to end",
               "Registry and an upgradeable demo contract deployed on testnet. Every step is a real, successful transaction.")
card(d, 70, 210, 1140, 320)
row(d, 110, 250, "Registry", D["registry_contract"][:26] + "...")
row(d, 110, 315, "Demo target", D["demo_contract"][:26] + "...")
row(d, 110, 380, "Ledgers", "6395363 - 6395372")
row(d, 110, 445, "Transactions", "10 / 10 successful on Horizon", OK, B(28))
scenes.append(img)

# 5 Baseline
img, d = scene(5, "Step 1 - Baseline", "Baseline hash attested",
               "On first sight, the watcher attests the demo's v1 Wasm hash into the registry at ledger 6395370.")
card(d, 70, 210, 1140, 300)
row(d, 110, 250, "Demo version", "1", INK, B(32))
row(d, 110, 320, "Wasm hash (v1)", short(D["demo_v1_wasm_hash"]))
row(d, 110, 390, "Attested", "baseline recorded on-chain", OK, B(28))
scenes.append(img)

# 6 Upgrade + alert
img, d = scene(6, "Step 2 - Silent upgrade", "Upgrade detected!",
               "The admin upgrades the demo to v2 in place. The watcher sees the executable hash change and raises an alert.")
card(d, 70, 210, 1140, 320, None, BAD)
row(d, 110, 245, "Old hash", short(D["demo_v1_wasm_hash"]), MUT)
row(d, 110, 315, "New hash", short(D["demo_v2_wasm_hash"]), BAD)
row(d, 110, 385, "Observed at", "ledger 6395371")
row(d, 110, 455, "Alert", "wasm_upgrade: demo", BAD, B(30))
scenes.append(img)

# 7 Attest upgrade
img, d = scene(7, "Step 3 - Proof on-chain", "New hash attested",
               "The watcher attests the v2 hash at ledger 6395372. Anyone can read it back: version() now returns 2.")
card(d, 70, 210, 1140, 320)
row(d, 110, 250, "Demo version", "2", OK, B(34))
row(d, 110, 320, "Wasm hash (v2)", short(D["demo_v2_wasm_hash"]))
row(d, 110, 390, "Attestation", "hash + ledger + watcher, on-chain", OK, B(27))
row(d, 110, 455, "Verify", "deployment.json + stellar.expert links", MUT, R(26))
scenes.append(img)

# 8 Closing / trust model
img, d = scene(8, "Honest scope", "Trust, stated plainly",
               "Contracts cannot read another contract's hash on-chain, so trust equals the watcher key - rotatable, and every claim is publicly checkable.")
card(d, 70, 210, 1140, 320)
for i, t in enumerate(["Registry: Rust / soroban-sdk 23, 5/5 tests green",
                       "Watcher: Python stdlib only, 6/6 tests green",
                       "Roadmap: multi-watcher quorum attestations",
                       "MIT licensed - reproduce it from the README"]):
    d.text((110, 250 + i * 66), "-  " + t, font=R(29), fill=INK)
scenes.append(img)

for i, img in enumerate(scenes, 1):
    img.save(OUT / f"scene{i:02d}.png")
print(f"wrote {len(scenes)} frames to {OUT}")
