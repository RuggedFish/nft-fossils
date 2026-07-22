"""dig: filter the index, check live OpenSea listings, report buyable fossils."""
import sys
import time
import urllib.error

from .config import alchemy_key, opensea_keys
from .ethusd import spot_price
from .http import KeyRing, get_json, post_json, url_alive
from .indexstore import Index
from .report import render

OPENSEA = "https://api.opensea.io/api/v2"
OPENSEA_RPM_PER_KEY = 55


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def qualifying_sales(token, min_sale):
    """Sales at/above the search threshold; counted by distinct buyer when known."""
    sales = [s for s in token.get("sales", []) if s["usd"] >= min_sale]
    buyers = {s["buyer"] for s in sales if s.get("buyer")}
    return sales, (len(buyers) if buyers else len(sales))


def filter_tokens(tokens, args):
    only = {s.strip() for s in args.only.split(",")} if args.only else None
    exclude = {s.strip() for s in args.exclude.split(",")} if args.exclude else set()
    out = []
    for t in tokens:
        if only is not None and t["slug"] not in only:
            continue
        if t["slug"] in exclude:
            continue
        if args.max_sale is not None and t["max_usd"] >= args.max_sale:
            continue
        if t["max_usd"] < args.min_sale:
            continue
        if args.sold_after and t["date"] < args.sold_after:
            continue
        if args.sold_before and t["date"] > args.sold_before:
            continue
        _, n = qualifying_sales(t, args.min_sale)
        if n < args.min_sales:
            continue
        t["n_sales"] = n
        out.append(t)
    return out


def best_listing_usd(ring, token, eth_now):
    """Current best fixed-price listing in USD, or None. ETH/WETH listings only."""
    url = f"{OPENSEA}/listings/collection/{token['slug']}/nfts/{token['token_id']}/best"
    try:
        d = get_json(url, headers={"x-api-key": ring.next()}, retries=3)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    price = (d.get("price") or {}).get("current") or {}
    if price.get("value") and price.get("currency") in ("ETH", "WETH"):
        eth = int(price["value"]) / 10 ** price.get("decimals", 18)
        return eth * eth_now
    return None


ERC721_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def count_nft_transfers(receipt):
    """ERC-721 Transfer events in a tx receipt (4 topics; ERC-20 Transfer has 3)."""
    return sum(1 for lg in receipt.get("logs", [])
               if lg.get("topics") and lg["topics"][0] == ERC721_TRANSFER
               and len(lg["topics"]) == 4)


def verify_single_nft_tx(key, tx):
    """True if the peak-sale tx moved exactly one NFT (i.e. price is the token's own)."""
    d = post_json(f"https://eth-mainnet.g.alchemy.com/v2/{key}",
                  {"jsonrpc": "2.0", "id": 1,
                   "method": "eth_getTransactionReceipt", "params": [tx]})
    receipt = d.get("result")
    if not receipt:
        return None
    return count_nft_transfers(receipt) == 1


def media_alive(ring, token):
    url = (f"{OPENSEA}/chain/ethereum/contract/{token['contract']}"
           f"/nfts/{token['token_id']}")
    try:
        d = get_json(url, headers={"x-api-key": ring.next()}, retries=2)
        img = (d.get("nft") or {}).get("image_url")
        if not img:
            return "no"
        return "yes" if url_alive(img) else "no"
    except Exception:
        return "?"


def run(args):
    idx = Index(args.index_dir)
    if not idx.has_meta():
        log(f"error: no index found in {args.index_dir} — "
            "run `nft-fossils fetch-index` first (or `build-index` to build your own)")
        return 1
    keys = opensea_keys()
    if not keys:
        log("error: OPENSEA_API_KEY is not set (env or .env) — needed to check live listings")
        return 1
    ring = KeyRing(keys, OPENSEA_RPM_PER_KEY)

    meta = idx.load_meta()
    if args.min_sale < meta["params"]["min_token_sale_usd"]:
        log(f"warning: --min-sale {args.min_sale} is below the index cutoff "
            f"(${meta['params']['min_token_sale_usd']}); tokens under the cutoff "
            "are not in the index at all")

    def emit(rows):
        out = render(rows, args.output)
        if args.out:
            with open(args.out, "w") as f:
                f.write(out + "\n")
            log(f"report written to {args.out}")
        else:
            print(out)

    tokens = list(idx.iter_tokens())
    matched = filter_tokens(tokens, args)
    log(f"index of {meta['built_at'][:10]}: {len(tokens)} tokens, "
        f"{len(matched)} match filters")
    if not matched:
        emit([])
        return 0
    log(f"checking live listings for {len(matched)} tokens "
        f"(~{len(matched) / ring.rpm:.0f} min on {len(keys)} key(s))")

    eth_now = spot_price()
    rows = []
    t0 = time.time()
    for i, t in enumerate(matched):
        try:
            usd = best_listing_usd(ring, t, eth_now)
        except Exception as e:
            log(f"  {t['slug']}#{t['token_id']}: listing check failed "
                f"({type(e).__name__}), skipping")
            usd = None
        if usd is not None and (args.max_price is None or usd <= args.max_price) \
                and (not args.min_drop or (usd > 0 and t["max_usd"] / usd >= args.min_drop)):
            t["listed_usd"] = round(usd, 2)
            t["drop"] = round(t["max_usd"] / usd) if usd > 0 else None
            rows.append(t)
        if (i + 1) % 50 == 0:
            rate = (i + 1) / (time.time() - t0) * 60
            log(f"  [{i + 1}/{len(matched)}] buyable so far: {len(rows)} "
                f"eta={(len(matched) - i - 1) / max(rate, 1):.0f}min")

    akey = alchemy_key()
    if akey and rows:
        log(f"verifying peak-sale txs on-chain for {len(rows)} finds")
        kept = []
        for t in rows:
            ok = verify_single_nft_tx(akey, t["tx"]) if t.get("tx") else None
            if ok is False:
                log(f"  {t['slug']}#{t['token_id']}: peak tx moved multiple NFTs "
                    "(bundle, no individual price) — dropped")
                continue
            if ok is None:
                log(f"  {t['slug']}#{t['token_id']}: tx receipt unavailable, keeping unverified")
            time.sleep(0.2)
            kept.append(t)
        rows = kept
    elif rows:
        log("note: ALCHEMY_API_KEY not set — peak-sale txs not verified on-chain "
            "(bundle sales may slip through)")

    if not args.skip_media_check and rows:
        log(f"probing media for {len(rows)} finds")
        for t in rows:
            t["media"] = media_alive(ring, t)

    if args.sort == "price":
        rows.sort(key=lambda t: t["listed_usd"])
    else:
        rows.sort(key=lambda t: -t["max_usd"])
    if args.top:
        rows = rows[:args.top]

    for t in rows:
        t["opensea_url"] = f"https://opensea.io/assets/ethereum/{t['contract']}/{t['token_id']}"
        t["tx_url"] = f"https://etherscan.io/tx/{t['tx']}" if t.get("tx") else ""

    emit(rows)
    log(f"done: {len(matched)} checked, {len(rows)} buyable"
        + (f" under ${args.max_price:g}" if args.max_price is not None else ""))
    return 0
