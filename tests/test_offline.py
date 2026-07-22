"""Offline end-to-end test: synthetic index -> info -> pack -> fetch(file://) -> dig.
No network, no API keys. Run: python3 tests/test_offline.py"""
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from nft_fossils import dig as digmod  # noqa: E402
from nft_fossils.cli import main  # noqa: E402

work = tempfile.mkdtemp()
idx_dir = os.path.join(work, "idx")
os.makedirs(idx_dir)

meta = {
    "schema": 1, "tool_version": "0.1.0", "built_at": "2026-07-14T00:00:00+00:00",
    "chain": "ethereum",
    "params": {"category": "PFPS", "min_volume_eth": 100, "max_floor_usd": 500,
               "max_supply": 10000, "min_token_sale_usd": 10000,
               "markets_excluded": ["looksrare", "x2y2"],
               "token_standard": "ERC721 only"},
    "eth_usd_at_build": 1700.0,
    "counts": {"candidate_collections": 2, "tokens": 4},
}
tokens = [
    # listed cheap, 2 distinct buyers, sold in 2022
    {"slug": "aaa", "name": "AAA", "contract": "0xa", "token_id": "1", "supply": 5000,
     "max_usd": 120000, "max_eth": 40.0, "date": "2022-01-15", "tx": "0xt1", "market": "seaport",
     "sales": [{"usd": 120000, "eth": 40.0, "date": "2022-01-15", "tx": "0xt1", "market": "seaport", "buyer": "0xb1"},
               {"usd": 90000, "eth": 30.0, "date": "2021-11-02", "tx": "0xt2", "market": "seaport", "buyer": "0xb2"}]},
    # listed but expensive
    {"slug": "aaa", "name": "AAA", "contract": "0xa", "token_id": "2", "supply": 5000,
     "max_usd": 50000, "max_eth": 15.0, "date": "2021-09-01", "tx": "0xt3", "market": "seaport",
     "sales": [{"usd": 50000, "eth": 15.0, "date": "2021-09-01", "tx": "0xt3", "market": "seaport", "buyer": "0xb3"}]},
    # not listed
    {"slug": "bbb", "name": "BBB", "contract": "0xb", "token_id": "7", "supply": 8000,
     "max_usd": 300000, "max_eth": 100.0, "date": "2022-05-01", "tx": "0xt4", "market": "seaport",
     "sales": [{"usd": 300000, "eth": 100.0, "date": "2022-05-01", "tx": "0xt4", "market": "seaport", "buyer": "0xb4"}]},
    # single-buyer token, sold 2020 (caught by --sold-after / --min-sales 2)
    {"slug": "bbb", "name": "BBB", "contract": "0xb", "token_id": "9", "supply": 8000,
     "max_usd": 45000, "max_eth": 120.0, "date": "2020-03-03", "tx": "0xt5", "market": "seaport",
     "sales": [{"usd": 45000, "eth": 120.0, "date": "2020-03-03", "tx": "0xt5", "market": "seaport", "buyer": "0xb5"}]},
]
with open(os.path.join(idx_dir, "meta.json"), "w") as f:
    json.dump(meta, f)
with open(os.path.join(idx_dir, "tokens.jsonl"), "w") as f:
    for t in tokens:
        f.write(json.dumps(t) + "\n")
with open(os.path.join(idx_dir, "collections.jsonl"), "w") as f:
    f.write(json.dumps({"slug": "aaa"}) + "\n")
    f.write(json.dumps({"slug": "bbb"}) + "\n")

# --- info ---
assert main(["info", "--index-dir", idx_dir]) == 0
print("OK info")

# --- pack ---
os.chdir(work)
assert main(["pack-index", "--index-dir", idx_dir]) == 0
tarball = [f for f in os.listdir(work) if f.endswith(".tar.gz")][0]
print("OK pack:", tarball)

# --- fetch from file:// ---
fetched = os.path.join(work, "fetched")
assert main(["fetch-index", "--index-dir", fetched,
             "--url", f"file://{os.path.join(work, tarball)}"]) == 0
assert os.path.exists(os.path.join(fetched, "tokens.jsonl"))
print("OK fetch")

# --- dig with mocked network ---
LISTINGS = {("aaa", "1"): 80.0, ("aaa", "2"): 900.0, ("bbb", "7"): None, ("bbb", "9"): 30.0}
digmod.best_listing_usd = lambda ring, t, eth: LISTINGS[(t["slug"], t["token_id"])]
digmod.media_alive = lambda ring, t: "yes"
digmod.spot_price = lambda: 1700.0
os.environ["OPENSEA_API_KEY"] = "dummy"

out = os.path.join(work, "r1.json")
assert main(["dig", "--index-dir", fetched, "--max-price", "100",
             "--output", "json", "--out", out]) == 0
rows = json.load(open(out))
got = {(r["slug"], r["token_id"]) for r in rows}
assert got == {("aaa", "1"), ("bbb", "9")}, got
assert rows[0]["max_usd"] == 120000  # sort=sale: biggest first
assert rows[0]["drop"] == 1500 and rows[0]["media"] == "yes"
assert rows[0]["tx_url"] == "https://etherscan.io/tx/0xt1"
print("OK dig basic:", got)

# min-sales 2 -> only aaa#1 (two distinct buyers)
assert main(["dig", "--index-dir", fetched, "--max-price", "100", "--min-sales", "2",
             "--output", "json", "--out", out]) == 0
rows = json.load(open(out))
assert {(r["slug"], r["token_id"]) for r in rows} == {("aaa", "1")}
print("OK dig --min-sales 2")

# sold-after 2021 -> excludes bbb#9 (2020)
assert main(["dig", "--index-dir", fetched, "--max-price", "100", "--sold-after", "2021-01-01",
             "--output", "json", "--out", out]) == 0
rows = json.load(open(out))
assert {(r["slug"], r["token_id"]) for r in rows} == {("aaa", "1")}
print("OK dig --sold-after")

# sort=price + top 1 + md to stdout (fresh interpreter so mocks are re-applied there)
r = subprocess.run(
    [sys.executable, "-c", f"""
import sys, os
sys.path.insert(0, {REPO!r})
os.environ["OPENSEA_API_KEY"] = "dummy"
from nft_fossils import dig as d
L = {{("aaa","1"): 80.0, ("aaa","2"): 900.0, ("bbb","7"): None, ("bbb","9"): 30.0}}
d.best_listing_usd = lambda ring, t, eth: L[(t["slug"], t["token_id"])]
d.media_alive = lambda ring, t: "yes"
d.spot_price = lambda: 1700.0
from nft_fossils.cli import main
sys.exit(main(["dig", "--index-dir", {fetched!r}, "--sort", "price", "--top", "1"]))
"""], capture_output=True, text=True)
assert r.returncode == 0, r.stderr
assert "| BBB | 9 |" in r.stdout and "AAA" not in r.stdout, r.stdout
print("OK dig --sort price --top 1 (md)")

# csv
assert main(["dig", "--index-dir", fetched, "--output", "csv", "--out", out]) == 0
assert open(out).readline().startswith("collection,token_id,peak_sale_usd")
print("OK csv")

# no matches -> friendly empty report, --out respected
assert main(["dig", "--index-dir", fetched, "--min-sale", "10000000",
             "--output", "md", "--out", out]) == 0
assert "No buyable fossils" in open(out).read()
print("OK empty report")

# min-drop 200 -> only aaa#1 (120000/80=1500) and bbb#9 (45000/30=1500); with 1400 cap both, with 1600 none
assert main(["dig", "--index-dir", fetched, "--min-drop", "1400",
             "--output", "json", "--out", out]) == 0
assert {(r["slug"], r["token_id"]) for r in json.load(open(out))} == {("aaa", "1"), ("bbb", "9")}
assert main(["dig", "--index-dir", fetched, "--min-drop", "1600",
             "--output", "json", "--out", out]) == 0
assert json.load(open(out)) == []
print("OK dig --min-drop")

# merge_tokens: dedupe by tx, recompute max, add brand-new tokens
from nft_fossils.update import merge_tokens  # noqa: E402
existing = [
    {"contract": "0xa", "token_id": "1", "max_usd": 100, "max_eth": 1.0,
     "date": "2021-01-01", "tx": "0xold", "market": "seaport",
     "sales": [{"usd": 100, "eth": 1.0, "date": "2021-01-01", "tx": "0xold",
                "market": "seaport", "buyer": "0xb1"}]},
]
fresh = [
    # overlapping record: one duplicate sale (same tx) + one genuinely new higher sale
    {"contract": "0xa", "token_id": "1", "max_usd": 500, "max_eth": 5.0,
     "date": "2026-07-01", "tx": "0xnew", "market": "seaport",
     "sales": [{"usd": 100, "eth": 1.0, "date": "2021-01-01", "tx": "0xold",
                "market": "seaport", "buyer": "0xb1"},
               {"usd": 500, "eth": 5.0, "date": "2026-07-01", "tx": "0xnew",
                "market": "seaport", "buyer": "0xb2"}]},
    # brand-new token
    {"contract": "0xc", "token_id": "3", "max_usd": 999, "max_eth": 9.0,
     "date": "2026-07-02", "tx": "0xc3", "market": "seaport",
     "sales": [{"usd": 999, "eth": 9.0, "date": "2026-07-02", "tx": "0xc3",
                "market": "seaport", "buyer": "0xb3"}]},
]
tokens2, added, merged = merge_tokens(existing, fresh)
assert added == 1 and merged == 1, (added, merged)
t1 = next(t for t in tokens2 if t["contract"] == "0xa")
assert t1["max_usd"] == 500 and t1["tx"] == "0xnew" and len(t1["sales"]) == 2
assert merge_tokens(existing, fresh)[0] is not None  # idempotent on rerun
tokens3, added3, merged3 = merge_tokens(tokens2, fresh)
assert added3 == 0 and merged3 == 0, "re-merge must be a no-op (tx dedupe)"
print("OK merge_tokens")

# scrub_bundles: same (tx, price) on two tokens -> both sales dropped; peak recomputed
from nft_fossils.update import scrub_bundles  # noqa: E402
toks = [
    {"contract": "0xa", "token_id": "1", "max_usd": 900, "max_eth": 9.0, "date": "2022-01-01",
     "tx": "0xbundle", "market": "seaport",
     "sales": [{"usd": 900, "eth": 9.0, "date": "2022-01-01", "tx": "0xbundle", "market": "seaport", "buyer": "0xb"},
               {"usd": 300, "eth": 3.0, "date": "2021-05-05", "tx": "0xsolo1", "market": "seaport", "buyer": "0xc"}]},
    {"contract": "0xa", "token_id": "2", "max_usd": 900, "max_eth": 9.0, "date": "2022-01-01",
     "tx": "0xbundle", "market": "seaport",
     "sales": [{"usd": 900, "eth": 9.0, "date": "2022-01-01", "tx": "0xbundle", "market": "seaport", "buyer": "0xb"}]},
    {"contract": "0xd", "token_id": "5", "max_usd": 500, "max_eth": 5.0, "date": "2022-02-02",
     "tx": "0xsolo2", "market": "seaport",
     "sales": [{"usd": 500, "eth": 5.0, "date": "2022-02-02", "tx": "0xsolo2", "market": "seaport", "buyer": "0xe"}]},
]
clean, ds, dt = scrub_bundles(toks)
assert ds == 2 and dt == 1, (ds, dt)  # both bundle sales gone; token 2 left with nothing
t1 = next(t for t in clean if t["token_id"] == "1")
assert t1["max_usd"] == 300 and t1["tx"] == "0xsolo1"  # peak recomputed from clean sale
assert {t["token_id"] for t in clean} == {"1", "5"}
# cart checkout (same tx, different prices) is NOT a bundle
cart = [
    {"contract": "0xa", "token_id": "7", "max_usd": 700, "max_eth": 7.0, "date": "2022-01-01",
     "tx": "0xcart", "market": "seaport",
     "sales": [{"usd": 700, "eth": 7.0, "date": "2022-01-01", "tx": "0xcart", "market": "seaport", "buyer": "0xb"}]},
    {"contract": "0xa", "token_id": "8", "max_usd": 400, "max_eth": 4.0, "date": "2022-01-01",
     "tx": "0xcart", "market": "seaport",
     "sales": [{"usd": 400, "eth": 4.0, "date": "2022-01-01", "tx": "0xcart", "market": "seaport", "buyer": "0xb"}]},
]
clean2, ds2, dt2 = scrub_bundles(cart)
assert ds2 == 0 and dt2 == 0 and len(clean2) == 2
print("OK scrub_bundles")

# count_nft_transfers: ERC-721 Transfer has 4 topics, ERC-20 Transfer has 3
from nft_fossils.dig import ERC721_TRANSFER, count_nft_transfers  # noqa: E402
receipt = {"logs": [
    {"topics": [ERC721_TRANSFER, "0xf", "0xt", "0xid1"]},          # NFT transfer
    {"topics": [ERC721_TRANSFER, "0xf", "0xt"]},                   # ERC-20 (WETH payment)
    {"topics": ["0xother", "0xf", "0xt", "0xid2"]},                # unrelated event
]}
assert count_nft_transfers(receipt) == 1
receipt["logs"].append({"topics": [ERC721_TRANSFER, "0xf", "0xt", "0xid2"]})
assert count_nft_transfers(receipt) == 2
print("OK count_nft_transfers")

# block_at is the exact inverse of block_ts post-merge
from nft_fossils.ethusd import block_at, block_ts  # noqa: E402
for blk in (16000000, 18500000, 22222222):
    assert block_at(block_ts(blk)) == blk
print("OK block_at inverse")

# missing index -> error exit 1
assert main(["dig", "--index-dir", os.path.join(work, "nope")]) == 1
assert main(["info", "--index-dir", os.path.join(work, "nope")]) == 1
print("OK missing-index errors")

print("\nALL OFFLINE TESTS PASSED")
