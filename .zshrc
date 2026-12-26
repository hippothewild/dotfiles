# ============================================================================
# Oh-My-Zsh Configuration
# ============================================================================

# Path to your oh-my-zsh installation
export ZSH=$HOME/.oh-my-zsh

# Disable auto-setting terminal title
DISABLE_AUTO_TITLE="true"

# Plugins
# (shrink-path, fzf and wd are loaded separately below)
plugins=(git)

# Skip the fpath ownership audit on every startup (single-user machine)
ZSH_DISABLE_COMPFIX="true"

# Only remind about updates: a question can't be answered while loading late
zstyle ':omz:update' mode reminder

# Locale
export LANG="en_US.UTF-8"
export LC_ALL="en_US.UTF-8"
export LC_CTYPE="en_US.UTF-8"

# Completion dirs must be set before oh-my-zsh, which runs compinit itself.
# ~/.zprofile adds the OrbStack dir in login shells only; adding it here too
# keeps fpath identical, so login/non-login shells share one completion dump.
typeset -U fpath
fpath+=(~/.orbstack/shell/completions/zsh ~/.zfunc $ZSH/plugins/wd)

# What the first prompt needs. The rest of oh-my-zsh loads right after it is
# drawn, see "Deferred Loading" at the end. zsh reads the history file as soon as
# .zshrc is done, so the history settings can't wait.
source $ZSH/lib/history.zsh
source $ZSH/plugins/shrink-path/shrink-path.plugin.zsh
autoload -Uz colors && colors
setopt prompt_subst
bindkey -e
git_prompt_info() { :; }  # replaced by oh-my-zsh

# ============================================================================
# Custom Prompt Theme
# ============================================================================

# The git segment runs in the background through oh-my-zsh's async prompt: the
# prompt shows immediately and RPROMPT fills in when git finishes (git status
# takes 300ms+ in big repos).
PROMPT='%{$fg[yellow]%}$(shrink_path -l -t)%(?,,%{${fg_bold[white]}%} [%?]) %{$reset_color%}'
RPROMPT='$(git_prompt_info)'

# ============================================================================
# Homebrew
# ============================================================================

export HOMEBREW_PREFIX="/opt/homebrew"
export HOMEBREW_CELLAR="/opt/homebrew/Cellar"
export HOMEBREW_REPOSITORY="/opt/homebrew"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin${PATH+:$PATH}"
export MANPATH="/opt/homebrew/share/man${MANPATH+:$MANPATH}:"
export INFOPATH="/opt/homebrew/share/info:${INFOPATH:-}"

# ============================================================================
# Development Tools
# ============================================================================

# VS Code
alias c='code'

# Claude Code (skip permission prompts)
alias cld='claude --dangerously-skip-permissions'
alias clr='claude --resume'

# Rex restore: after a Rex server/laptop restart the blocks come back with the
# same REX_BLOCK. Rex resumes Claude by itself. For what it can't resume (Codex,
# Claude with untrusted flags) claude/hooks/rex-agent-record.py leaves
# ~/.local/state/rex-agents/<block>.json, used once from the first prompt.
# Agent hooks keep those records current; `rex-save --dry-run` shows the state.
alias rex-save="$HOME/dev/personal/dotfiles/claude/hooks/rex-agent-record.py sync"
rex_resume_agent() {
  add-zsh-hook -d precmd rex_resume_agent
  local f=$HOME/.local/state/rex-agents/${REX_BLOCK#block:}.json
  [[ -r $f ]] || return
  local agent sid cwd
  agent=$(/usr/bin/plutil -extract agent raw -o - "$f" 2>/dev/null) || agent=claude
  sid=$(/usr/bin/plutil -extract session_id raw -o - "$f" 2>/dev/null) || return
  cwd=$(/usr/bin/plutil -extract cwd raw -o - "$f" 2>/dev/null)
  rm -f -- "$f"  # consume first so a crash can never loop
  [[ -n $sid ]] || return
  [[ -d $cwd ]] && builtin cd -- "$cwd"
  print -P "%F{244}rex: resuming $agent session ${sid[1,8]}…%f"
  if [[ $agent == codex ]]; then
    codex resume "$sid"
  else
    claude --resume "$sid"
  fi
}
# Codex has no SessionEnd hook: drop the record when codex exits on its own.
# A shutdown ends it with a signal, and then the record has to survive.
# Its SessionStart hook only runs at the first prompt, so record a resumed
# session here: otherwise a second restart before any prompt would lose it.
codex() {
  [[ $REX_BLOCK == block:* && $1 == resume && $2 =~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$' ]] &&
    "$HOME/dev/personal/dotfiles/claude/hooks/rex-agent-record.py" resumed "$2"
  command codex "$@"
  local rc=$? f=$HOME/.local/state/rex-agents/${REX_BLOCK#block:}.json
  (( rc == 0 )) && [[ $REX_BLOCK == block:* && -r $f ]] && grep -q '"agent": "codex"' "$f" && rm -f -- "$f"
  return $rc
}
if [[ -o interactive && $REX_BLOCK == block:* && -z $CLAUDECODE ]]; then
  autoload -Uz add-zsh-hook
  add-zsh-hook precmd rex_resume_agent
fi

# Codex Remote in cmux: bypass server-side hooks; keep client-side OSC alerts.
# Workaround for https://github.com/manaflow-ai/cmux/issues/14853
# Explicit --remote is required: these -c options otherwise force embedded mode.
function codex-remote() {
  # --remote only supports the interactive TUI. Pass management/exec commands
  # and explicitly selected transports through without the TUI defaults.
  local arg skip_value=0
  for arg in "$@"; do
    if (( skip_value )); then
      skip_value=0
      continue
    fi
    case "$arg" in
      --remote|--remote=*|--no-daemon|--help|-h|--version|-V|\
      exec|e|review|login|logout|mcp|plugin|mcp-server|app-server|\
      remote-control|app|completion|update|doctor|sandbox|debug|apply|a|\
      queue|archive|delete|unarchive|migrate-rollouts|cloud|exec-server|features|help)
        CMUX_CODEX_HOOKS_DISABLED=1 /Applications/cmux.app/Contents/Resources/bin/cmux-codex-wrapper "$@"
        return $?
        ;;
      -c|--config|-m|--model|-p|--profile|-C|--cd|-a|--ask-for-approval|\
      -s|--sandbox|-i|--image|--add-dir|--enable|--disable|--local-provider|--remote-auth-token-env)
        skip_value=1 ;;
      --) break ;;
      -*) ;;
      *) break ;;
    esac
  done
  # --remote connects only; it does not auto-start the daemon. Always use the
  # daemon's idempotent start command, which also handles stale socket links
  # after reboot. A socket-file existence check cannot establish readiness.
  CMUX_CODEX_HOOKS_DISABLED=1 /Applications/cmux.app/Contents/Resources/bin/cmux-codex-wrapper \
    app-server daemon start >/dev/null || return $?

  CMUX_CODEX_HOOKS_DISABLED=1 /Applications/cmux.app/Contents/Resources/bin/cmux-codex-wrapper \
    --remote unix:// -C "$PWD" \
    -c 'tui.notifications=true' \
    -c 'tui.notification_method="osc9"' \
    -c 'tui.notification_condition="always"' "$@"
}

# Use the Remote-compatible launch by default in cmux terminals.
if [[ -n "${CMUX_SURFACE_ID:-}" ]]; then
  alias codex='codex-remote'
fi

# Golang
export GOPATH=$HOME/dev/go
export GOROOT="$HOMEBREW_PREFIX/opt/go/libexec"
export PATH=$PATH:$GOROOT/bin:$GOPATH/bin

# Java (OpenJDK)
export PATH="/opt/homebrew/opt/openjdk/bin:$PATH"

# Node.js
export PATH="/opt/homebrew/opt/node@20/bin:$PATH"

# Python
alias python='python3'
alias pip='pip3'

# ============================================================================
# Kubernetes
# ============================================================================

# Kubeconfig - merge all config files from ~/.kube/configs (also written to
# by support-toolkit's `kc` for clusters it manages, e.g. `kc -c capella`)
if [ -d "$HOME/.kube/configs" ]; then
  # oN keeps directory order, which decides whose current-context wins
  () {
    setopt local_options extended_glob
    local -a files=($HOME/.kube/configs/**/(#i)*.kubeconfig.yaml(NDoN))
    export KUBECONFIG=${(j.:.)files}
  }
fi

# Kubernetes aliases
alias k='kubectl'
alias kx='kubectx'
alias kns='kubens'
alias kubetoken='kubectl -n kube-utils get secret -o json | jq ".items[] | select(.metadata.name | contains(\"kubernetes-dashboard-token\"))" | jq -r ".data.token" | base64 --decode | pbcopy'

# ============================================================================
# Utilities
# ============================================================================

# fzf configuration
export FZF_DEFAULT_COMMAND='fd --type f'

# ============================================================================
# Cloud Providers
# ============================================================================

# Google Cloud SDK
if [ -f "$HOME/Downloads/google-cloud-sdk/path.zsh.inc" ]; then
  source "$HOME/Downloads/google-cloud-sdk/path.zsh.inc"
fi
if [ -f "$HOME/Downloads/google-cloud-sdk/completion.zsh.inc" ]; then
  source "$HOME/Downloads/google-cloud-sdk/completion.zsh.inc"
fi

# Nebius CLI
# (its path.zsh.inc only does this, but forks several processes)
[[ -d $HOME/.nebius/bin ]] && export PATH="$HOME/.nebius/bin:$PATH"

# ============================================================================
# Node.js Version Managers
# ============================================================================

# nvm (Node Version Manager)
export NVM_DIR="$HOME/.nvm"
[ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"
[ -s "$NVM_DIR/bash_completion" ] && \. "$NVM_DIR/bash_completion"

# pnpm
export PNPM_HOME="$HOME/Library/pnpm"
case ":$PATH:" in
  *":$PNPM_HOME:"*) ;;
  *) export PATH="$PNPM_HOME:$PATH" ;;
esac

# ============================================================================
# Build Tools
# ============================================================================

# moonrepo
export PATH="$HOME/.moon/bin:$PATH"
alias mx='moonx'

# Override make command to use moonx when moon.yml exists
function make() {
  if [ -f ./moon.yml ]; then
    echo "moon.yml found, Using moonx..."
    mx "$@"
  else
    /usr/bin/make "$@"
  fi
}

export PATH="$HOME/.local/bin:$PATH"

# ============================================================================
# Deferred Loading
# ============================================================================

# Everything slow. Runs inside a function, so variables need `typeset -g`.
_zshrc_slow() {
  source $HOME/.oh-my-zsh/oh-my-zsh.sh

  # After oh-my-zsh, which sets its own defaults
  ZSH_THEME_GIT_PROMPT_PREFIX="%{$fg[blue]%}("
  ZSH_THEME_GIT_PROMPT_SUFFIX=")%{$reset_color%}"
  ZSH_THEME_GIT_PROMPT_DIRTY="%{$fg[red]%}*%{$reset_color%}"
  ZSH_THEME_GIT_PROMPT_CLEAN=""

  # wd: loading the plugin runs wd.sh, so wait until it is actually used
  wd() {
    unfunction wd
    source $ZSH/plugins/wd/wd.plugin.zsh
    wd "$@"
  }

  # fzf key bindings/completion. The cache name holds the resolved Cellar path,
  # so a brew upgrade regenerates it.
  if (( $+commands[fzf] )); then
    () {
      local cache=$ZSH_CACHE_DIR/fzf-init${${commands[fzf]:A}//\//-}.zsh
      if [[ ! -s $cache ]]; then
        fzf --zsh >| $cache.$$ && mv -f $cache.$$ $cache
      fi
      source $cache
    }
  fi

  # Mise (runtime version manager) - https://github.com/jdx/mise
  if (( $+commands[mise] )); then
    eval "$(mise activate zsh)"
  fi

  # Use eza instead of ls (modern ls replacement)
  alias ls='eza'

  # SSH hosts autocompletion - only use hosts from config files
  zstyle ':completion:*:(ssh|scp|sftp):*' hosts off
  zstyle ':completion:*:(ssh|scp|sftp):*' users off
  zstyle ':completion:*:(ssh|scp|sftp):*' tag-order '!*'
  zstyle ':completion:*:(ssh|scp|sftp):argument-1:*' tag-order '!*'
  zstyle -e ':completion:*:(ssh|scp|sftp):*' hosts 'reply=()'
  zstyle -e ':completion:*:(ssh|scp|sftp):*' users 'reply=()'

  # Fast SSH completion from config files
  _ssh_fast() {
    local -a hosts
    hosts=(${(f)"$(grep -h "^Host " ~/.ssh/config ~/.ssh/config.d/**/*.config(N) 2>/dev/null | awk '{print $2}' | grep -v "*")"})
    compadd -a hosts
  }
  compdef _ssh_fast ssh scp sftp
}

# Runs once, from whichever comes first: zle going idle after drawing the first
# prompt, or Enter/Tab typed before that (they need the aliases and completions).
_zshrc_finish() {
  zle -F $_zshrc_fd
  exec {_zshrc_fd}<&-
  zle -A .accept-line accept-line
  zle -A .expand-or-complete expand-or-complete
  local hook
  local -a before=($precmd_functions)
  _zshrc_slow
  # These hooks missed the first prompt
  for hook in ${precmd_functions:|before}; do
    $hook
  done
  unset _zshrc_fd
  unfunction _zshrc_slow _zshrc_finish _zshrc_idle
}
_zshrc_idle() {
  _zshrc_finish
  zle .reset-prompt
  zle -R
}
_zshrc_accept_line() {
  _zshrc_finish
  zle accept-line
}
_zshrc_complete() {
  _zshrc_finish
  zle ${$(bindkey '^I')[2]}
}

# Load at once when there is no prompt to wait for (zsh -c, editors, scripts), or
# when the first prompt starts an agent that should get the full environment.
if [[ -o zle && -t 0 && -z $ZSH_EXECUTION_STRING && ! -r $HOME/.local/state/rex-agents/${REX_BLOCK#block:}.json ]]; then
  exec {_zshrc_fd}</dev/null
  zle -F $_zshrc_fd _zshrc_idle
  zle -N accept-line _zshrc_accept_line
  zle -N expand-or-complete _zshrc_complete
else
  _zshrc_slow
  unfunction -m '_zshrc_*'
fi
