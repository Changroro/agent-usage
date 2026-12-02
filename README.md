# agent-usage

[한국어](README.ko.md)

A floating desktop widget for Linux and macOS that shows how much of your AI coding agent quotas you have used. It reads each agent's own local sign-in, so no proxy is needed.

**Supported agents: Codex, Claude and Antigravity only.**

| Floating bubble | Usage panel |
|---|---|
| ![Bubble with the agent fan open](docs/screenshots/fan.png) | ![Usage panel with Codex expanded](docs/screenshots/panel.png) |

## Features

**All agents**

- A floating energy orb that stays on top, slowly turning while its colors drift. Click it to fan out one bubble per agent with its usage and time to reset.
- Click an agent bubble for its detail panel with every usage window and the plan name.
- Several accounts per agent. Add or sign in again from the panel, and the sign-in page opens in your browser.
- Turn on *Show all accounts* in settings to get one numbered bubble per account. Many bubbles wrap around the orb, and in a screen corner they spread out within the space left.
- Top bar indicators with the current usage of each agent.
- The bubbles and the top bar show the shortest limit (usually 5 hours) first. When it runs out, or when the weekly limit runs out, they switch to the weekly limit, marked with `W`.
- Polls every 5 minutes by default. The last values are cached, so they show right away after a restart. When a usage API rate-limits you, the widget waits 5 to 30 minutes and keeps showing the last value.
- Optional desktop alerts, off by default: when a limit crosses the threshold you set with a slider (50–100%), when it runs out, and when it resets. Each alert fires once per limit until it resets.
- A settings window with General, Character, Usage & alerts, and Agents & accounts tabs: language, start on login, top bar icons, refresh interval, character cards with a live preview per state, size (48–200 pt), opacity, always on top, used or remaining display, showing all accounts, alerts, and which agents to show.
- Optional character instead of the orb: import a [Clawd on Desk](https://github.com/rullerzhou-afk/clawd-on-desk) theme zip or a Codex Pet zip in settings. It changes with your usage: normal, refreshing, near the limit, limit used up, login needed, error. See [docs/characters.md](docs/characters.md).
- Values fill in smoothly when they change, and rows slide open.

**Codex**

- 5-hour and weekly limits, plus any extra per-model limits on the account.
- Rate limit reset credits: the count, and each credit's expiry date with a *Use* button, soonest first, so you pick which one to spend. **Use spends that credit for real**, so it asks first with Cancel as the default.
- The 24-hour image generation limit, also shown as a thin inner ring in the bubble.

**Claude**

- 5-hour and weekly limits.
- Per-model weekly limits such as Opus or Sonnet.

**Antigravity**

- 5-hour and weekly limits for each model group.

## Installation

### Linux

Tested on Ubuntu 24.04 with GNOME on X11.

```bash
curl -fsSL https://raw.githubusercontent.com/Changroro/agent-usage/main/install.sh | bash
```

This installs the system packages it needs (asks for your sudo password if any are missing), puts the widget in `~/.local/share/agent-usage`, and adds the `agent-usage` command and an app menu entry. Run the same line again to update. Add `-s -- --uninstall` after `bash` to remove it.

Then sign in to the agents you use with their own CLI (`codex login`, `claude`, `agy`) and run `agent-usage`. Turn on *Start on login* in the settings to keep it running.

### macOS

For Apple Silicon on macOS 14 or later (tested on macOS 27). The app is a native Swift floating orb, and usage is fetched by the same Python core as on Linux, run through [uv](https://docs.astral.sh/uv/). uv downloads Python by itself.

1. Install uv: `brew install uv`
2. Download `agent-usage-macos-arm64.zip` from the [latest release](https://github.com/Changroro/agent-usage/releases/latest), unzip it and move `Agent Usage.app` to `Applications`.
3. The app is not signed by a registered developer, so macOS blocks the first launch. Try to open it once, then click *Open Anyway* in *System Settings → Privacy & Security*. Or run `xattr -dr com.apple.quarantine "/Applications/Agent Usage.app"` in Terminal before opening it.
4. Sign in to the agents you use (`codex login`, Claude Code, `agy`). Claude credentials are read from the Keychain item `Claude Code-credentials`, like Claude Code itself, and from `~/.claude/.credentials.json` only when that item does not exist.

To build from source you need Xcode (or the Command Line Tools) and uv.

```bash
macos/build.sh                       # builds macos/build/Agent Usage.app (ad-hoc signed)
open "macos/build/Agent Usage.app"   # add --args --open to open the fan and the panel right away
```

Characters, the settings window (right-click the orb, or the gear in the panel), size, opacity and start on login work on macOS too. Not on macOS yet:

- Desktop notifications
- Menu bar icons
- *Show all* in the right-click menu
- Adding Antigravity accounts (the macOS Keychain cannot be split per account)
- Adding or re-signing Claude accounts needs the `claude` CLI installed

## Usage

| Action | Result |
|---|---|
| Click the bubble | Fan out the agent bubbles, click again to fold |
| Drag the bubble | Move it. The fan and the open panel follow, and the position is remembered |
| Click an agent bubble | Open that agent's detail panel |
| Right-click the bubble | Show all, settings, refresh, quit |
| Gear icon in the panel | Settings: general, character, usage and alerts, agents and accounts |

`agent-usage --open` also opens the panel right away. The language follows the system, and `AGENT_USAGE_LANGUAGE=ko` or `en` overrides it.

## Where the data comes from

| Agent | Accounts | Usage |
|---|---|---|
| Codex | `~/.codex`, accounts added here (`CODEX_HOME`) | `wham/usage`, reset credit API, image limit headers |
| Claude | `~/.claude` (the Keychain on macOS), accounts added here (`CLAUDE_CONFIG_DIR`) | `api/oauth/usage` |
| Antigravity | the system keyring account, accounts added here (separate `HOME`, file token storage) | `agy -p /usage` |

Tokens are only sent to each agent's own API. The widget never refreshes tokens itself and leaves that to each CLI. Added accounts and the bubble position are stored in `~/.config/agent-usage/`.

The image limit is read from the headers of an image request with an empty prompt. The server rejects it, so no image is generated.

## Development

```bash
python3 -m unittest discover -s tests
AGENT_USAGE_LANGUAGE=en ./scripts/screenshots.py   # regenerate the README screenshots from sample data
```

Agent icons come from [LobeHub Icons](https://github.com/lobehub/lobe-icons) (MIT, `assets/LobeHub-LICENSE`). The orb image (`assets/orb.png`) was made for this project with OpenAI image generation through Codex.

## License

MIT
