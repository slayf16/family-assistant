"""Run development Compose checks or stop the stack without printing credentials."""

import json
import re
import subprocess
import sys


def main():
    stop = sys.argv[1:] == ["--down"]
    command = ["down"] if stop else ["config", "--format", "json"]
    try:
        result = subprocess.run(
            ["docker", "compose", *command],
            capture_output=True,
            check=False,
        )
    except FileNotFoundError:
        print("Docker CLI not found. See README.md.", file=sys.stderr)
        return 1
    if result.returncode:
        missing = re.search(
            rb"\brequired variable (POSTGRES_DB|POSTGRES_USER|POSTGRES_PASSWORD|HTTPS_PORT) is missing\b",
            result.stderr,
        )
        if missing:
            name = missing[1].decode("ascii")
            print(f"{name} is required. Set it in .env or in the process environment.", file=sys.stderr)
        elif stop:
            print("Could not stop the development stack. Check Docker and .env syntax.", file=sys.stderr)
        else:
            print("Invalid Compose configuration. Check .env syntax and HTTPS_PORT (1–65535).", file=sys.stderr)
        return result.returncode

    if stop:
        print("Development stack stopped. Volumes retained.")
        return 0

    ports = json.loads(result.stdout)["services"]["caddy"].get("ports", [])
    published = str(ports[0].get("published", "")) if len(ports) == 1 else ""
    if not published.isascii() or not published.isdecimal() or not 1 <= int(published) <= 65535:
        print("HTTPS_PORT must be an integer from 1 to 65535.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
