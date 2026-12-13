#!/bin/bash
set -euo pipefail

config=${XDG_CONFIG_HOME:-$HOME/.config}
bin=$HOME/.local/bin/omarchy-clipboard-guard
program=$HOME/.local/share/omarchy-clipboard-guard/omarchy-clipboard-guard
plugin=sumoward.clipboard-guard

if [[ -L $bin && $(readlink -- "$bin") == "$program" ]]; then
  rm -f -- "$bin" "$program"
  rmdir -- "${program%/*}" 2>/dev/null || true
fi

if [[ -e $config/omarchy/plugins/$plugin || -e $HOME/.config/omarchy/plugins/$plugin ]]; then
  omarchy plugin remove "$plugin" --yes
fi

printf 'Removed Clipboard Guard. Your configuration in %s/omarchy/clipboard-guard was kept.\n' "$config"
