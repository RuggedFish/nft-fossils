"""fetch-index: download the prebuilt index from a GitHub Release.
pack-index: bundle a locally built index into a release tarball (maintainer use)."""
import json
import os
import sys
import tarfile
import tempfile
import urllib.request

from .http import UA
from .indexstore import SHIPPED, Index

# Always points at the newest published index (asset name is stable across releases).
DEFAULT_INDEX_URL = ("https://github.com/RuggedFish/nft-fossils"
                     "/releases/latest/download/fossils-index.tar.gz")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def print_meta(idx):
    meta = idx.load_meta()
    p = meta["params"]
    log(f"index built:   {meta['built_at']}")
    if meta.get("updated_at"):
        log(f"last updated:  {meta['updated_at']}")
    log(f"chain:         {meta['chain']}")
    log(f"coverage:      {meta['counts']['tokens']} tokens "
        f"from {meta['counts']['candidate_collections']} collections")
    log(f"build params:  category={p['category']}, volume>={p['min_volume_eth']} ETH, "
        f"floor<${p['max_floor_usd']}, supply<={p['max_supply']}, "
        f"token sales>=${p['min_token_sale_usd']}, {p['token_standard']}")
    excl = p.get("markets_excluded", p.get("wash_markets_excluded"))
    log(f"markets:       all except {excl}")


def run_fetch(args):
    url = args.url or DEFAULT_INDEX_URL
    if not url:
        log("error: no index URL — pass --url <release tarball url> "
            "(no default release published yet)")
        return 1
    idx = Index(args.index_dir)
    os.makedirs(args.index_dir, exist_ok=True)
    log(f"downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r, \
            tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            tmp.write(chunk)
        path = tmp.name
    with tarfile.open(path) as tar:
        names = tar.getnames()
        bad = [n for n in names if n.startswith(("/", "..")) or ".." in n.split("/")]
        if bad:
            log(f"error: unsafe paths in archive: {bad[:3]}")
            return 1
        tar.extractall(args.index_dir)
    os.unlink(path)
    if not idx.has_meta():
        log("error: archive did not contain meta.json — not a fossils index?")
        return 1
    log(f"index unpacked into {args.index_dir}")
    print_meta(idx)
    return 0


def run_pack(args):
    idx = Index(args.index_dir)
    if not idx.has_meta():
        log(f"error: no index in {args.index_dir}")
        return 1
    meta = idx.load_meta()
    out = args.out or f"fossils-index-{meta['built_at'][:10]}.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        for name in SHIPPED:
            tar.add(idx.path(name), arcname=name)
    log(f"packed {out} ({os.path.getsize(out) / 1e6:.1f} MB)")
    log("release checklist: attach the tarball, put built_at date and build params "
        "in the release notes:")
    log(json.dumps(meta["params"], indent=2))
    return 0


def run_info(args):
    idx = Index(args.index_dir)
    if not idx.has_meta():
        log(f"no index in {args.index_dir} — run `nft-fossils fetch-index` "
            "or `nft-fossils build-index`")
        return 1
    print_meta(idx)
    return 0
