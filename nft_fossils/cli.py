"""nft-fossils CLI: dig up NFTs that once sold for serious money and go for a tiny fraction of that now."""
import argparse

from . import __version__, build, dig, fetch, update
from .config import DEFAULT_INDEX_DIR, load_dotenv


def main(argv=None):
    load_dotenv()
    p = argparse.ArgumentParser(
        prog="nft-fossils",
        description="Dig up NFT fossils: tokens that once sold for serious money "
                    "and now go for a tiny fraction of that. Ethereum mainnet only.",
    )
    p.add_argument("--version", action="version", version=f"nft-fossils {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_index_dir(sp):
        sp.add_argument("--index-dir", default=DEFAULT_INDEX_DIR,
                        help=f"index location (default: {DEFAULT_INDEX_DIR})")

    sp = sub.add_parser("fetch-index", help="download the prebuilt index (no API keys needed)")
    add_index_dir(sp)
    sp.add_argument("--url", default="", help="index tarball URL (defaults to latest release)")
    sp.set_defaults(func=fetch.run_fetch)

    sp = sub.add_parser(
        "dig", aliases=["search"],
        help="find buyable fossils: filter the index + check live OpenSea listings "
             "(needs OPENSEA_API_KEY)")
    add_index_dir(sp)
    sp.add_argument("--min-sale", type=float, default=10_000,
                    help="min historical sale, USD (default: 10000)")
    sp.add_argument("--max-sale", type=float, default=None,
                    help="max historical sale, USD, exclusive — e.g. to scan a band "
                         "not covered by a previous run (default: no cap)")
    sp.add_argument("--max-price", type=float, default=None,
                    help="max current listing price, USD (default: any listed)")
    sp.add_argument("--min-sales", type=int, default=1,
                    help="min number of distinct big sales; 2+ cuts most wash trades (default: 1)")
    sp.add_argument("--min-drop", type=float, default=None,
                    help="min peak-to-price ratio, e.g. 100 = fell 100x or more")
    sp.add_argument("--sold-after", default=None, metavar="YYYY-MM-DD",
                    help="peak sale happened on/after this date")
    sp.add_argument("--sold-before", default=None, metavar="YYYY-MM-DD",
                    help="peak sale happened on/before this date")
    sp.add_argument("--top", type=int, default=0, help="show only top N results")
    sp.add_argument("--sort", choices=["sale", "price"], default="sale",
                    help="sale: biggest historical sale first; price: cheapest first")
    sp.add_argument("--only", default="", help="comma-separated collection slugs to include")
    sp.add_argument("--exclude", default="", help="comma-separated collection slugs to skip")
    sp.add_argument("--output", choices=["md", "csv", "json"], default="md",
                    help="report format (default: md)")
    sp.add_argument("--out", default="", help="write report to file instead of stdout")
    sp.add_argument("--skip-media-check", action="store_true",
                    help="skip probing whether token media is still alive")
    sp.set_defaults(func=dig.run)

    sp = sub.add_parser(
        "build-index",
        help="build the index from scratch (hours; needs OPENSEA_API_KEY + ALCHEMY_API_KEY); "
             "resume-safe: rerun after any interruption")
    add_index_dir(sp)
    sp.add_argument("--category", default="PFPS",
                    help="OpenSea category, comma-separated or 'all' (default: PFPS)")
    sp.add_argument("--min-volume", type=float, default=100,
                    help="min lifetime collection volume, ETH (default: 100)")
    sp.add_argument("--max-floor", type=float, default=500,
                    help="max current collection floor, USD — deadness filter (default: 500)")
    sp.add_argument("--max-supply", type=int, default=10_000,
                    help="max collection supply (default: 10000)")
    sp.add_argument("--min-token-sale", type=float, default=10_000,
                    help="index cutoff: keep tokens with a sale above this, USD (default: 10000)")
    sp.set_defaults(func=build.run)

    sp = sub.add_parser(
        "update-index",
        help="bring an existing index fully up to date (few hours; needs both keys); "
             "equivalent to a fresh build, resume-safe")
    add_index_dir(sp)
    sp.set_defaults(func=update.run)

    sp = sub.add_parser("info", help="show local index metadata (date, params, coverage)")
    add_index_dir(sp)
    sp.set_defaults(func=fetch.run_info)

    sp = sub.add_parser("pack-index", help="bundle a built index into a release tarball")
    add_index_dir(sp)
    sp.add_argument("--out", default="", help="output tarball path")
    sp.set_defaults(func=fetch.run_pack)

    args = p.parse_args(argv)
    return args.func(args)
