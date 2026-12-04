# agent-usage

[한국어](README.ko.md)

A Linux and macOS desktop widget that shows the usage of AI coding agents (Codex, Claude, Antigravity). It reads each agent's local login directly; no proxy is required.

![agent-usage](docs/banner.jpg)

## Features

### Characters

- Import a [Clawd on Desk](https://github.com/rullerzhou-afk/clawd-on-desk) theme zip or a Codex Pet zip with *Import zip* in settings, or by dropping the file.
- The character changes with usage: normal, refreshing, near limit, exhausted, login needed, error. With several accounts the worst state wins.
- Size 48–200pt, opacity 30–100%, always on top.
- The default is the orb. Pack format: [docs/characters.md](docs/characters.md).

![A character on the desktop with the fan open](docs/screenshots/en/hero.png)

<sub>Character shown: the Clawd Alive theme (Allan Oliveira Miraballes, CC BY-NC-SA 4.0). The Clawd character belongs to Anthropic.</sub>

### Fan and usage panel

- Clicking the character fans out one icon per agent, each labelled with the usage and the time until reset.
- The shortest limit (usually 5 hours) is shown first. When it or the weekly limit runs out, the weekly limit is shown.
- Clicking an icon opens a detail panel with every limit and the plan.

| Agent | Shown |
|---|---|
| Codex | 5-hour and weekly limits, per-model limits, 24-hour image generation limit, reset credits (count, expiry, use) |
| Claude | 5-hour and weekly limits, per-model weekly limits |
| Antigravity | 5-hour and weekly limits per model group |

*Use* on a reset credit really spends it. The confirmation dialog defaults to Cancel.

![Usage panel with Codex expanded](docs/screenshots/en/panel.png)

### Settings

Right-click the character → *Settings*, or the gear in the panel.

| Tab | Items |
|---|---|
| General | Language, start at login, top bar icon, refresh interval |
| Character | Per-state preview, character cards (select, delete), zip import and drop, open folder, size, opacity, always on top |
| Usage & alerts | Show used or remaining, show all accounts, alerts, threshold (also the near-limit threshold) |
| Agents and accounts | Turn agents on or off, add, sign in again, remove accounts, rename accounts (Linux) |

New accounts are saved after sign-in succeeds. On macOS, earlier unfinished entries can be retried or removed in Settings. They are excluded from the registered count and the fan. Removing a system account keeps the terminal CLI signed in.

![Character tab of the settings window](docs/screenshots/en/settings-character.png)

| General | Usage & alerts | Agents and accounts |
|---|---|---|
| ![General tab](docs/screenshots/en/settings-general.png) | ![Usage and alerts tab](docs/screenshots/en/settings-usage.png) | ![Agents and accounts tab](docs/screenshots/en/settings-agents.png) |

### Other

- Several accounts per agent. *Show all accounts* gives each account its own icon.
- Refreshes every 5 minutes by default and caches the last values, so they show right after a restart. A 429 from a usage API backs off from 5 to 30 minutes.
- Desktop notifications (off by default): threshold crossed, limit exhausted, limit reset. Each fires once until the limit resets.
- Usage in the top bar (Linux).

## Install

### Linux

Tested on Ubuntu 24.04 GNOME X11.

```bash
curl -fsSL https://raw.githubusercontent.com/Changroro/agent-usage/main/install.sh | bash
```

Installs the required system packages (may ask for the sudo password), installs to `~/.local/share/agent-usage`, and creates the `agent-usage` command and an app menu entry. Run the same command to update; add `-s -- --uninstall` after `bash` to remove.

Sign in to each agent with its CLI (`codex login`, `claude`, `agy`), then run `agent-usage`. Turn on *Start on login* in settings to keep it running.

### macOS

Apple Silicon, macOS 14 or later (tested on macOS 27). The window is a Swift app; usage is fetched by the same Python core as on Linux, run through [uv](https://docs.astral.sh/uv/).

1. `brew install uv`
2. Download `agent-usage-macos-arm64.zip` from the [latest release](https://github.com/Changroro/agent-usage/releases/latest), unzip it and move `Agent Usage.app` to Applications.
3. The app is not notarized, so the first launch is blocked. Use *System Settings → Privacy & Security → Open Anyway*, or run `xattr -dr com.apple.quarantine "/Applications/Agent Usage.app"` first.
4. Sign in to each agent (`codex login`, Claude Code, `agy`). Claude credentials are read from the Keychain item `Claude Code-credentials`, falling back to `~/.claude/.credentials.json`.

Building from source needs Xcode (or the Command Line Tools) and uv.

```bash
macos/build.sh                       # builds macos/build/Agent Usage.app (ad-hoc signed)
open "macos/build/Agent Usage.app"   # --args --open starts with the fan and panel open
```

Not available on macOS:

- Desktop notifications
- Top bar icon
- *Show all* in the right-click menu
- Adding Antigravity accounts (the macOS Keychain cannot be split per account)
- Adding or re-signing Claude accounts without the `claude` CLI

## Usage

| Action | Result |
|---|---|
| Click the character | Open or close the fan |
| Drag the character | Move it. The fan and an open panel follow, and the position is saved |
| Click an agent icon | Detail panel for that agent |
| Right-click the character | Show all, Settings, Refresh, Quit |

`agent-usage --open` starts with the panel open. The language follows the system; set `AGENT_USAGE_LANGUAGE=ko` or `en` to override.

## Data sources

| Agent | Accounts | Usage |
|---|---|---|
| Codex | `~/.codex`, accounts added in the widget (`CODEX_HOME`) | `wham/usage`, reset credit API, image limit headers |
| Claude | `~/.claude` (Keychain on macOS), accounts added in the widget (`CLAUDE_CONFIG_DIR`) | `api/oauth/usage` |
| Antigravity | System keyring account, accounts added in the widget (separate `HOME`, file token storage) | `agy -p /usage` |

- Tokens are only sent to each agent's own API. Token refresh is left to each CLI.
- Accounts, settings and characters are stored in `~/.config/agent-usage/`.
- The image limit is read from the headers of a rejected image request with an empty prompt. The server rejects it, so no image is generated.

## Development

```bash
python3 -m unittest discover -s tests
for l in ko en; do AGENT_USAGE_LANGUAGE=$l ./scripts/screenshots.py; done   # regenerate README screenshots from sample data
```

## License

MIT
