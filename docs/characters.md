# Characters

The floating orb can be replaced with a character from a zip. Two kinds of zip are accepted as they are:

- a [Clawd on Desk](https://github.com/rullerzhou-afk/clawd-on-desk) theme (`theme.json` + `assets/`)
- a Codex Pet (`pet.json` + one sprite sheet)

The orb stays the default. This file is the format both the Linux and the macOS widget follow.

## Zip layout

The zip must contain exactly one `theme.json` or `pet.json`, either at its root or inside one top-level folder. Only that folder is unpacked. The character id is the folder name, or the zip file name when the manifest is at the root. `orb` is reserved.

```text
doraemon/              # id "doraemon"
  theme.json
  assets/idle.svg ...
```

Import rejects, and leaves nothing behind for:

- zips over 80 MB, or over 160 MB unpacked, or a manifest over 512 KB
- entries that are symbolic links, absolute paths, contain `..` or backslashes
- an id that already exists
- a manifest that fails the checks below

SVG files are rewritten on import: `<script>` and `<foreignObject>` elements, `on*` attributes, `@import`, and every `href` or CSS `url()` that is not `#local` or `data:image/` are removed.

Characters are unpacked to `~/.config/agent-usage/characters/<id>/` on both Linux and macOS, next to the accounts and settings the shared Python core already keeps there.

## Usage state

The widget picks one state from every account it shows (the fan items), worst first:

| State | When |
|---|---|
| `login` | an account's login expired |
| `exhausted` | an account's headline limit is at 100% |
| `error` | an account's usage request failed |
| `low` | an account's headline limit is at or above the alert threshold in settings |
| `refreshing` | a refresh is running |
| `normal` | none of the above |

The headline limit is the one the fan shows: the shortest window, or the next longer one once it runs out. A rate-limited account (`limited`) counts as `normal`.

## Clawd theme

| Widget state | Theme state |
|---|---|
| `normal` | `idle` (required) |
| `refreshing` | `thinking` |
| `low` | `working` |
| `exhausted` | `sleeping` |
| `login` | `notification` |
| `error` | `error` |

A state binding is a file list (`["idle.svg"]`, first file used) or `{"files": [...], "fallbackTo": "other"}`. A missing state follows `fallbackTo`, then falls back to `idle`. Every file a used state names must exist in `assets/` and be SVG, PNG, APNG, GIF, WebP or JPEG.

When `viewBox` and `layout.contentBox` are both present, the image is scaled so the content box fills the window and is centered; the image is assumed to cover the whole `viewBox`. Otherwise the image is fitted into the window.

Not supported: eye tracking, click and drag reactions, working tiers, idle animations, mini mode, sounds.

## Codex Pet

`pet.json` needs `spritesheetPath` (a `.png` or `.webp` inside the folder) and an optional `spriteVersionNumber` of 1 (1536×1872) or 2 (1536×2288). Cells are 192×208, eight per row; frames play left to right with these durations in milliseconds and loop:

| Widget state | Row | Durations |
|---|---|---|
| `normal` | 0 idle | 280 110 110 140 140 320 |
| `refreshing` | 7 running | 120 120 120 120 120 220 |
| `low` | 8 review | 150 150 150 150 150 280 |
| `exhausted` | 6 waiting | 150 150 150 150 150 260 |
| `login` | 3 waving | 140 140 140 280 |
| `error` | 5 failed | 140 140 140 140 140 140 140 240 |

## Rendering

Most Clawd themes animate SVG with CSS, which librsvg and ImageIO show as a still frame, and GdkPixbuf shows only the first APNG frame. The character is therefore drawn in a transparent web view (WebKitGTK on Linux, WKWebView on macOS) with JavaScript off. The page holds one `<img>` for a theme, or one `<div>` with a CSS `step-end` keyframe animation over the sprite sheet for a pet, and is reloaded only when the state changes. Clicks and drags go to the widget, not the web view.

On Linux this needs `gir1.2-webkit2-4.1`. The web view is only created when a character is selected.
