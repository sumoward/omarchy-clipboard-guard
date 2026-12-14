#!/usr/bin/env python3
"""Unit and CLI integration tests for omarchy-clipboard-guard."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "omarchy-clipboard-guard"


class ClipboardGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.xdg_config = self.base / "config"
        self.xdg_state = self.base / "state"
        self.omarchy_state = self.xdg_state / "omarchy"
        self.history_file = self.omarchy_state / "clipboard-history.json"
        self.home.mkdir(parents=True)
        self.omarchy_state.mkdir(parents=True)

        # Fake wl-copy that logs invocations
        self.bin_dir = self.base / "bin"
        self.bin_dir.mkdir()
        self.wl_log = self.base / "wl-copy.log"
        wl_copy = self.bin_dir / "wl-copy"
        wl_copy.write_text(
            f'#!/bin/sh\necho "$*" >> "{self.wl_log}"\n',
            encoding="utf-8",
        )
        wl_copy.chmod(0o755)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(
        self,
        *args: str,
        now: int | None = None,
        expect_rc: int = 0,
        env_overrides: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["HOME"] = str(self.home)
        env["XDG_CONFIG_HOME"] = str(self.xdg_config)
        env["XDG_STATE_HOME"] = str(self.xdg_state)
        env["PATH"] = f"{self.bin_dir}:{env.get('PATH', '')}"
        env["OMARCHY_CLIPBOARD_GUARD_NO_NOTIFY"] = "1"
        if now is not None:
            env["OMARCHY_CLIPBOARD_GUARD_NOW"] = str(now)
        if env_overrides:
            env.update(env_overrides)
        res = subprocess.run(
            [sys.executable, str(CLI), *args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            res.returncode,
            expect_rc,
            msg=f"CLI args={args} rc={res.returncode} stdout={res.stdout!r} stderr={res.stderr!r}",
        )
        return res

    def write_history(self, payload: object) -> None:
        self.history_file.write_text(json.dumps(payload), encoding="utf-8")

    def read_history(self) -> object:
        return json.loads(self.history_file.read_text(encoding="utf-8"))

    def test_status_defaults_and_json_shape(self) -> None:
        res = self.run_cli("status", "--json", now=1000)
        data = json.loads(res.stdout)
        self.assertFalse(data["ephemeral"])
        self.assertTrue(data["auto_scrub"])
        self.assertEqual(data["ttl_seconds"], 30)
        self.assertEqual(data["scrubbed_count"], 0)
        self.assertEqual(data["purged_count"], 0)
        self.assertEqual(data["protection_state"], "protected")

        state_mode = stat.S_IMODE(Path(data["state_path"]).stat().st_mode)
        self.assertEqual(state_mode, 0o600)

    def test_ephemeral_and_auto_scrub_and_ttl_controls(self) -> None:
        res = self.run_cli("ephemeral", "on", "--json")
        self.assertTrue(json.loads(res.stdout)["ephemeral"])

        res = self.run_cli("ephemeral", "toggle", "--json")
        self.assertFalse(json.loads(res.stdout)["ephemeral"])

        res = self.run_cli("auto-scrub", "off", "--json")
        self.assertFalse(json.loads(res.stdout)["auto_scrub"])
        self.assertEqual(json.loads(res.stdout)["protection_state"], "idle")

        res = self.run_cli("auto-scrub", "on", "--json")
        self.assertTrue(json.loads(res.stdout)["auto_scrub"])

        res = self.run_cli("set-ttl", "60", "--json")
        self.assertEqual(json.loads(res.stdout)["ttl_seconds"], 60)

        self.run_cli("set-ttl", "-5", expect_rc=2)

    def test_secret_patterns_ttl_and_expiration(self) -> None:
        # Synthetic test fixtures matching each secret pattern class
        fake_aws = "AKIA" + "IOSFODNN7EXAMPLE"
        fake_ghp = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        fake_openai = "sk-proj-" + "AbCdEfGhIjKlMnOpQrStUvWxYz012345"
        fake_anthropic = "sk-ant-" + "api03-AbCdEfGhIjKlMnOpQrStUvWxYz"
        fake_stripe = "sk_live_" + "1234567890abcdef12345678"
        fake_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
        fake_pem = "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAAB3NzaC1yc2E\n-----END OPENSSH PRIVATE KEY-----"
        fake_bearer = "Authorization: Bearer " + "aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789"

        self.write_history(
            [
                {"id": "1", "content": "regular harmless note"},
                {"id": "2", "content": fake_aws},
                {"id": "3", "content": fake_ghp},
                {"id": "4", "content": fake_openai},
                {"id": "5", "content": fake_anthropic},
                {"id": "6", "content": fake_stripe},
                {"id": "7", "content": fake_jwt},
                {"id": "8", "content": fake_pem},
                {"id": "9", "content": fake_bearer},
            ]
        )

        # At t=1000 with default 30s TTL: secrets should be tracked, not yet scrubbed
        r1 = json.loads(self.run_cli("scrub", "--json", now=1000).stdout)
        self.assertEqual(r1["scrubbed"], 0)
        self.assertEqual(r1["pending_secrets"], 8)
        self.assertEqual(len(self.read_history()), 9)

        # Verify plaintext secrets are never stored in state.json
        state_text = (self.omarchy_state / "clipboard-guard" / "state.json").read_text(encoding="utf-8")
        self.assertNotIn(fake_aws, state_text)
        self.assertNotIn(fake_ghp, state_text)

        # At t=1029: still pending (1s left)
        status = json.loads(self.run_cli("status", "--json", now=1029).stdout)
        self.assertEqual(status["pending_secrets"], 8)
        self.assertEqual(status["next_scrub_in"], 1)

        # At t=1030: all 8 secrets expire and are scrubbed, harmless note remains
        r2 = json.loads(self.run_cli("scrub", "--json", now=1030).stdout)
        self.assertEqual(r2["scrubbed"], 8)
        self.assertEqual(r2["pending_secrets"], 0)
        self.assertEqual(
            set(r2["patterns"]),
            {
                "aws_access_key",
                "github_pat",
                "openai_api_key",
                "anthropic_api_key",
                "stripe_key",
                "jwt",
                "pem_private_key",
                "bearer_token",
            },
        )
        remaining = self.read_history()
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["content"], "regular harmless note")

    def test_scrub_immediate_and_zero_ttl(self) -> None:
        fake_ghp = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"
        self.write_history([fake_ghp, "hello world"])

        r = json.loads(self.run_cli("scrub", "--immediate", "--json", now=2000).stdout)
        self.assertEqual(r["scrubbed"], 1)
        self.assertEqual(self.read_history(), ["hello world"])
        self.assertTrue(r["clipboard_cleared"])
        self.assertIn("--clear", self.wl_log.read_text(encoding="utf-8"))

    def test_purge_and_image_cleanup_and_path_traversal_safety(self) -> None:
        img_dir = self.omarchy_state / "clipboard-images"
        img_dir.mkdir()
        img1 = img_dir / "clip1.png"
        img2 = img_dir / "orphan.png"
        img1.write_bytes(b"png1")
        img2.write_bytes(b"png2")

        outside = self.home / "important.png"
        outside.write_bytes(b"keep-me")

        # Wrapped JSON object schema should be preserved
        self.write_history(
            {
                "version": 1,
                "entries": [
                    {"type": "image", "imagePath": str(img1)},
                    {"type": "image", "imagePath": str(outside)},
                    {"type": "text", "text": "hello"},
                ],
            }
        )

        res = json.loads(self.run_cli("purge", "--json", now=3000).stdout)
        self.assertEqual(res["removed_entries"], 3)
        self.assertEqual(res["removed_images"], 2)
        self.assertFalse(img1.exists())
        self.assertFalse(img2.exists())
        # Outside file must NEVER be deleted
        self.assertTrue(outside.exists())

        after = self.read_history()
        self.assertEqual(after, {"version": 1, "entries": []})

    def test_purge_last_and_purge_matching(self) -> None:
        self.write_history(
            [
                {"content": "newest secret", "timestamp": 1003},
                {"content": "middle note", "timestamp": 1002},
                {"content": "oldest token=abc123", "timestamp": 1001},
            ]
        )

        r1 = json.loads(self.run_cli("purge-last", "1", "--json", now=4000).stdout)
        self.assertEqual(r1["removed_entries"], 1)
        self.assertEqual([e["content"] for e in self.read_history()], ["middle note", "oldest token=abc123"])

        r2 = json.loads(self.run_cli("purge-matching", r"token=[a-z0-9]+", "--json", now=4001).stdout)
        self.assertEqual(r2["removed_entries"], 1)
        self.assertEqual([e["content"] for e in self.read_history()], ["middle note"])

        # Invalid regex returns exit code 2
        self.run_cli("purge-matching", "[unclosed", expect_rc=2)

    def test_session_hook_respects_ephemeral_mode(self) -> None:
        self.write_history(["entry-1", "entry-2"])

        # Off by default -> skipped
        r1 = json.loads(self.run_cli("session-hook", "lock", "--json", now=5000).stdout)
        self.assertTrue(r1["skipped"])
        self.assertEqual(len(self.read_history()), 2)

        # Turn ephemeral on -> wipes on lock
        self.run_cli("ephemeral", "on")
        r2 = json.loads(self.run_cli("session-hook", "lock", "--json", now=5001).stdout)
        self.assertEqual(r2["removed_entries"], 2)
        self.assertEqual(self.read_history(), [])

    def test_watch_once_runs_scrub(self) -> None:
        self.run_cli("set-ttl", "0")
        fake_aws = "AKIA" + "IOSFODNN7EXAMPLE"
        self.write_history([fake_aws, "safe"])
        self.run_cli("watch", "--once", now=6000)
        self.assertEqual(self.read_history(), ["safe"])

    def test_corrupt_history_recovers_cleanly(self) -> None:
        self.history_file.write_text("{corrupt json", encoding="utf-8")
        res = json.loads(self.run_cli("status", "--json", now=7000).stdout)
        self.assertEqual(res["history_count"], 0)
        self.run_cli("purge", "--json", now=7001)
        self.assertEqual(self.read_history(), [])

    def test_failed_active_clipboard_clear_returns_nonzero_and_distinguishes_skip(self) -> None:
        # Intentional skip via --no-clipboard succeeds cleanly
        self.write_history(["item-1"])
        skipped = json.loads(self.run_cli("purge", "--no-clipboard", "--json", now=8000).stdout)
        self.assertEqual(skipped["clipboard_clear_status"], "skipped")
        self.assertFalse(skipped["clipboard_cleared"])
        self.assertFalse(skipped["partial_wipe"])

        # Replace wl-copy with a failing stub
        wl_copy = self.bin_dir / "wl-copy"
        wl_copy.write_text(
            "#!/bin/sh\necho 'wayland display unavailable' >&2\nexit 1\n",
            encoding="utf-8",
        )
        wl_copy.chmod(0o755)

        self.write_history(["secret-entry"])
        failed_purge = json.loads(
            self.run_cli("purge", "--json", now=8001, expect_rc=1).stdout
        )
        self.assertEqual(failed_purge["clipboard_clear_status"], "failed")
        self.assertFalse(failed_purge["clipboard_cleared"])
        self.assertTrue(failed_purge["partial_wipe"])
        self.assertIn("wayland display unavailable", failed_purge["clipboard_clear_error"])

        # Status surfaces partial wipe warning for the widget
        status = json.loads(self.run_cli("status", "--json", now=8002).stdout)
        self.assertTrue(status["last_partial_wipe"])
        self.assertIn("warning", status["class"])
        self.assertIn("wayland display unavailable", status["last_error"])

        # session-hook also exits non-zero on failed active-clipboard clear
        self.run_cli("ephemeral", "on")
        self.write_history(["lock-secret"])
        failed_hook = json.loads(
            self.run_cli("session-hook", "lock", "--json", now=8003, expect_rc=1).stdout
        )
        self.assertTrue(failed_hook["partial_wipe"])
        self.assertEqual(failed_hook["clipboard_clear_status"], "failed")

        # scrub --immediate removing top secret entry also exits non-zero when clear fails
        fake_ghp = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"
        self.write_history([fake_ghp, "safe"])
        failed_scrub = json.loads(
            self.run_cli("scrub", "--immediate", "--json", now=8004, expect_rc=1).stdout
        )
        self.assertTrue(failed_scrub["partial_wipe"])
        self.assertEqual(failed_scrub["clipboard_clear_status"], "failed")

        # Subsequent clean purge clears last_partial_wipe
        wl_copy.write_text(f'#!/bin/sh\necho "$*" >> "{self.wl_log}"\n', encoding="utf-8")
        wl_copy.chmod(0o755)
        ok_purge = json.loads(self.run_cli("purge", "--json", now=8005, expect_rc=0).stdout)
        self.assertFalse(ok_purge["partial_wipe"])
        self.assertEqual(ok_purge["clipboard_clear_status"], "cleared")
        status_after = json.loads(self.run_cli("status", "--json", now=8006).stdout)
        self.assertFalse(status_after["last_partial_wipe"])
        self.assertEqual(status_after["last_error"], "")

    def test_stock_clipboard_plugin_reload_synchronizes_in_memory_history(self) -> None:
        # Stock Omarchy 4.6.0 always stores clipboard-history.json under $HOME/.local/state/omarchy.
        stock_history = self.home / ".local" / "state" / "omarchy" / "clipboard-history.json"
        stock_history.parent.mkdir(parents=True, exist_ok=True)

        event_log = self.base / "sync-events.log"
        wl_copy = self.bin_dir / "wl-copy"
        wl_copy.write_text(
            f'#!/bin/sh\necho "wl-copy $*" >> "{event_log}"\n',
            encoding="utf-8",
        )
        wl_copy.chmod(0o755)

        omarchy_shell = self.bin_dir / "omarchy-shell"
        omarchy_shell.write_text(
            f"""#!/bin/sh
echo "omarchy-shell $*" >> "{event_log}"
if [ "$1" = "shell" ] && [ "$2" = "listPlugins" ]; then
  if [ "${{MOCK_SHELL_OFFLINE:-0}}" = "1" ]; then
    echo "omarchy-shell is not running" >&2
    exit 1
  fi
  if [ "${{MOCK_CLIPBOARD_ENABLED:-1}}" = "1" ]; then
    echo '[{{"id":"omarchy.clipboard","enabled":true}}]'
  else
    echo '[{{"id":"omarchy.clipboard","enabled":false}}]'
  fi
  exit 0
fi
if [ "$1" = "shell" ] && [ "$2" = "setPluginEnabled" ] && [ "$3" = "omarchy.clipboard" ]; then
  if [ "${{MOCK_SYNC_FAIL:-}}" = "$4" ]; then
    echo "ipc failed on $4" >&2
    exit 1
  fi
  echo "ok"
  exit 0
fi
exit 1
""",
            encoding="utf-8",
        )
        omarchy_shell.chmod(0o755)

        stock_history.write_text(json.dumps([{"type": "text", "text": "cached-secret"}]), encoding="utf-8")
        res = json.loads(self.run_cli("purge", "--json", now=9000, expect_rc=0).stdout)
        self.assertEqual(res["history_sync_status"], "reloaded")
        self.assertFalse(res["partial_wipe"])
        self.assertEqual(json.loads(stock_history.read_text(encoding="utf-8")), [])

        events = event_log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            events,
            [
                "omarchy-shell shell listPlugins",
                "omarchy-shell shell setPluginEnabled omarchy.clipboard false",
                "wl-copy --clear",
                "omarchy-shell shell setPluginEnabled omarchy.clipboard true",
            ],
        )

        # --no-clipboard with stock omarchy.clipboard enabled reports partial wipe
        # because startup capture would re-add the preserved active clipboard item.
        stock_history.write_text(json.dumps([{"type": "text", "text": "active-secret"}]), encoding="utf-8")
        res_noclip = json.loads(
            self.run_cli("purge", "--no-clipboard", "--json", now=9000, expect_rc=1).stdout
        )
        self.assertEqual(res_noclip["history_sync_status"], "failed")
        self.assertTrue(res_noclip["partial_wipe"])

        # If re-enable fails, pending_stock_clipboard_restore is reconciled on next call.
        stock_history.write_text(json.dumps([{"type": "text", "text": "still-in-ram"}]), encoding="utf-8")
        res_fail = json.loads(
            self.run_cli(
                "purge",
                "--json",
                now=9001,
                expect_rc=1,
                env_overrides={"MOCK_SYNC_FAIL": "true"},
            ).stdout
        )
        self.assertEqual(res_fail["history_sync_status"], "failed")
        self.assertTrue(res_fail["partial_wipe"])
        event_log.write_text("", encoding="utf-8")
        self.run_cli("status", "--json", now=9001, expect_rc=0)
        reconcile_events = event_log.read_text(encoding="utf-8").splitlines()
        self.assertIn("omarchy-shell shell setPluginEnabled omarchy.clipboard true", reconcile_events)

        # Offline shell or disabled stock plugin succeeds without partial wipe
        stock_history.write_text(json.dumps(["offline-item"]), encoding="utf-8")
        res_off = json.loads(
            self.run_cli(
                "purge",
                "--json",
                now=9002,
                expect_rc=0,
                env_overrides={"MOCK_SHELL_OFFLINE": "1"},
            ).stdout
        )
        self.assertEqual(res_off["history_sync_status"], "shell_offline")
        self.assertFalse(res_off["partial_wipe"])

        stock_history.write_text(json.dumps(["disabled-item"]), encoding="utf-8")
        res_dis = json.loads(
            self.run_cli(
                "purge",
                "--json",
                now=9003,
                expect_rc=0,
                env_overrides={"MOCK_CLIPBOARD_ENABLED": "0"},
            ).stdout
        )
        self.assertEqual(res_dis["history_sync_status"], "plugin_disabled")
        self.assertFalse(res_dis["partial_wipe"])


if __name__ == "__main__":
    unittest.main()
