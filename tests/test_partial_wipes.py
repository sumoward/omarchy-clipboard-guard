#!/usr/bin/env python3
"""Active-clipboard clear status, partial-wipe exit codes and live Omarchy clipboard sync."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "omarchy-clipboard-guard"
EXIT_PARTIAL = 3

# Stand-in for Omarchy 4.6's omarchy-shell IPC. It keeps the stock clipboard's
# in-memory history in a JSON file and, like the real plugin, only reads
# clipboard-history.json when the plugin is (re)loaded.
FAKE_OMARCHY_SHELL = r'''#!{python}
import json, sys
from pathlib import Path

sim_path = Path({sim!r})
history_path = Path({history!r})
sim = json.loads(sim_path.read_text())
args = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(" ".join(args) + "\n")

def save():
    sim_path.write_text(json.dumps(sim))

def reply(text, rc=0):
    save()
    (sys.stdout if rc == 0 else sys.stderr).write(text + "\n")
    sys.exit(rc)

if not sim["running"]:
    reply("omarchy-shell is not running", 1)
if args == ["shell", "ping"]:
    reply("ok")
if args[:2] == ["shell", "setPluginEnabled"] and args[2] == "omarchy.clipboard":
    if args[3] == "false":
        if sim.get("fail_unload"):
            if sim.get("delayed_disable"):
                sim["stored_enabled"] = False
            reply("unknown")
        sim["stored_enabled"] = False
        sim["loaded"] = False
        sim["unloads"] = sim.get("unloads", 0) + 1
        reply("ok")
    if sim.get("fail_reload"):
        reply("unknown")
    sim["stored_enabled"] = True
    sim["loaded"] = True
    sim["memory"] = json.loads(history_path.read_text()) if history_path.exists() else []
    reply("ok")
if args[:3] == ["shell", "call", "omarchy.clipboard"]:
    if not sim["loaded"]:
        reply("unknown")
    method = args[3]
    if method == "inHistory":
        reply("false")
    if method == "confirmClearHistory":
        if sim.get("fail_clear"):
            reply("error")
        sim["memory"] = []
        history_path.write_text("[]\n")
        reply("ok")
    if method == "copy":
        # A new copy persists the whole in-memory list, as Clipboard.qml saveHistory() does.
        sim["memory"].insert(0, args[4])
        history_path.write_text(json.dumps(sim["memory"]))
        reply("ok")
reply("unknown")
'''


class PartialWipeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.xdg_config = self.base / "config"
        # Stock Omarchy always keeps history under ~/.local/state.
        self.xdg_state = self.home / ".local" / "state"
        self.omarchy_state = self.xdg_state / "omarchy"
        self.history_file = self.omarchy_state / "clipboard-history.json"
        self.omarchy_state.mkdir(parents=True)

        self.bin_dir = self.base / "bin"
        self.bin_dir.mkdir()
        self.wl_log = self.base / "wl-copy.log"
        self.shell_log = self.base / "omarchy-shell.log"
        self.sim_file = self.base / "shell-sim.json"
        self.install_wl_copy(rc=0)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def install_wl_copy(self, rc: int, stderr: str = "") -> None:
        wl_copy = self.bin_dir / "wl-copy"
        wl_copy.write_text(
            f'#!/bin/sh\necho "$*" >> "{self.wl_log}"\n'
            + (f'echo "{stderr}" >&2\n' if stderr else "")
            + f"exit {rc}\n",
            encoding="utf-8",
        )
        wl_copy.chmod(0o755)

    def install_shell(self, *, running: bool = True, loaded: bool = True, memory: list | None = None, **flags: bool) -> None:
        sim = {"running": running, "loaded": loaded, "memory": memory or [], **flags}
        self.sim_file.write_text(json.dumps(sim), encoding="utf-8")
        script = self.bin_dir / "omarchy-shell"
        script.write_text(
            FAKE_OMARCHY_SHELL.format(
                python=sys.executable,
                sim=str(self.sim_file),
                history=str(self.history_file),
                log=str(self.shell_log),
            ),
            encoding="utf-8",
        )
        script.chmod(0o755)

    def sim(self) -> dict:
        return json.loads(self.sim_file.read_text(encoding="utf-8"))

    def shell_calls(self) -> list[str]:
        if not self.shell_log.exists():
            return []
        return self.shell_log.read_text(encoding="utf-8").splitlines()

    def run_cli(self, *args: str, expect_rc: int = 0, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env.pop("XDG_STATE_HOME", None)
        env.pop("OMARCHY_CLIPBOARD_HISTORY", None)
        env.pop("OMARCHY_CLIPBOARD_GUARD_NO_CLIPBOARD", None)
        env["HOME"] = str(self.home)
        env["XDG_CONFIG_HOME"] = str(self.xdg_config)
        env["XDG_STATE_HOME"] = str(self.xdg_state)
        # Only the fakes: no host wl-copy/xclip/xsel/omarchy-shell leaks into the tests.
        env["PATH"] = str(self.bin_dir)
        env["OMARCHY_CLIPBOARD_GUARD_NO_NOTIFY"] = "1"
        env["OMARCHY_CLIPBOARD_GUARD_SYNC_TIMEOUT"] = "0.3"
        env.update(env_extra or {})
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

    def run_json(self, *args: str, expect_rc: int = 0, env_extra: dict[str, str] | None = None) -> dict:
        return json.loads(self.run_cli(*args, "--json", expect_rc=expect_rc, env_extra=env_extra).stdout)

    def write_history(self, payload: object) -> None:
        self.history_file.write_text(json.dumps(payload), encoding="utf-8")

    def read_history(self) -> object:
        return json.loads(self.history_file.read_text(encoding="utf-8"))

    def write_config(self, **values: object) -> None:
        cfg_dir = self.xdg_config / "omarchy" / "clipboard-guard"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "config.json").write_text(json.dumps(values), encoding="utf-8")

    def status(self) -> dict:
        return self.run_json("status")

    # --- Finding 1: active clipboard clear status -----------------------------

    def test_purge_reports_cleared_when_wl_copy_succeeds(self) -> None:
        self.write_history(["one", "two"])
        res = self.run_json("purge")
        self.assertEqual(res["active_clipboard_status"], "cleared")
        self.assertTrue(res["clipboard_cleared"])
        self.assertTrue(res["ok"])
        self.assertFalse(res["partial"])
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["live_sync_status"], "shell_not_running")
        self.assertIn("--clear", self.wl_log.read_text(encoding="utf-8"))

    def test_no_clipboard_flag_is_an_intentional_skip(self) -> None:
        self.write_history(["one"])
        res = self.run_json("purge", "--no-clipboard")
        self.assertEqual(res["active_clipboard_status"], "skipped")
        self.assertIn("--no-clipboard", res["active_clipboard_reason"])
        self.assertTrue(res["ok"])
        self.assertFalse(res["partial"])
        self.assertFalse(self.wl_log.exists())

    def test_config_disabled_clear_is_an_intentional_skip(self) -> None:
        self.write_config(clear_active_clipboard=False)
        self.write_history(["one"])
        res = self.run_json("purge")
        self.assertEqual(res["active_clipboard_status"], "skipped")
        self.assertIn("clear_active_clipboard", res["active_clipboard_reason"])
        self.assertTrue(res["ok"])

    def test_env_disabled_clear_is_an_intentional_skip(self) -> None:
        self.write_history(["one"])
        res = self.run_json("purge", env_extra={"OMARCHY_CLIPBOARD_GUARD_NO_CLIPBOARD": "1"})
        self.assertEqual(res["active_clipboard_status"], "skipped")
        self.assertTrue(res["ok"])

    def test_failing_wl_copy_is_a_partial_wipe_with_nonzero_exit(self) -> None:
        self.install_wl_copy(rc=1, stderr="Failed to connect to a Wayland server")
        self.write_history(["one", "two"])
        proc = self.run_cli("purge", "--json", expect_rc=EXIT_PARTIAL)
        res = json.loads(proc.stdout)
        self.assertEqual(res["active_clipboard_status"], "failed")
        self.assertIn("Wayland", res["active_clipboard_error"])
        self.assertFalse(res["clipboard_cleared"])
        self.assertTrue(res["partial"])
        self.assertFalse(res["ok"])
        self.assertTrue(any("active clipboard not cleared" in e for e in res["errors"]))
        self.assertIn("partial wipe", proc.stderr)
        # History is still wiped even though the selection was not.
        self.assertEqual(self.read_history(), [])

        status = self.status()
        self.assertTrue(status["last_partial_wipe"])
        self.assertIn("active clipboard not cleared", status["last_error"])
        self.assertIn("partial", status["class"])
        self.assertIn("WARNING", status["tooltip"])

    def test_missing_clipboard_tool_is_a_failure_not_a_skip(self) -> None:
        (self.bin_dir / "wl-copy").unlink()
        self.write_history(["one"])
        res = self.run_json("purge", expect_rc=EXIT_PARTIAL)
        self.assertEqual(res["active_clipboard_status"], "failed")
        self.assertIn("no clipboard clearing tool", res["active_clipboard_error"])
        self.assertTrue(res["partial"])

    def test_successful_wipe_clears_previous_partial_warning(self) -> None:
        self.install_wl_copy(rc=1)
        self.write_history(["one"])
        self.run_cli("purge", expect_rc=EXIT_PARTIAL)
        self.assertTrue(self.status()["last_partial_wipe"])
        self.install_wl_copy(rc=0)
        self.write_history(["two"])
        self.run_cli("purge")
        status = self.status()
        self.assertFalse(status["last_partial_wipe"])
        self.assertNotIn("partial", status["class"])

    def test_session_hook_exits_nonzero_on_partial_wipe(self) -> None:
        self.install_wl_copy(rc=1)
        self.write_history(["one"])
        self.run_cli("ephemeral", "on")
        for event in ("lock", "logout", "boot"):
            res = self.run_json("session-hook", event, expect_rc=EXIT_PARTIAL)
            self.assertEqual(res["action"], f"session-{event}")
            self.assertTrue(res["partial"])
        # Intentional skips (ephemeral off) still succeed.
        self.run_cli("ephemeral", "off")
        self.assertTrue(self.run_json("session-hook", "lock")["skipped"])

    def test_session_hook_no_clipboard_succeeds(self) -> None:
        self.install_wl_copy(rc=1)
        self.write_history(["one"])
        res = self.run_json("session-hook", "logout", "--force", "--no-clipboard")
        self.assertEqual(res["active_clipboard_status"], "skipped")
        self.assertTrue(res["ok"])

    def test_scrub_and_selective_purges_exit_nonzero_on_failed_clear(self) -> None:
        self.install_wl_copy(rc=1)
        secret = "ghp_" + "a" * 36
        self.write_history([secret, "safe"])
        res = self.run_json("scrub", "--immediate", expect_rc=EXIT_PARTIAL)
        self.assertEqual(res["scrubbed"], 1)
        self.assertEqual(res["active_clipboard_status"], "failed")

        self.write_history(["newest", "older"])
        res = self.run_json("purge-last", "1", expect_rc=EXIT_PARTIAL)
        self.assertEqual(res["active_clipboard_status"], "failed")

        self.write_history(["token=abc", "keep"])
        res = self.run_json("purge-matching", "token=", expect_rc=EXIT_PARTIAL)
        self.assertEqual(res["active_clipboard_status"], "failed")

    def test_removal_not_in_active_slot_skips_clear(self) -> None:
        self.install_wl_copy(rc=1)
        self.write_history(["keep", "token=abc"])
        res = self.run_json("purge-matching", "token=")
        self.assertEqual(res["active_clipboard_status"], "skipped")
        self.assertTrue(res["ok"])

    def test_noop_scrub_is_not_partial(self) -> None:
        self.install_wl_copy(rc=1)
        self.write_history(["nothing secret"])
        res = self.run_json("scrub", "--immediate")
        self.assertEqual(res["scrubbed"], 0)
        self.assertEqual(res["active_clipboard_status"], "skipped")
        self.assertEqual(res["live_sync_status"], "not_needed")
        self.assertTrue(res["ok"])

    def test_watch_once_exits_nonzero_on_partial_scrub(self) -> None:
        self.install_wl_copy(rc=1)
        self.run_cli("set-ttl", "0")
        self.write_history(["ghp_" + "b" * 36])
        self.run_cli("watch", "--once", expect_rc=EXIT_PARTIAL)

    # --- Finding 2: live Omarchy clipboard sync -------------------------------

    def test_shell_not_running_is_valid_offline_wipe(self) -> None:
        self.install_shell(running=False)
        self.write_history(["one"])
        res = self.run_json("purge")
        self.assertEqual(res["live_sync_status"], "shell_not_running")
        self.assertTrue(res["ok"])

    def test_purge_clears_running_stock_clipboard_memory(self) -> None:
        self.write_history(["one", "two"])
        self.install_shell(memory=["one", "two"])
        res = self.run_json("purge")
        self.assertEqual(res["live_sync_status"], "synced")
        self.assertTrue(res["ok"])
        self.assertEqual(self.sim()["memory"], [])
        self.assertIn("shell call omarchy.clipboard confirmClearHistory ", self.shell_calls())
        # A later copy must not resurrect purged entries.
        subprocess.run([str(self.bin_dir / "omarchy-shell"), "shell", "call", "omarchy.clipboard", "copy", "new"], check=True, capture_output=True)
        self.assertEqual(self.read_history(), ["new"])

    def test_selective_purge_reloads_stock_clipboard_from_disk(self) -> None:
        history = ["token=abc", "keep-1", "token=def", "keep-2"]
        self.write_history(history)
        self.install_shell(memory=list(history))
        res = self.run_json("purge-matching", "token=")
        self.assertEqual(res["live_sync_status"], "synced")
        self.assertEqual(res["removed_entries"], 2)
        self.assertTrue(res["ok"])
        self.assertEqual(self.sim()["memory"], ["keep-1", "keep-2"])
        calls = self.shell_calls()
        self.assertLess(
            calls.index("shell setPluginEnabled omarchy.clipboard false"),
            calls.index("shell setPluginEnabled omarchy.clipboard true"),
        )
        subprocess.run([str(self.bin_dir / "omarchy-shell"), "shell", "call", "omarchy.clipboard", "copy", "new"], check=True, capture_output=True)
        self.assertEqual(self.read_history(), ["new", "keep-1", "keep-2"])

    def test_scrub_reloads_stock_clipboard(self) -> None:
        secret = "ghp_" + "c" * 36
        self.write_history(["safe", secret])
        self.install_shell(memory=["safe", secret])
        res = self.run_json("scrub", "--immediate")
        self.assertEqual(res["live_sync_status"], "synced")
        self.assertEqual(self.sim()["memory"], ["safe"])

    def test_live_sync_unload_failure_is_partial(self) -> None:
        self.write_history(["token=abc", "keep"])
        self.install_shell(memory=["token=abc", "keep"], fail_unload=True)
        proc = self.run_cli("purge-matching", "token=", "--json", expect_rc=EXIT_PARTIAL)
        res = json.loads(proc.stdout)
        self.assertEqual(res["live_sync_status"], "failed")
        self.assertIn("could not unload", res["live_sync_error"])
        self.assertTrue(res["partial"])
        self.assertFalse(res["ok"])
        self.assertTrue(any("running Omarchy clipboard not synced" in e for e in res["errors"]))
        self.assertTrue(self.status()["last_partial_wipe"])

    def test_live_sync_reload_failure_is_partial(self) -> None:
        self.write_history(["token=abc", "keep"])
        self.install_shell(memory=["token=abc", "keep"], fail_reload=True)
        res = self.run_json("purge-matching", "token=", expect_rc=EXIT_PARTIAL)
        self.assertEqual(res["live_sync_status"], "failed")
        self.assertIn("could not reload", res["live_sync_error"])
        self.assertEqual(self.read_history(), ["keep"])

    def test_purge_live_clear_failure_is_partial(self) -> None:
        self.write_history(["one"])
        self.install_shell(memory=["one"], fail_clear=True)
        res = self.run_json("purge", expect_rc=EXIT_PARTIAL)
        self.assertEqual(res["live_sync_status"], "failed")
        self.assertIn("confirmClearHistory", res["live_sync_error"])
        self.assertEqual(self.sim()["memory"], ["one"])

    def test_session_hook_live_sync_failure_exits_nonzero(self) -> None:
        self.write_history(["one"])
        self.install_shell(memory=["one"], fail_clear=True)
        res = self.run_json("session-hook", "lock", "--force", expect_rc=EXIT_PARTIAL)
        self.assertEqual(res["live_sync_status"], "failed")

    def test_stock_plugin_not_loaded_is_not_partial(self) -> None:
        self.write_history(["one"])
        self.install_shell(loaded=False)
        res = self.run_json("purge")
        self.assertEqual(res["live_sync_status"], "plugin_not_loaded")
        self.assertTrue(res["ok"])
        self.assertNotIn("shell call omarchy.clipboard confirmClearHistory ", self.shell_calls())

    def test_custom_history_file_does_not_touch_stock_clipboard(self) -> None:
        custom = self.base / "custom-history.json"
        custom.write_text(json.dumps(["one"]), encoding="utf-8")
        self.install_shell(memory=["stock"])
        res = self.run_json("purge", env_extra={"OMARCHY_CLIPBOARD_HISTORY": str(custom)})
        self.assertEqual(res["live_sync_status"], "not_applicable")
        self.assertEqual(self.sim()["memory"], ["stock"])
        self.assertEqual(self.shell_calls(), [])

    # --- Finding 3: recoverable stock Clipboard plugin enable state -----------

    def recovery_file(self) -> Path:
        return self.omarchy_state / "clipboard-guard" / "clipboard-restore.json"

    def test_successful_selective_purge_clears_recovery_record(self) -> None:
        self.write_history(["token=abc", "keep"])
        self.install_shell(memory=["token=abc", "keep"])
        res = self.run_json("purge-matching", "token=")
        self.assertEqual(res["live_sync_status"], "synced")
        self.assertFalse(self.recovery_file().exists())
        self.assertFalse(self.status()["clipboard_restore_pending"])

    def test_failed_reload_preserves_recovery_record_and_restores_on_next_run(self) -> None:
        self.write_history(["token=abc", "keep"])
        self.install_shell(memory=["token=abc", "keep"], fail_reload=True)
        res = self.run_json("purge-matching", "token=", expect_rc=EXIT_PARTIAL)
        self.assertEqual(res["live_sync_status"], "failed")
        self.assertFalse(self.sim()["loaded"])
        self.assertTrue(self.recovery_file().is_file())
        rec = json.loads(self.recovery_file().read_text(encoding="utf-8"))
        self.assertEqual(rec["plugin_id"], "omarchy.clipboard")
        self.assertTrue(rec["prior_enabled"])

        # While omarchy-shell is down, recovery stays pending and does not drop the record.
        sim = self.sim()
        sim["running"] = False
        sim["fail_reload"] = False
        self.sim_file.write_text(json.dumps(sim), encoding="utf-8")
        st = self.status()
        self.assertTrue(st["clipboard_restore_pending"])
        self.assertTrue(self.recovery_file().is_file())

        # Once omarchy-shell comes back, a later run restores omarchy.clipboard and clears the record.
        sim["running"] = True
        self.sim_file.write_text(json.dumps(sim), encoding="utf-8")
        st = self.status()
        self.assertFalse(st["clipboard_restore_pending"])
        self.assertFalse(self.recovery_file().exists())
        self.assertTrue(self.sim()["loaded"])
        self.assertEqual(self.sim()["memory"], ["keep"])

    def test_watch_once_recovers_after_abrupt_exit_even_when_auto_scrub_off(self) -> None:
        self.write_config(auto_scrub=False)
        self.write_history(["keep"])
        self.install_shell(loaded=False, memory=["stale"])
        self.recovery_file().parent.mkdir(parents=True, exist_ok=True)
        self.recovery_file().write_text(
            json.dumps({"plugin_id": "omarchy.clipboard", "prior_enabled": True, "disabled_at": 1}),
            encoding="utf-8",
        )
        self.run_cli("watch", "--once")
        self.assertTrue(self.sim()["loaded"])
        self.assertEqual(self.sim()["memory"], ["keep"])
        self.assertFalse(self.recovery_file().exists())

    def test_ambiguous_unload_failure_retains_recovery_journal_for_delayed_disable(self) -> None:
        self.write_history(["token=abc", "keep"])
        self.install_shell(memory=["token=abc", "keep"], fail_unload=True)
        sim = self.sim()
        sim["stored_enabled"] = True
        sim["delayed_disable"] = True
        self.sim_file.write_text(json.dumps(sim), encoding="utf-8")

        # Disable IPC fails/times out after persisting stored_enabled=False,
        # while the live plugin still answers probes for the moment.
        res = self.run_json("purge-matching", "token=", expect_rc=EXIT_PARTIAL)
        self.assertEqual(res["live_sync_status"], "failed")
        self.assertTrue(self.sim()["loaded"])
        self.assertFalse(self.sim()["stored_enabled"])
        self.assertTrue(
            self.recovery_file().is_file(),
            "recovery journal must be retained after ambiguous disable failure even if live probe responds",
        )

        # Even if the plugin unloads asynchronously afterward, the next run
        # restores stored_enabled=True and reloads the plugin before clearing the journal.
        sim = self.sim()
        sim["loaded"] = False
        sim["fail_unload"] = False
        self.sim_file.write_text(json.dumps(sim), encoding="utf-8")

        st = self.status()
        self.assertFalse(st["clipboard_restore_pending"])
        self.assertFalse(self.recovery_file().exists())
        self.assertTrue(self.sim()["stored_enabled"])
        self.assertTrue(self.sim()["loaded"])
        self.assertEqual(self.sim()["memory"], ["keep"])

    def test_recovery_confirms_stored_enable_even_while_live_probe_still_responds(self) -> None:
        self.write_history(["keep"])
        self.install_shell(loaded=True, memory=["keep"])
        sim = self.sim()
        sim["stored_enabled"] = False
        self.sim_file.write_text(json.dumps(sim), encoding="utf-8")
        self.recovery_file().parent.mkdir(parents=True, exist_ok=True)
        self.recovery_file().write_text(
            json.dumps({"plugin_id": "omarchy.clipboard", "prior_enabled": True, "disabled_at": 1}),
            encoding="utf-8",
        )

        st = self.status()
        self.assertFalse(st["clipboard_restore_pending"])
        self.assertFalse(self.recovery_file().exists())
        self.assertTrue(self.sim()["stored_enabled"])
        self.assertIn("shell setPluginEnabled omarchy.clipboard true", self.shell_calls())

    def test_already_disabled_stock_plugin_is_not_re_enabled(self) -> None:
        self.write_history(["token=abc", "keep"])
        self.install_shell(loaded=False, memory=[])
        res = self.run_json("purge-matching", "token=")
        self.assertEqual(res["live_sync_status"], "plugin_not_loaded")
        self.assertFalse(self.sim()["loaded"])
        self.assertFalse(self.recovery_file().exists())
        self.assertNotIn("shell setPluginEnabled omarchy.clipboard true", self.shell_calls())


if __name__ == "__main__":
    unittest.main()
