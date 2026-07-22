"""Report rendering: markdown table (default), csv, json."""
import csv
import io
import json

COLUMNS = [
    ("collection", lambda t: t["name"] or t["slug"]),
    ("token_id", lambda t: t["token_id"]),
    ("peak_sale_usd", lambda t: t["max_usd"]),
    ("peak_sale_date", lambda t: t["date"]),
    ("big_sales", lambda t: t.get("n_sales", "")),
    ("buy_now_usd", lambda t: t.get("listed_usd", "")),
    ("drop", lambda t: f"x{t['drop']}" if t.get("drop") else ""),
    ("media", lambda t: t.get("media", "-")),
    ("proof_tx", lambda t: t.get("tx_url", "")),
    ("listing", lambda t: t.get("opensea_url", "")),
]


def render(rows, fmt):
    if fmt == "json":
        return json.dumps(rows, indent=2)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([name for name, _ in COLUMNS])
        for t in rows:
            w.writerow([get(t) for _, get in COLUMNS])
        return buf.getvalue().rstrip("\n")
    # markdown
    if not rows:
        return "*No buyable fossils matched — try loosening the filters.*"
    lines = [
        "| " + " | ".join(name for name, _ in COLUMNS) + " |",
        "|" + "---|" * len(COLUMNS),
    ]
    for t in rows:
        lines.append("| " + " | ".join(str(get(t)) for _, get in COLUMNS) + " |")
    return "\n".join(lines)
