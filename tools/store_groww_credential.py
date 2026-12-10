"""Store one Groww credential in the macOS Keychain, safely. Run by the owner only.

    uv run python tools/store_groww_credential.py GROWW_ACCESS_TOKEN            # from clipboard
    uv run python tools/store_groww_credential.py GROWW_ACCESS_TOKEN --prompt   # hidden prompt
    uv run python tools/store_groww_credential.py GROWW_ACCESS_TOKEN --delete

By default the value is read from the clipboard (copy it on Groww's page
first), then the clipboard is cleared. This avoids macOS's 1024-character limit
on terminal input lines, which silently truncates pasted Groww tokens.
Surrounding spaces and line breaks are removed. The value must look like a
Groww credential: access tokens and API keys are JWTs, which are long
(hundreds of characters) and contain two dots.
If it does not, nothing is stored. Only the shape is printed, never the value.
"""

from __future__ import annotations

import argparse
import getpass
import subprocess
import sys

import keyring
import keyring.errors

from growalgo.security.secrets import KEYCHAIN_SERVICE, SecretName

JWT_NAMES = {SecretName.GROWW_ACCESS_TOKEN, SecretName.GROWW_API_KEY}
MIN_JWT_LEN = 100
MIN_SECRET_LEN = 16
JWT_DOTS = 2


def check(name: SecretName, value: str) -> str | None:
    """Return a problem description, or None if the value looks right."""
    if not value:
        return "nothing was pasted"
    if any(c.isspace() for c in value):
        return "it contains spaces or line breaks inside; copy it again in one piece"
    if name in JWT_NAMES and (value.count(".") != JWT_DOTS or len(value) < MIN_JWT_LEN):
        return (
            f"{name.value} should be a long token with two dots (a JWT, usually 300+ "
            f"characters); this has {len(value)} characters. Copy it from Groww's API-keys page"
        )
    if name is SecretName.GROWW_API_SECRET and len(value) < MIN_SECRET_LEN:
        return f"this is only {len(value)} characters; Groww's API secret is longer"
    return None


def main() -> int:
    names = [n.value for n in SecretName if n.value.startswith("GROWW_")]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", choices=names)
    parser.add_argument("--delete", action="store_true", help="remove the entry instead")
    parser.add_argument("--prompt", action="store_true", help="type/paste at a hidden prompt")
    args = parser.parse_args()
    name = SecretName(args.name)

    if args.delete:
        try:
            keyring.delete_password(KEYCHAIN_SERVICE, name.value)
            print(f"deleted {name.value}")
        except keyring.errors.PasswordDeleteError:
            print(f"{name.value} was not stored")
        return 0

    if args.prompt:
        value = getpass.getpass(f"Paste {name.value} (hidden), then press Enter: ").strip()
    else:
        value = read_clipboard().strip()
    problem = check(name, value)
    if problem:
        print(f"NOT stored: {problem}")
        return 1
    keyring.set_password(KEYCHAIN_SERVICE, name.value, value)
    if not args.prompt:
        clear_clipboard()
    print(
        f"stored {name.value}: {len(value)} characters"
        + ("" if args.prompt else "; clipboard cleared")
    )
    return 0


def read_clipboard() -> str:
    return subprocess.run(["/usr/bin/pbpaste"], capture_output=True, check=True, text=True).stdout


def clear_clipboard() -> None:
    subprocess.run(["/usr/bin/pbcopy"], input="", check=True, text=True)


if __name__ == "__main__":
    sys.exit(main())
