"""update-index: bring an existing index fully up to date without a full rescan.

Result is equivalent to a fresh build with the same params:
  1. re-walk the OpenSea catalog (catches collections created since the build)
  2. re-fetch stats for every collection in the category (catches newly-dead ones)
  3. recompute candidates with the params stored in meta.json
  4. sales: already-scanned contracts get an incremental walk from the previous
     block horizon (with overlap; duplicates are dropped by tx hash), brand-new
     candidates get a full walk
  5. merge into tokens.jsonl atomically, stamp meta with the new horizon

Resume-safe like build-index: interrupt and rerun anytime.
The OpenSea part (steps 1-2, a few hours) is irreducible: OpenSea has no
"changed since" API, and dead collections can only be found by re-checking floors.
"""
import datetime
import json
import os
import sys
import time

from .build import (OPENSEA_RPM_PER_KEY, contract_info, log, scan_contract_sales,
                    stage_catalog, stage_filter, stage_stats, token_record)
from .config import alchemy_key, opensea_keys
from .ethusd import EthUsd, block_at, fetch_history, spot_price
from .http import KeyRing
from .indexstore import COLLECTIONS, TOKENS, Index, read_done

OVERLAP_BLOCKS = 7200 * 3  # ~3 days of safety overlap; dedup makes it harmless
MAX_SALES_STORED = 10


def legacy_from_block(meta):
    """Horizon for indexes built before scanned_until_block existed:
    the build's sales stage took days, so back off generously from built_at."""
    built = datetime.datetime.fromisoformat(meta["built_at"]).timestamp()
    return block_at(built - 5 * 86400)


def stage_sales_update(idx, cands, params, prices, from_block, to_block):
    key = alchemy_key()
    base = f"https://eth-mainnet.g.alchemy.com/nft/v3/{key}"
    fully_scanned = read_done(idx.state("sales_done.txt"))
    done = read_done(idx.state("update_sales_done.txt"))
    cache = {c["contract"]: c for c in idx.iter_jsonl("state/contracts.jsonl")}
    todo = [c for c in cands if c["contract"] not in done]
    n_incr = sum(1 for c in todo if c["contract"] in fully_scanned)
    log(f"[4/5] sales delta: {len(todo)} contracts "
        f"({n_incr} incremental from block {from_block}, {len(todo) - n_incr} new full scans)")

    max_supply = params["max_supply"]
    min_token_sale = params["min_token_sale_usd"]
    found = 0
    t0 = time.time()
    with open(idx.state("update_new.jsonl"), "a") as fout, \
            open(idx.state("update_sales_done.txt"), "a") as fdone, \
            open(idx.state("sales_done.txt"), "a") as ffull, \
            open(idx.state("contracts.jsonl"), "a") as fcache:
        for ci, c in enumerate(todo):
            addr = c["contract"]
            try:
                info = contract_info(cache, fcache, base, addr)
            except Exception as e:
                log(f"  {c['slug']}: contract metadata failed ({type(e).__name__}), will retry")
                continue
            supply = int(info["total_supply"]) if str(info.get("total_supply") or "").isdigit() else None
            skip = (info.get("token_type") != "ERC721"
                    or (supply is not None and max_supply and supply > max_supply))
            if skip:
                fdone.write(addr + "\n")
                fdone.flush()
                continue
            start = from_block if addr in fully_scanned else 0
            try:
                best = scan_contract_sales(base, addr, prices, min_token_sale, start, to_block)
            except Exception as e:
                log(f"  {c['slug']} FAILED: {type(e).__name__}: {e} (will retry on next run)")
                continue
            for tid, sales in best.items():
                fout.write(json.dumps(token_record(c, supply, tid, sales)) + "\n")
                found += 1
            fout.flush()
            if start == 0:
                ffull.write(addr + "\n")  # future updates treat it as incremental
                ffull.flush()
            fdone.write(addr + "\n")
            fdone.flush()
            if (ci + 1) % 100 == 0:
                log(f"  [{ci + 1}/{len(todo)}] new/updated token records={found} "
                    f"elapsed={(time.time() - t0) / 60:.0f}min")
    log(f"[4/5] sales delta: done, {found} token records with new sales")


def scrub_bundles(tokens):
    """Drop bundle sales across a whole index: a (tx, price) shared by 2+ distinct
    tokens is one basket sold for one total — no individual price exists.
    Returns (clean_tokens, n_sales_dropped, n_tokens_dropped)."""
    owners = {}
    for t in tokens:
        for s in t["sales"]:
            owners.setdefault((s["tx"], s["eth"]), set()).add((t["contract"], t["token_id"]))
    bundles = {k for k, who in owners.items() if len(who) > 1}

    clean = []
    dropped_sales = 0
    for t in tokens:
        keep = [s for s in t["sales"] if (s["tx"], s["eth"]) not in bundles]
        dropped_sales += len(t["sales"]) - len(keep)
        if not keep:
            continue
        if len(keep) != len(t["sales"]):
            keep.sort(key=lambda s: -s["usd"])
            top = keep[0]
            t = dict(t, sales=keep, max_usd=top["usd"], max_eth=top["eth"],
                     date=top["date"], tx=top["tx"], market=top["market"])
        clean.append(t)
    return clean, dropped_sales, len(tokens) - len(clean)


def merge_tokens(existing, fresh, max_stored=MAX_SALES_STORED):
    """Merge fresh per-token records into existing ones; dedupe sales by tx hash."""
    by_key = {}
    for t in existing:
        by_key[(t["contract"], t["token_id"])] = t
    merged = added = 0
    for r in fresh:
        k = (r["contract"], r["token_id"])
        t = by_key.get(k)
        if t is None:
            by_key[k] = r
            added += 1
            continue
        seen = {s.get("tx") for s in t["sales"]}
        new = [s for s in r["sales"] if s.get("tx") not in seen]
        if not new:
            continue
        t["sales"] = sorted(t["sales"] + new, key=lambda s: -s["usd"])[:max_stored]
        top = t["sales"][0]
        t.update(max_usd=top["usd"], max_eth=top["eth"], date=top["date"],
                 tx=top["tx"], market=top["market"])
        merged += 1
    return list(by_key.values()), added, merged


def run(args):
    idx = Index(args.index_dir)
    if not idx.has_meta():
        log(f"error: no index in {args.index_dir} — nothing to update "
            "(run fetch-index or build-index first)")
        return 1
    keys = opensea_keys()
    if not keys:
        log("error: OPENSEA_API_KEY is not set (env or .env)")
        return 1
    if not alchemy_key():
        log("error: ALCHEMY_API_KEY is not set (env or .env)")
        return 1

    meta = idx.load_meta()
    params = meta["params"]
    idx.ensure_dirs()
    upd_path = idx.state("update.json")
    if os.path.exists(upd_path):
        with open(upd_path) as f:
            upd = json.load(f)
        log(f"resuming update started {upd['started_at']}")
    else:
        from_block = meta.get("scanned_until_block") or legacy_from_block(meta)
        upd = {
            "started_at": datetime.datetime.now(datetime.timezone.utc)
                          .isoformat(timespec="seconds"),
            "from_block": max(0, from_block - OVERLAP_BLOCKS),
            "to_block": block_at(time.time()),
        }
        # fresh catalog + stats sweeps for this update
        for name in ("catalog_state.json", "stats_done.txt", "stats.jsonl",
                     "update_sales_done.txt", "update_new.jsonl"):
            p = idx.state(name)
            if os.path.exists(p):
                os.unlink(p)
        with open(upd_path, "w") as f:
            json.dump(upd, f)

    log(f"updating index (params from meta: category={params['category']}, "
        f"volume>={params['min_volume_eth']} ETH, floor<${params['max_floor_usd']}); "
        f"blocks {upd['from_block']}..{upd['to_block']}")

    ring = KeyRing(keys, OPENSEA_RPM_PER_KEY)
    hist = fetch_history(idx.state("eth_usd_history.json"))
    prices = EthUsd(hist)
    eth_now = spot_price()

    stage_catalog(idx, ring)
    stage_stats(idx, ring, params["category"])
    cands = stage_filter(idx, params["min_volume_eth"], params["max_floor_usd"], eth_now)
    stage_sales_update(idx, cands, params, prices, upd["from_block"], upd["to_block"])

    log("[5/5] merging")
    tokens, added, merged = merge_tokens(
        list(idx.iter_tokens()), list(idx.iter_jsonl("state/update_new.jsonl")))
    tokens, ds, dt = scrub_bundles(tokens)
    if ds:
        log(f"[5/5] bundle scrub: dropped {ds} bundle sales, {dt} tokens left without clean sales")
    tmp = idx.path(TOKENS) + ".tmp"
    with open(tmp, "w") as f:
        for t in tokens:
            f.write(json.dumps(t) + "\n")
    os.replace(tmp, idx.path(TOKENS))

    meta["updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    meta["scanned_until_block"] = upd["to_block"]
    meta["eth_usd_at_build"] = round(eth_now, 2)
    meta["counts"] = {
        "candidate_collections": idx.count_lines(COLLECTIONS),
        "tokens": len(tokens),
    }
    idx.save_meta(meta)
    for name in ("update.json", "update_new.jsonl", "update_sales_done.txt"):
        p = idx.state(name)
        if os.path.exists(p):
            os.unlink(p)
    log(f"[5/5] update complete: {len(tokens)} tokens total "
        f"({added} new, {merged} got new sales)")
    return 0
