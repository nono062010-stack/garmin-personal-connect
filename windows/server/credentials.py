"""Store keys in the current Windows user's Credential Manager."""
import argparse
import getpass
import re
import sys
import warnings

GARMIN = "Garmin Personal Connect/Garmin Personal API"
TUNNEL = "Garmin Personal Connect/OpenAI Secure MCP Tunnel"
NOT_FOUND = 1168


class CredentialError(RuntimeError):
    """A fixed credential error safe for stderr or MCP."""


def windows_vault():
    if sys.platform != "win32":
        raise CredentialError("This project uses Windows Credential Manager for live access.")
    import win32cred
    return win32cred


def valid_key(key):
    return isinstance(key, str) and bool(re.fullmatch(r"[\x21-\x7e]{1,1279}", key))


def load_key(target):
    try:
        vault = windows_vault()
        credential = vault.CredRead(target, vault.CRED_TYPE_GENERIC, 0)
        key = credential["CredentialBlob"].decode("utf-16-le")
    except Exception as error:
        if getattr(error, "winerror", None) == NOT_FOUND:
            raise CredentialError("The required key is missing from Windows Credential Manager.") from None
        raise CredentialError("The key could not be read from Windows Credential Manager.") from None
    if not valid_key(key):
        raise CredentialError("The stored key is invalid.")
    return key


def load_garmin_key():
    return load_key(GARMIN)


def store_key(target, key):
    if not valid_key(key):
        raise CredentialError("The key is empty or invalid. Enter it without spaces.")
    vault = windows_vault()
    vault.CredWrite({
        "Type": vault.CRED_TYPE_GENERIC,
        "TargetName": target,
        "CredentialBlob": key,
        "Persist": vault.CRED_PERSIST_LOCAL_MACHINE,
        "UserName": "Garmin Personal Connect",
    }, 0)


def remove_key(target):
    vault = windows_vault()
    try:
        vault.CredDelete(target, vault.CRED_TYPE_GENERIC, 0)
    except Exception as error:
        if getattr(error, "winerror", None) != NOT_FOUND:
            raise


def main():
    parser = argparse.ArgumentParser(description="Manage this project's credentials in Windows Credential Manager.")
    parser.add_argument("action", choices=("set", "check", "remove"))
    parser.add_argument("credential", choices=("garmin", "tunnel"))
    args = parser.parse_args()
    target = GARMIN if args.credential == "garmin" else TUNNEL

    try:
        if args.action == "set":
            windows_vault()
            if not (sys.stdin.isatty() and sys.stderr.isatty()):
                raise CredentialError("Use a private interactive Windows terminal.")
            if target == GARMIN:
                print("Confirm current Garmin account and Personal API eligibility, the signed-in terms,")
                print("and any required parent or guardian permission. For ChatGPT use, confirm")
                print("that sending the selected activity summaries to OpenAI is permitted.")
                if input("Type CONFIRMED to proceed: ") != "CONFIRMED":
                    print("Credential setup cancelled.")
                    return 1
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                key = getpass.getpass("Enter the key in this terminal (hidden): ")
            store_key(target, key)
            print("Credential saved in Windows Credential Manager.")
        elif args.action == "check":
            load_key(target)
            print("Credential is present in Windows Credential Manager.")
        else:
            remove_key(target)
            print("Credential is absent from Windows Credential Manager.")
        return 0
    except CredentialError as error:
        print(error, file=sys.stderr)
    except (KeyboardInterrupt, EOFError):
        print("Credential operation cancelled.", file=sys.stderr)
    except Exception:
        print("Credential operation failed. Use a private Windows terminal and check Credential Manager.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
