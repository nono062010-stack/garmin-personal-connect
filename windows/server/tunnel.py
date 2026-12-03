"""Run OpenAI tunnel-client with a runtime key from Windows Credential Manager."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from credentials import CredentialError, TUNNEL, load_key


def launch(binary, action, config):
    if not binary.is_file() or not config.is_file():
        raise CredentialError("Specify the OpenAI tunnel-client executable and its local profile YAML.")
    child_env = {
        name: value for name, value in os.environ.items()
        if not name.upper().startswith(("MCP_", "CONTROL_PLANE_", "TUNNEL_CLIENT_", "LOG_", "HEALTH_"))
        and name.upper() not in {"OPENAI_API_KEY", "OPENAI_ADMIN_KEY"}
    }
    child_env["CONTROL_PLANE_API_KEY"] = load_key(TUNNEL)
    args = [
        str(binary), action, "--config", str(config),
        "--control-plane.base-url", "https://api.openai.com",
        "--control-plane.api-key", "env:CONTROL_PLANE_API_KEY",
        "--log.http-raw-unsafe=false", "--log.level", "warn",
    ]
    if action == "doctor":
        args.append("--explain")
    else:
        args.extend(["--health.listen-addr", "127.0.0.1:8080", "--allow-remote-ui=false"])
    return subprocess.run(args, env=child_env, check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("doctor", "run"))
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    args = parser.parse_args()
    try:
        return launch(args.binary.resolve(), args.action, args.config.resolve())
    except CredentialError as error:
        print(error, file=sys.stderr)
    except OSError:
        print("OpenAI tunnel-client could not be started.", file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
