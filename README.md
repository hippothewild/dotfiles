# dotfiles

Jihwan Chun's personal dotfiles for macOS.

## Quick Start

```sh
git clone https://github.com/hippothewild/dotfiles.git
cd dotfiles
./bootstrap
```

## What's Included

| File / Directory       | Description                                                |
| ---------------------- | ---------------------------------------------------------- |
| `bootstrap`            | Main setup script (Homebrew, shell, editor, macOS configs) |
| `Brewfile`             | Homebrew packages, casks, MAS apps, VSCode extensions      |
| `.zshrc`               | Zsh configuration with oh-my-zsh                           |
| `.vimrc`               | Vim configuration                                          |
| `.macos`               | macOS system preferences                                   |
| `.gitconfig`           | Git configuration                                          |
| `wezterm.lua`          | WezTerm terminal configuration                             |
| `vscode_settings.json` | VSCode settings                                            |
| `claude/`              | Claude Code configuration                                  |
| `codex/`               | Codex configuration, including Full access defaults         |
| `migration/`           | Machine migration backup/restore scripts                   |

When running the bootstrap script, dotfiles and editor configs are **symlinked** from this repository. Back up any existing configs before running on a machine with your own settings.

`bootstrap` links `~/.codex/config.toml` to `codex/config.toml`, saving an existing
regular file as `~/.codex/config.toml.backup`. The committed version leaves out private
sections: trusted projects, internal MCP servers, OAuth clients and hook trust. Codex
writes those into the same file on each machine, so review it before committing changes.
It also contains machine-specific paths for MCP servers and ChatGPT plugins; review
these when moving to a different home directory or app installation. Sign in to Codex
separately on the new machine.
