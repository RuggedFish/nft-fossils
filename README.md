# nft-fossils

**Dig up NFT fossils: tokens that once sold for serious money and now go for a tiny fraction of that.**

At the peak of the bull run people paid five- and six-figure sums for PFP NFTs. Those tokens still exist — sitting in dead collections, some listed at a thousandth of their former price. This tool finds them.

- Walks the entire OpenSea Ethereum catalog and keeps collections that once traded heavily but whose prices have since collapsed
- Finds tokens with verified six/five-figure historical sales (on-chain tx as proof)
- Checks which of them are listed on OpenSea right now, within your budget
- Zero dependencies: pure Python stdlib, `python3 >= 3.9`

## Quickstart

```bash
git clone https://github.com/RuggedFish/nft-fossils && cd nft-fossils
export OPENSEA_API_KEY=<your key>        # or put it in .env

python3 -m nft_fossils fetch-index       # prebuilt index from the latest release
python3 -m nft_fossils dig --min-sale 30000 --max-price 100
```

Example output — complete results for this search window, real run of 2026-07-22 (listings live at that moment):

| collection | token_id | peak_sale_usd | peak_sale_date | big_sales | buy_now_usd | drop | media | proof_tx | listing |
|---|---|---|---|---|---|---|---|---|---|
| FLUF World | 1755 | 90044 | 2022-01-20 | 1 | 85.68 | x1051 | yes | [tx](https://etherscan.io/tx/0x72a5850f51f0571e02a7ee46a9cf283d29b11204ff7a989031835ef3d60dc345) | [listing](https://opensea.io/assets/ethereum/0xccc441ac31f02cd96c153db6fd5fe0a2f4e6a68d/1755) |
| Monster Ape Club | 4830 | 36870 | 2022-02-11 | 1 | 37.66 | x979 | yes | [tx](https://etherscan.io/tx/0x3c6b2015665864dd769bc98c1b6f92301871c27aaf0cb7cc3fab4467caaf2a6f) | [listing](https://opensea.io/assets/ethereum/0x32ddbb0fc65bb53e1f7d6dc1c2a713e9a695b75b/4830) |
| Anata | 1979 | 41274 | 2022-04-26 | 1 | 95.96 | x430 | yes | [tx](https://etherscan.io/tx/0x421d3cd06302519ad56d0a6bc30fd423fde03474cd189f225e21bc849d6c82eb) | [listing](https://opensea.io/assets/ethereum/0xf729f878f95548bc7f14b127c96089cf121505f8/1979) |
| Loser Club Official | 8127 | 39019 | 2023-04-09 | 2 | 94.14 | x414 | yes | [tx](https://etherscan.io/tx/0x0b5470e10bfa2f7e95576d3550f421f0a69d72e0a07576eb01a66ea29bc38de2) | [listing](https://opensea.io/assets/ethereum/0x709d30f1f60f03d85a0ef33142ef3259392dc9e1/8127) |
| MekaVerse | 5443 | 31167 | 2021-10-20 | 1 | 85.3 | x365 | yes | [tx](https://etherscan.io/tx/0x284184be1167a4110556cbd791edc95491e7ff43dc80f95f55dd88cd5c07fb5f) | [listing](https://opensea.io/assets/ethereum/0x9a534628b4062e123ce7ee2222ec20b86e16ca8f/5443) |
| Sneaky Vampire Syndicate | 4630 | 34309 | 2021-09-14 | 1 | 95.77 | x358 | yes | [tx](https://etherscan.io/tx/0x81a1bf9b5885cfb560c639f69011b1f8781d47b2841a158b4ce418d3de872fd0) | [listing](https://opensea.io/assets/ethereum/0x219b8ab790decc32444a6600971c7c3718252539/4630) |
| Crypto Bull Society | 6268 | 34408 | 2021-12-07 | 1 | 97.9 | x351 | yes | [tx](https://etherscan.io/tx/0x7e32688cfe8ae933991c4f17f064830250d3112f5c36214fb5c4354e00f29deb) | [listing](https://opensea.io/assets/ethereum/0x469823c7b84264d1bafbcd6010e9cdf1cac305a3/6268) |

Every row carries a `proof_tx` link — the on-chain transaction of the historical sale, so any number in the table can be checked in one click.

## How it works

Two layers:

1. **The index** — a database of `token -> its big historical sales (USD at sale date, tx hash, buyer)`. Historical sales are facts; they don't go stale. A prebuilt index ships with the release — its build date and parameters are in the release notes and in `nft-fossils info` — and `update-index` brings it fully up to date in a few hours whenever you want fresher data. Building from scratch instead takes about a day and needs OpenSea + Alchemy keys; using the prebuilt one takes seconds.
2. **The live check** — at `dig` time the tool filters the index and queries OpenSea for current best listings. Prices you see are always live.

USD conversion uses the daily ETH/USD close at the sale date (Binance public data).

## `dig` options

| flag | meaning | default |
|---|---|---|
| `--min-sale` | min historical sale, USD | 10000 |
| `--max-sale` | max historical sale, USD (exclusive) — scan a band not covered by a previous run | — |
| `--max-price` | max current listing, USD | any listed |
| `--min-sales` | min number of distinct big sales (2+ cuts most wash trades) | 1 |
| `--min-drop` | min peak-to-price ratio (e.g. `100` = fell 100× or more) | — |
| `--sold-after` / `--sold-before` | peak sale date window, `YYYY-MM-DD` | — |
| `--top` / `--sort` | top N; sort by `sale` (biggest peak sale) or `price` (cheapest now) | all, `sale` |
| `--only` / `--exclude` | collection slug allow/deny lists, comma-separated | — |
| `--output` / `--out` | `md` / `csv` / `json`; write to file | `md`, stdout |
| `--skip-media-check` | don't probe whether token media is still alive | off |

## Build your own index

```bash
export OPENSEA_API_KEY=<key>             # several keys comma-separated = faster
export ALCHEMY_API_KEY=<key>
python3 -m nft_fossils build-index --max-floor 500 --min-volume 100
```

Takes hours (full OpenSea catalog walk + per-collection sales history). Fully resume-safe: interrupt and rerun anytime, it continues where it stopped. Index selection parameters (`--category`, `--min-volume`, `--max-floor`, `--max-supply`, `--min-token-sale`) define what "dead but once traded" means — the values used for the shipped index are documented in the release notes.

### Keep it fresh

```bash
python3 -m nft_fossils update-index
```

Brings any index (downloaded or self-built) fully up to date — the result is equivalent to a fresh build with the same parameters, at a fraction of the cost: on-chain sales are fetched incrementally from the last scanned block; only the OpenSea sweep (re-checking which collections have died since — a few hours) can't be incremental, because OpenSea has no "changed since" API. Resume-safe like everything else.

## Honesty notes

- **Marketplace coverage.** Historical sales are counted from OpenSea (Wyvern and Seaport) and Blur; sales on other marketplaces, LooksRare and X2Y2 among them, are not included. Keep in mind that any "big sale" can in principle be faked by a wash trader — use `--min-sales 2` (requires two big sales to *distinct* buyers) to cut most of that risk.
- **Bundle sales are excluded.** When several NFTs sell in one transaction for one total price, no individual price exists — data providers attribute the full sum to every token, silently inflating "peaks" several-fold. The scanner drops such sales (same tx + same price across tokens), and `dig` additionally checks every find's peak-sale tx receipt on-chain: more than one NFT transferred → the find is discarded (needs `ALCHEMY_API_KEY`; skipped with a warning otherwise). Ordinary cart checkouts (one tx, per-item prices) are unaffected.
- **ERC-1155 is excluded by design.** An 1155 token_id exists in many copies, so "this NFT once sold for $X" would be false for the copy you'd buy. ERC-721 only.
- **The index has a horizon.** It is complete up to its build/update date (shown by `nft-fossils info`). Anything that happened after — new big sales, collections that died since — is missing until you run `update-index`.
- **Only OpenSea fixed-price listings in ETH/WETH count as "buyable".** A token listed elsewhere, in another currency, or on auction shows up as not listed.
- **This is not financial advice.** These tokens are cheap because nobody wants them. Buy them as artifacts of crypto history, not as investments.

## Keys

| key | needed for | where to get |
|---|---|---|
| `OPENSEA_API_KEY` | `dig`, `build-index`, `update-index` | https://docs.opensea.io/reference/api-keys |
| `ALCHEMY_API_KEY` | `build-index`, `update-index` | https://dashboard.alchemy.com (free tier is fine) |

## License

MIT
