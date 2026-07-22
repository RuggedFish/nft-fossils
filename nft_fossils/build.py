"""build-index: assemble the fossil index from scratch (hours; OpenSea + Alchemy keys).

Stages (each resume-safe via state/ files — rerun after any interruption):
  1. catalog   - walk the full OpenSea ethereum collection catalog
  2. stats     - floor/volume/owners for every collection in the chosen category
  3. filter    - keep dead-but-once-traded candidates (in-memory, instant)
  4. sales     - per candidate: contract check (ERC-721 only, supply cap),
                 then full sales history via Alchemy -> tokens with big sales

ERC-1155 contracts are excluded unconditionally: a token_id there exists in many
copies, so "this NFT once sold for $X" would be false for the copy you can buy.
"""
import datetime
import json
import sys
import time
import urllib.error
import urllib.parse

from . import __version__
from .config import alchemy_key, opensea_keys
from .ethusd import EthUsd, block_at, block_ts, fetch_history, spot_price
from .http import KeyRing, get_json
from .indexstore import COLLECTIONS, TOKENS, Index, read_done

OPENSEA = "https://api.opensea.io/api/v2"
EXCLUDED_MARKETS = {"looksrare", "x2y2"}  # sales on these marketplaces are not counted
OPENSEA_RPM_PER_KEY = 55
ALCHEMY_RPS = 5
MAX_SALES_STORED = 10


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def opensea_get(ring, path):
    return get_json(f"{OPENSEA}{path}", headers={"x-api-key": ring.next()})


# ---------------------------------------------------------------- stage 1
def stage_catalog(idx, ring):
    """Full catalog walk -> state/catalog.jsonl (all categories, resume via cursor)."""
    out_path = idx.state("catalog.jsonl")
    state_path = idx.state("catalog_state.json")
    state = {"cursor": None, "page": 0, "total": 0, "complete": False}
    try:
        with open(state_path) as f:
            state = json.load(f)
    except FileNotFoundError:
        pass
    if state["complete"]:
        log(f"[1/4] catalog: already complete ({state['total']} collections)")
        return
    if state["page"]:
        log(f"[1/4] catalog: resuming from page {state['page']}")
    else:
        log("[1/4] catalog: walking full OpenSea ethereum catalog (~30-60 min)")

    with open(out_path, "a" if state["page"] else "w") as f:
        while True:
            url = "/collections?chain=ethereum&limit=100&order_by=market_cap"
            if state["cursor"]:
                url += f"&next.value={urllib.parse.quote(state['cursor'])}"
            try:
                d = opensea_get(ring, url)
            except Exception as e:
                log(f"  page {state['page']}: {type(e).__name__}: {e}, retry in 10s")
                time.sleep(10)
                continue
            cols = d.get("collections", [])
            for c in cols:
                state["total"] += 1
                f.write(json.dumps({
                    "slug": c.get("collection"),
                    "name": c.get("name"),
                    "category": c.get("category"),
                    "contracts": c.get("contracts", []),
                }) + "\n")
            f.flush()
            state["page"] += 1
            state["cursor"] = d.get("next")
            if not cols or not state["cursor"]:
                state["complete"] = True
            with open(state_path, "w") as sf:
                json.dump(state, sf)
            if state["page"] % 25 == 0:
                log(f"  page {state['page']}: {state['total']} collections")
            if state["complete"]:
                break
    log(f"[1/4] catalog: done, {state['total']} collections")


# ---------------------------------------------------------------- stage 2
def stage_stats(idx, ring, category):
    """Stats per collection in category -> state/stats.jsonl (resume via done-file)."""
    done_path = idx.state("stats_done.txt")
    out_path = idx.state("stats.jsonl")
    cats = None if category.lower() == "all" else {c.strip().upper() for c in category.split(",")}

    targets = []
    for c in idx.iter_jsonl("state/catalog.jsonl"):
        if cats is None or (c.get("category") or "").upper() in cats:
            targets.append(c)
    done = read_done(done_path)
    todo = [t for t in targets if t["slug"] not in done]
    log(f"[2/4] stats: {len(targets)} collections in category, {len(todo)} to fetch "
        f"(~{len(todo) / ring.rpm:.0f} min)")

    ok = fail = 0
    t0 = time.time()
    with open(out_path, "a") as fout, open(done_path, "a") as fdone:
        for i, t in enumerate(todo):
            try:
                d = opensea_get(ring, f"/collections/{t['slug']}/stats")
                tot = d.get("total", {}) or {}
                fout.write(json.dumps({
                    "slug": t["slug"], "name": t["name"], "contracts": t["contracts"],
                    "floor_eth": tot.get("floor_price"),
                    "volume_eth": tot.get("volume"),
                    "sales": tot.get("sales"),
                    "owners": tot.get("num_owners"),
                }) + "\n")
                fout.flush()
                ok += 1
            except urllib.error.HTTPError:
                fail += 1  # 404 etc: mark done, don't retry forever
            except Exception:
                fail += 1
            fdone.write(t["slug"] + "\n")
            fdone.flush()
            if (i + 1) % 200 == 0:
                rate = (i + 1) / (time.time() - t0) * 60
                log(f"  [{i + 1}/{len(todo)}] ok={ok} fail={fail} "
                    f"rate={rate:.0f}/min eta={(len(todo) - i - 1) / max(rate, 1):.0f}min")
    log(f"[2/4] stats: done, ok={ok} fail={fail}")


# ---------------------------------------------------------------- stage 3
def stage_filter(idx, min_volume, max_floor, eth_now):
    """Dead-but-once-traded filter -> collections.jsonl (candidates)."""
    seen = set()
    cands = []
    for r in idx.iter_jsonl("state/stats.jsonl"):
        if r["slug"] in seen:
            continue
        seen.add(r["slug"])
        vol = float(r.get("volume_eth") or 0)
        floor = r.get("floor_eth")
        floor_usd = float(floor) * eth_now if floor else 0.0  # no floor = dead too
        if vol < min_volume or floor_usd >= max_floor:
            continue
        addr = next((c.get("address", "") for c in r.get("contracts", [])
                     if c.get("chain") == "ethereum"), "")
        if not addr:
            continue
        cands.append({
            "slug": r["slug"], "name": r["name"], "contract": addr,
            "volume_eth": vol, "floor_usd": round(floor_usd, 2),
            "sales": r.get("sales"), "owners": r.get("owners"),
        })
    cands.sort(key=lambda x: -x["volume_eth"])
    with open(idx.path(COLLECTIONS), "w") as f:
        for c in cands:
            f.write(json.dumps(c) + "\n")
    log(f"[3/4] filter: {len(cands)} candidate collections "
        f"(volume>={min_volume} ETH, floor<${max_floor})")
    return cands


# ---------------------------------------------------------------- stage 4
def fee_eth(sale):
    total = 0
    for k in ("sellerFee", "protocolFee", "royaltyFee"):
        f = sale.get(k) or {}
        if f.get("symbol") in ("ETH", "WETH") and f.get("amount"):
            total += int(f["amount"])
    return total / 1e18


def contract_info(cache, cache_file, base, addr):
    """Alchemy getContractMetadata with an on-disk cache: token standard + supply."""
    if addr in cache:
        return cache[addr]
    d = get_json(f"{base}/getContractMetadata?contractAddress={addr}")
    info = {"contract": addr,
            "token_type": d.get("tokenType"),
            "total_supply": d.get("totalSupply")}
    cache[addr] = info
    cache_file.write(json.dumps(info) + "\n")
    cache_file.flush()
    return info


def scan_contract_sales(base, addr, prices, min_token_sale, from_block, to_block):
    """Walk one contract's sales in [from_block, to_block] -> {token_id: [sales]}.

    Bundle detection: several tokens sharing one tx with the same price means one
    basket sold for one total (Alchemy attributes the full sum to every token, so
    no individual price exists) — those sales are dropped. Distinct prices in one
    tx are ordinary cart checkouts and are kept.
    """
    raw = []
    page = None
    while True:
        url = (f"{base}/getNFTSales?fromBlock={from_block}&toBlock={to_block}&order=asc"
               f"&contractAddress={addr}&limit=1000")
        if page:
            url += f"&pageKey={urllib.parse.quote(page)}"
        d = get_json(url)
        for s in d.get("nftSales", []):
            if s.get("marketplace") in EXCLUDED_MARKETS:
                continue
            eth = fee_eth(s)
            if eth <= 0:
                continue
            raw.append((s, eth))
        page = d.get("pageKey")
        if not page:
            break
        time.sleep(1.0 / ALCHEMY_RPS)

    # bundle keys over ALL sales of the contract (small ones included, so a big
    # token bundled with cheap ones is still caught)
    tx_price_tokens = {}
    for s, eth in raw:
        tx_price_tokens.setdefault((s.get("transactionHash"), round(eth, 6)), set()).add(s["tokenId"])
    bundles = {k for k, tids in tx_price_tokens.items() if len(tids) > 1}

    best = {}
    for s, eth in raw:
        if (s.get("transactionHash"), round(eth, 6)) in bundles:
            continue
        ts = block_ts(s["blockNumber"])
        usd = eth * prices.at(ts)
        if usd < min_token_sale:
            continue
        best.setdefault(s["tokenId"], []).append({
            "usd": round(usd),
            "eth": round(eth, 4),
            "date": datetime.date.fromtimestamp(ts).isoformat(),
            "tx": s.get("transactionHash"),
            "market": s.get("marketplace"),
            "buyer": s.get("buyerAddress"),
        })
    return best


def token_record(cand, supply, tid, sales):
    sales.sort(key=lambda s: -s["usd"])
    top = sales[0]
    return {
        "slug": cand["slug"], "name": cand["name"], "contract": cand["contract"],
        "token_id": tid, "supply": supply,
        "max_usd": top["usd"], "max_eth": top["eth"],
        "date": top["date"], "tx": top["tx"], "market": top["market"],
        "sales": sales[:MAX_SALES_STORED],
    }


def stage_sales(idx, cands, min_token_sale, max_supply, prices, to_block):
    """Per candidate: ERC-721/supply check, then full sales walk -> tokens.jsonl."""
    key = alchemy_key()
    base = f"https://eth-mainnet.g.alchemy.com/nft/v3/{key}"
    done_path = idx.state("sales_done.txt")
    done = read_done(done_path)
    cache = {c["contract"]: c for c in idx.iter_jsonl("state/contracts.jsonl")}
    todo = [c for c in cands if c["contract"] not in done]
    log(f"[4/4] sales: {len(cands)} candidates, {len(todo)} to scan (longest stage, hours)")

    found = skipped_std = skipped_supply = 0
    t0 = time.time()
    with open(idx.path(TOKENS), "a") as fout, \
            open(done_path, "a") as fdone, \
            open(idx.state("contracts.jsonl"), "a") as fcache:
        for ci, c in enumerate(todo):
            addr = c["contract"]
            try:
                info = contract_info(cache, fcache, base, addr)
            except Exception as e:
                log(f"  {c['slug']}: contract metadata failed ({type(e).__name__}), will retry")
                continue
            supply = int(info["total_supply"]) if str(info.get("total_supply") or "").isdigit() else None
            if info.get("token_type") != "ERC721":
                skipped_std += 1
                fdone.write(addr + "\n")
                fdone.flush()
                continue
            if supply is not None and supply > max_supply:
                skipped_supply += 1
                fdone.write(addr + "\n")
                fdone.flush()
                continue

            try:
                best = scan_contract_sales(base, addr, prices, min_token_sale, 0, to_block)
            except Exception as e:
                log(f"  {c['slug']} FAILED: {type(e).__name__}: {e} (will retry on next run)")
                continue  # not marked done

            for tid, sales in best.items():
                fout.write(json.dumps(token_record(c, supply, tid, sales)) + "\n")
                found += 1
            fout.flush()
            fdone.write(addr + "\n")
            fdone.flush()
            if (ci + 1) % 25 == 0:
                log(f"  [{ci + 1}/{len(todo)}] tokens={found} skipped: "
                    f"non-721={skipped_std} supply={skipped_supply} "
                    f"elapsed={(time.time() - t0) / 60:.0f}min")
    log(f"[4/4] sales: done, tokens={found}, skipped non-721={skipped_std}, "
        f"oversupply={skipped_supply}")


# ---------------------------------------------------------------- entry
def run(args):
    keys = opensea_keys()
    if not keys:
        log("error: OPENSEA_API_KEY is not set (env or .env)")
        return 1
    if not alchemy_key():
        log("error: ALCHEMY_API_KEY is not set (env or .env)")
        return 1

    idx = Index(args.index_dir)
    idx.ensure_dirs()
    ring = KeyRing(keys, OPENSEA_RPM_PER_KEY)

    log(f"building index in {args.index_dir} with {len(keys)} OpenSea key(s)")
    log(f"params: category={args.category} min-volume={args.min_volume} ETH "
        f"max-floor=${args.max_floor} max-supply={args.max_supply} "
        f"min-token-sale=${args.min_token_sale}")

    hist = fetch_history(idx.state("eth_usd_history.json"))
    prices = EthUsd(hist)
    eth_now = spot_price()
    log(f"eth/usd spot: {eth_now:.0f}")

    to_block = block_at(time.time())

    stage_catalog(idx, ring)
    stage_stats(idx, ring, args.category)
    cands = stage_filter(idx, args.min_volume, args.max_floor, eth_now)
    stage_sales(idx, cands, args.min_token_sale, args.max_supply, prices, to_block)

    meta = {
        "schema": 1,
        "tool_version": __version__,
        "built_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "chain": "ethereum",
        "params": {
            "category": args.category,
            "min_volume_eth": args.min_volume,
            "max_floor_usd": args.max_floor,
            "max_supply": args.max_supply,
            "min_token_sale_usd": args.min_token_sale,
            "markets_excluded": sorted(EXCLUDED_MARKETS),
            "token_standard": "ERC721 only",
        },
        "eth_usd_at_build": round(eth_now, 2),
        "scanned_until_block": to_block,
        "counts": {
            "candidate_collections": idx.count_lines(COLLECTIONS),
            "tokens": idx.count_lines(TOKENS),
        },
    }
    idx.save_meta(meta)
    log(f"index complete: {meta['counts']['tokens']} tokens "
        f"from {meta['counts']['candidate_collections']} collections")
    return 0
