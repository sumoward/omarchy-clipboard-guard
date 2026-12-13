#!/bin/bash
# shellcheck disable=SC2016
set -euo pipefail

root=$(realpath "$(dirname "$0")/..")
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

export HOME="$scratch/home with space"
export XDG_CONFIG_HOME="$scratch/config"
export XDG_STATE_HOME="$scratch/state"
export OMARCHY_LOG="$scratch/omarchy.log"
export PATH="$scratch/bin:$PATH"

mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_STATE_HOME" "$scratch/bin"

printf '%s\n' '#!/bin/bash' 'printf "%s\n" "$*" >> "$OMARCHY_LOG"' > "$scratch/bin/omarchy"
touch "$scratch/bin/omarchy-plugin-add"
chmod +x "$scratch/bin/omarchy" "$scratch/bin/omarchy-plugin-add"

# Native install
"$root/install.sh" >/dev/null
[[ -L "$HOME/.local/bin/omarchy-clipboard-guard" ]]
grep -Fx "plugin add $root --enable --yes" "$OMARCHY_LOG" >/dev/null
"$HOME/.local/bin/omarchy-clipboard-guard" status --json >/dev/null

# Idempotent reinstall when plugin dir exists
mkdir -p "$XDG_CONFIG_HOME/omarchy/plugins/sumoward.clipboard-guard"
"$root/install.sh" >/dev/null
grep -Fx "plugin enable sumoward.clipboard-guard" "$OMARCHY_LOG" >/dev/null

# Uninstall removes symlink and delegates plugin remove
"$root/uninstall.sh" >/dev/null
[[ ! -L "$HOME/.local/bin/omarchy-clipboard-guard" ]]
grep -Fx "plugin remove sumoward.clipboard-guard --yes" "$OMARCHY_LOG" >/dev/null

# Refuse overwriting unmanaged binary
mkdir -p "$HOME/.local/bin"
printf '%s\n' '#!/bin/sh' > "$HOME/.local/bin/omarchy-clipboard-guard"
if "$root/install.sh" cli >/dev/null 2>&1; then
  echo 'Expected install.sh to refuse overwriting unmanaged binary' >&2
  exit 1
fi
rm -f "$HOME/.local/bin/omarchy-clipboard-guard"

printf 'PASS: install.sh and uninstall.sh integration tests\n'
