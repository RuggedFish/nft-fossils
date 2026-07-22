"""On-disk index layout.

<index-dir>/
  meta.json          - build date, params, counts  (shipped)
  collections.jsonl  - candidate collections + stats snapshot  (shipped)
  tokens.jsonl       - one line per token with qualifying sales history  (shipped)
  state/             - resume state for build-index (local only, not shipped)
"""
import json
import os

META = "meta.json"
COLLECTIONS = "collections.jsonl"
TOKENS = "tokens.jsonl"
SHIPPED = [META, COLLECTIONS, TOKENS]


class Index:
    def __init__(self, root):
        self.root = root

    def path(self, name):
        return os.path.join(self.root, name)

    @property
    def state_dir(self):
        return self.path("state")

    def state(self, name):
        return os.path.join(self.state_dir, name)

    def ensure_dirs(self):
        os.makedirs(self.state_dir, exist_ok=True)

    def has_meta(self):
        return os.path.exists(self.path(META))

    def load_meta(self):
        with open(self.path(META)) as f:
            return json.load(f)

    def save_meta(self, meta):
        with open(self.path(META), "w") as f:
            json.dump(meta, f, indent=2)

    def iter_jsonl(self, name):
        p = self.path(name)
        if not os.path.exists(p):
            return
        with open(p) as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)

    def iter_tokens(self):
        yield from self.iter_jsonl(TOKENS)

    def iter_collections(self):
        yield from self.iter_jsonl(COLLECTIONS)

    def count_lines(self, name):
        p = self.path(name)
        if not os.path.exists(p):
            return 0
        with open(p) as f:
            return sum(1 for line in f if line.strip())


def read_done(path):
    if not os.path.exists(path):
        return set()
    with open(path) as f:
        return set(f.read().split())
