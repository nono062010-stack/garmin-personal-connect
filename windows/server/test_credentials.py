import io
import sys
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import credentials
import tunnel


class CredentialTests(unittest.TestCase):
    @patch.object(credentials, "windows_vault")
    def test_vault_uses_distinct_targets_and_local_machine_persistence(self, backend):
        vault = backend.return_value
        credentials.store_key(credentials.TUNNEL, "synthetic-entry")
        written, flags = vault.CredWrite.call_args.args
        self.assertEqual(flags, 0)
        self.assertEqual(written["TargetName"], credentials.TUNNEL)
        self.assertEqual(written["Persist"], vault.CRED_PERSIST_LOCAL_MACHINE)
        self.assertEqual(written["CredentialBlob"], "synthetic-entry")
        vault.CredRead.return_value = {"CredentialBlob": "synthetic-entry".encode("utf-16-le")}
        self.assertEqual(credentials.load_key(credentials.TUNNEL), "synthetic-entry")
        credentials.remove_key(credentials.TUNNEL)
        vault.CredDelete.assert_called_once_with(credentials.TUNNEL, vault.CRED_TYPE_GENERIC, 0)
        self.assertNotEqual(credentials.GARMIN, credentials.TUNNEL)

    @patch.object(credentials, "windows_vault")
    @patch.object(credentials.getpass, "getpass")
    def test_set_rejects_noninteractive_and_unconfirmed_garmin(self, prompt, vault):
        with patch.object(sys, "argv", ["credentials.py", "set", "garmin"]):
            with patch.object(sys, "stdin", io.StringIO()), patch.object(sys, "stderr", io.StringIO()):
                self.assertEqual(credentials.main(), 1)
            with patch.object(sys.stdin, "isatty", return_value=True), \
                    patch.object(sys.stderr, "isatty", return_value=True), \
                    patch("builtins.input", return_value="cancel"), patch("builtins.print"):
                self.assertEqual(credentials.main(), 1)
        prompt.assert_not_called()
        vault.return_value.CredWrite.assert_not_called()

    @patch.object(credentials, "windows_vault")
    def test_credential_errors_do_not_echo_storage_errors(self, vault):
        vault.return_value.CredRead.side_effect = OSError("synthetic-confidential-value")
        with self.assertRaisesRegex(credentials.CredentialError, "could not be read") as error:
            credentials.load_garmin_key()
        self.assertNotIn("synthetic-confidential-value", str(error.exception))

    @unittest.skipUnless(sys.platform == "win32", "Requires Windows Credential Manager")
    def test_native_vault_round_trip_rotation_and_deletion(self):
        target = "Garmin Personal Connect/Test/" + uuid.uuid4().hex
        try:
            credentials.store_key(target, "synthetic-test-entry")
        except Exception as error:
            if getattr(error, "winerror", None) == 1312:
                self.skipTest("Windows Credential Manager requires an interactive user logon session")
            raise
        try:
            self.assertEqual(credentials.load_key(target), "synthetic-test-entry")
            credentials.store_key(target, "synthetic-replacement")
            self.assertEqual(credentials.load_key(target), "synthetic-replacement")
        finally:
            credentials.remove_key(target)
        with self.assertRaisesRegex(credentials.CredentialError, "missing"):
            credentials.load_key(target)


class TunnelTests(unittest.TestCase):
    def test_tunnel_key_only_enters_child_environment(self):
        with TemporaryDirectory() as folder:
            binary = Path(folder) / "tunnel-client.exe"
            config = Path(folder) / "garmin-demo.yaml"
            binary.touch()
            config.touch()
            key = "synthetic-tunnel-key"
            with patch.dict(tunnel.os.environ, {"LOG_HTTP_RAW_UNSAFE": "true", "OPENAI_ADMIN_KEY": "synthetic-admin"}), \
                    patch.object(tunnel, "load_key", return_value=key) as load, \
                    patch.object(tunnel.subprocess, "run", return_value=Mock(returncode=0)) as run:
                self.assertEqual(tunnel.launch(binary, "run", config), 0)
            load.assert_called_once_with(credentials.TUNNEL)
            args = run.call_args.args[0]
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["CONTROL_PLANE_API_KEY"], key)
            self.assertNotIn(key, " ".join(args))
            self.assertNotIn("OPENAI_ADMIN_KEY", env)
            self.assertNotIn("LOG_HTTP_RAW_UNSAFE", env)
            self.assertIn("--log.http-raw-unsafe=false", args)
            self.assertIn("127.0.0.1:8080", args)
