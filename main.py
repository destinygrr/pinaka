# ─── main.py ─────────────────────────────────────────────────────────────────
# Entry point for the GitHub Actions PINAKA paper trading bot.
# All trading logic lives in engine.py (see REPO_LOGIC_NOTES).
import logging

from engine import run

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)


if __name__ == "__main__":
    run()
