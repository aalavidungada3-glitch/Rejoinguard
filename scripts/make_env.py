"""Creates .env with new random passwords:  python -m scripts.make_env"""
import secrets
import sys
from pathlib import Path

NAMES = ["POSTGRES_PASSWORD", "RG_OWNER_PASSWORD", "RG_PASSWORD", "ACCESS_PASSWORD", "ACCESS_VIEW_PASSWORD",
         "TEXTILE_PASSWORD", "BOOKING_PASSWORD", "PHARMACY_PASSWORD", "ADAPTER_SECRET"]

def main(path=Path(".env")) -> int:
    if path.exists():
        print(".env already exists. The databases use its passwords, so it was not changed.")
        return 1
    lines = [f"{name}={secrets.token_hex(24)}" for name in NAMES]
    lines += ["# Development only. Remove both lines before real use.",
              "ADAPTER_HTTP_HOSTS=booking", "DEMO_PAGE=1"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    path.chmod(0o600)
    print("Created .env. Do not share it or add it to Git.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
