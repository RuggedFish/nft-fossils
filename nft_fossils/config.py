"""Keys and paths. API keys come from env / .env only — never from CLI args."""
import os

DEFAULT_INDEX_DIR = "./fossils-index"


def load_dotenv(path=".env"):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def opensea_keys():
    """OPENSEA_API_KEY may hold several comma-separated keys (round-robin)."""
    raw = os.environ.get("OPENSEA_API_KEY", "")
    return [k.strip() for k in raw.replace(";", ",").split(",") if k.strip()]


def alchemy_key():
    return os.environ.get("ALCHEMY_API_KEY", "").strip()
