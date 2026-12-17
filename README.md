# Clipboard Guard for Omarchy

[![CI](https://github.com/sumoward/omarchy-clipboard-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/sumoward/omarchy-clipboard-guard/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-1f7a4c.svg)](LICENSE)
[![Omarchy](https://img.shields.io/badge/Omarchy-Quattro%204.5%2B-7aa2f7.svg)](https://omarchy.org)

Ephemeral, session-only clipboard privacy guard for Omarchy. Protects `~/.local/state/omarchy/clipboard-history.json` and associated clipboard image files without replacing Omarchy's stock clipboard UI.

![Preview](preview.png)

## Why Clipboard Guard?

Omarchy persists clipboard history across locks, reboots, and password-manager copies. Clipboard Guard adds defense-in-depth directly alongside the stock clipboard UI:

- **Ephemeral / Session-Only Mode:** Automatically wipes clipboard history, saved clipboard images, and the active Wayland clipboard on session lock, logout, and boot.
- **Secret-Pattern Auto-Scrubber:** Detects high-confidence secrets (AWS keys, GitHub PATs, OpenAI/Anthropic/Stripe keys, JWTs, PEM private keys, and `Bearer` tokens) and expires them after a configurable TTL (default `30s`) or immediately (`0s`).
- **Programmatic Purge CLI:** Clean `omarchy-clipboard-guard` commands (`purge`, `purge-last`, `purge-matching`, `scrub`, `status`, `ephemeral`) for password managers, scripts, and keybindings.
- **Native Quattro Bar Widget + Popup Panel:** Shows protection state, scrubbed/purged counts, Ephemeral Mode & Auto-Scrub switches, TTL selector, and one-click **Wipe Now**.

## Installation

### Quattro Marketplace / Native Plugin (recommended)

```sh
omarchy plugin add https://github.com/sumoward/omarchy-clipboard-guard
```

To also install the `omarchy-clipboard-guard` CLI symlink into `~/.local/bin`:

```sh
git clone https://github.com/sumoward/omarchy-clipboard-guard.git
cd omarchy-clipboard-guard
./install.sh
```

No `sudo` is required. `./install.sh` never edits your `~/.config/hypr` or `~/.config/waybar` files.

### Removal

Remove the Quattro plugin:

```sh
omarchy plugin remove sumoward.clipboard-guard
```

Or run `./uninstall.sh` from a local checkout to remove both the plugin and the `~/.local/bin/omarchy-clipboard-guard` symlink.

## CLI Reference

| Command | Description |
| --- | --- |
| `omarchy-clipboard-guard status [--json]` | Show protection status, TTL, history count, and scrub/purge totals |
| `omarchy-clipboard-guard purge [--no-clipboard]` | Wipe all clipboard history entries, associated images, and active clipboard |
| `omarchy-clipboard-guard purge-last [N]` | Remove the most recent `N` clipboard entries (default `1`) |
| `omarchy-clipboard-guard purge-matching <regex> [-i]` | Remove entries matching a regular expression |
| `omarchy-clipboard-guard scrub [--immediate]` | Scan history and remove secrets past TTL (or immediately with `--immediate`) |
| `omarchy-clipboard-guard ephemeral <on\|off\|toggle>` | Enable, disable, or toggle Ephemeral / Session-Only Mode |
| `omarchy-clipboard-guard auto-scrub <on\|off\|toggle>` | Enable, disable, or toggle secret-pattern auto-scrubbing |
| `omarchy-clipboard-guard set-ttl <seconds>` | Set secret expiration TTL (`0` for immediate, up to `86400`) |
| `omarchy-clipboard-guard session-hook <lock\|logout\|boot>` | Wipe clipboard if Ephemeral Mode is enabled (use `--force` to always wipe) |
| `omarchy-clipboard-guard watch [--interval N]` | Run the background auto-scrub guard loop |

Wipe commands (`purge`, `purge-last`, `purge-matching`, `scrub`, `session-hook`, `watch --once`) report `active_clipboard_status` (`cleared`, `skipped` for `--no-clipboard` / `clear_active_clipboard: false` / nothing to clear, or `failed` with `active_clipboard_error`) and `live_sync_status` for Omarchy's running clipboard (`synced`, `shell_not_running`, `plugin_not_loaded`, `not_needed`, `not_applicable` for a custom history file, or `failed` with `live_sync_error`). A failed clear or sync makes the result `partial: true` / `ok: false`, exits with status `3`, and shows a partial-wipe warning in the bar widget.

Omarchy's stock clipboard keeps its history in memory and rewrites `clipboard-history.json` on every copy, so editing the file alone is not enough while `omarchy-shell` runs. A full wipe calls `omarchy-shell shell call omarchy.clipboard confirmClearHistory`; selective removals unload `omarchy.clipboard` with `omarchy-shell shell setPluginEnabled`, rewrite the file, then load it again and verify it came back.

### Password Manager Integration Example

```sh
# Copy a secret, paste it, then cleanly purge the last entry from history:
omarchy-clipboard-guard purge-last

# Or purge any entry matching a custom token prefix:
omarchy-clipboard-guard purge-matching 'ghp_[A-Za-z0-9]{36}'
```

## Bar Widget Controls

| Action | Mouse |
| --- | --- |
| Open / close popup panel | Left click |
| One-click Wipe Now (`purge`) | Right click |
| Immediate secret scrub (`scrub --immediate`) | Middle click |

## Configuration

Settings are stored under `$XDG_CONFIG_HOME/omarchy/clipboard-guard/config.json` (default `~/.config/omarchy/clipboard-guard/config.json`):

```json
{
  "ephemeral": false,
  "auto_scrub": true,
  "ttl_seconds": 30,
  "poll_interval_seconds": 5,
  "clear_active_clipboard": true,
  "notify": true
}
```

State and counters are stored with `0600` permissions under `$XDG_STATE_HOME/omarchy/clipboard-guard/state.json`. Secret plaintext is never written to state; only truncated SHA-256 fingerprints and pattern names are tracked during the TTL window.

## Optional Hooks & Keybindings

### Hyprland Keybindings (`~/.config/hypr/bindings.lua`)

```lua
o.bind("SUPER + CTRL + SHIFT + X", "Wipe Clipboard Now", "~/.local/bin/omarchy-clipboard-guard purge")
o.bind("SUPER + CTRL + SHIFT + E", "Toggle Ephemeral Clipboard", "~/.local/bin/omarchy-clipboard-guard ephemeral toggle")
```

### Hyprlock / Hypridle Lock Hook (`~/.config/hypr/hypridle.conf`)

Trigger an ephemeral wipe automatically whenever the screen locks or the machine suspends:

```ini
general {
    lock_cmd = ~/.local/bin/omarchy-clipboard-guard session-hook lock; pidof hyprlock || hyprlock
    before_sleep_cmd = ~/.local/bin/omarchy-clipboard-guard session-hook lock
}
```

### Systemd User Services (Boot / Logout Wipe & Background Scrubber)

```sh
mkdir -p ~/.config/systemd/user
cp systemd/omarchy-clipboard-guard.service ~/.config/systemd/user/
cp systemd/omarchy-clipboard-guard-wipe.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now omarchy-clipboard-guard.service
systemctl --user enable --now omarchy-clipboard-guard-wipe.service
```

## Dependencies

- **Runtime:** Python 3.10+ (standard library only, zero pip dependencies) and Bash.
- **Desktop:** Omarchy Quattro 4.5+ (Qt 6.12 / Quickshell) for the native bar widget.
- **Optional clipboard clearing:** `wl-copy` (`wl-clipboard`, pre-installed on Omarchy) with automatic fallback to `xclip` / `xsel`.
- **Optional notifications:** `notify-send` or `omarchy-notification-send`.

## Development

```sh
make check
```

Runs Python unit tests, manifest and Qt 6.12 static validation, ShellCheck, and installer integration tests.

## Documentation

- [Wiki seed pages](wiki/Home.md), including [AI Lessons Learned](wiki/AI-Lessons-Learned.md) — to be published to the GitHub wiki
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Code of Conduct](CODE_OF_CONDUCT.md)

## License

MIT — see [LICENSE](LICENSE).

## Styling

Financial Times look and feel: salmon paper (`#fff1e5`), dark ink (`#33302e`), claret (`#990f3d`) and teal (`#0d7680`) accents, clean rules and serif display headings. Status colours for warnings/errors are retained. Preview images may need recapture on Omarchy to reflect the current styling.
