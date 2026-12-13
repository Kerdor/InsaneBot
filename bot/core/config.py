import os
from typing import Mapping, Optional

from dotenv import load_dotenv

load_dotenv()


def require_env(name: str, environ: Optional[Mapping[str, str]] = None) -> str:
    """Return a required environment variable or raise an actionable error."""
    source = os.environ if environ is None else environ
    value = source.get(name)
    if value is None or not value.strip():
        raise RuntimeError(
            f"Required environment variable '{name}' is missing or empty."
        )
    return value.strip()


TOKEN = require_env("token")

GUILD_IDS = [
    519209364280573954,  # TEST
]

DB_PATH = os.getenv("DB_PATH", "data/insanebot.db")

# MUSIC_INSTANCES = {
#     "music-1": {
#         "token": os.getenv("music_1_token"),
#         "discord_id": 1552327305932710000,
#     },
#     "music-2": {
#         "token": os.getenv("music_2_token"),
#         "discord_id": 1552328293099773975,
#     },
#     "music-3": {
#         "token": os.getenv("music_3_token"),
#         "discord_id": 1552329072024227861,
#     },
# }