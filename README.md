# Fate/Grand Order Wars VN Reader

A Ren'Py visual novel reader for Fate/Grand Order story scripts (NA and JP),
built on [Fate-Grand-Reader](https://github.com/Quessian-Phaedrus-Sternabite/Fate-Grand-Reader)
(`pr16` branch — reader menu and effects by
[bugbugbugdebug](https://github.com/bugbugbugdebug), PR #16).

It turns Atlas Academy war data into a readable VN: chapters, backgrounds,
characters, BGM, voices, sound effects and talk-scene effects, with an
offline mode, per-war downloads, and a full Russian translation override.

Русская версия: [README.ru.md](README.ru.md)

## Features

- **NA and JP story** — 204 NA wars plus JP-only events (250 wars in the JP
  list), grouped into parts: Singularities, Pseudo-Singularities, Lostbelts,
  Ordeal Call, Aftertime, and Events.
- **Live API or offline cache** — war metadata comes from the Atlas Academy
  API; with `"offline": true` in `game/config.json` (also toggled from
  Settings) all network requests are disabled and the pre-seeded cache under
  `game/cache/` is used instead.
- **Per-war downloads** — download (or delete) a single war from the chapter
  screen, with a progress bar. Downloads fetch scripts first, then
  backgrounds, characters, BGM, images and sound effects, and record the war
  in `game/war_downloads.json`. On PC downloads run in 6 parallel workers
  (~5 requests/second); on Android they are sequential (1 worker), since
  parallel fetches make Atlas truncate connections more often on a mobile
  link.
- **Download full story (offline)** — one button downloads all 28 main-story
  wars (Singularities through Ordeal Call).
- **Script playback** — FGO raw script text is parsed into Ren'Py dialogue
  flow: dialogue, narration, choices, backgrounds, character sprites,
  cut-ins, blur, flashes, fades, wipes, camera moves, and special figure
  shaders.
- **Russian translation override** — `game/translations/texts_<warId>_ru.json`
  files replace the displayed text. Toggle in Settings → Content & Display
  (Translation: Russian / Original), independent of the Language setting
  (EN/JP). Wars with a translation show a green **RU** badge in the war list.
  Translation files are reloaded automatically when changed, per-war maps
  prevent one war's translation from leaking into another, and the Master
  name (`[%1]`) and gender (`[&he:she]`) placeholders are substituted at
  display time. 97 wars are translated (full main story including Ordeal
  Call, OC4 and the Finale, plus 65 events).
- **Master name and gender** — set from Settings; the name is entered in a
  separate dialog so the keyboard does not pop up constantly, and gender
  picks the right form for `[&he:she]` tags.
- **Backlog** — the in-game backlog stores the source line and re-translates
  it live when the Russian toggle is switched.
- **Resume** — reopening a war offers to continue from the last chapter/phase
  read.
- **Settings** — text speed, auto wait, master name/gender, language
  (NA/JP), offline mode, and the Russian translation toggle, backed by
  `game/config.json`.
- **Sound** — BGM, voices and sound effects; sound effects are downloaded
  from Atlas Academy on demand into `game/assets/se/`.
- **Event promo videos** — see below.

## Structure

- `game/script.rpy` — Ren'Py entrypoint and playback flow
- `game/atlas_api.py` — Atlas Academy fetch and cache manager
- `game/fgo_parser.py` — FGO raw script parser
- `game/cache.py` — file-based HTTP cache for JSON and text
- `game/config.json` — settings (language, offline mode, master name/gender,
  Russian toggle)
- `game/vn_engine.rpy` — translation map, text rendering, player settings
- `game/vn_flow.rpy` — war list, parts, chapter select, war loading, playback
- `game/vn_screens.rpy` — war list / chapter / settings / backlog screens
- `game/vn_war_download.rpy` — per-war and full-story downloads, manifest
- `game/vn_android_import.rpy` — translation import on Android (SAF picker)
- `game/vn_*.rpy` — playback engine: backgrounds, characters, cut-ins, blur,
  flashes, screen effects, special figure shaders, voice and sound effects
- `game/fgo_fx_runtime.rpy` — talk-scene particle effects runtime
- `game/texts_en_all.json` — full EN text export (204 wars, ~570k lines)
- `game/texts_jp_only.json` — JP-only text export
- `game/jp_wars.json` — JP-only war list
- `game/translations/` — Russian translation files, one per war
- `game/war_downloads.json` — download manifest (which wars are downloaded)
- `game/war_promos.json` — optional event promo video links
- `tools/prepare_slim_build.py` — slim-build script (see below)

## Requirements

- [Ren'Py 8.6.2](https://www.renpy.org/) SDK to run or build the project.
- Python 3 for the helper scripts in `tools/` (only `prepare_slim_build.py`
  needs it).
- Internet on first run (to download wars), unless the pre-seeded cache is
  present — then the reader works fully offline.

## Quick start (PC)

1. Open this folder as a Ren'Py project (Ren'Py Launcher → choose the
   project directory).
2. Launch the game.
3. Pick a part (e.g. Singularities), then a war and a chapter.
4. To read offline: download the war first (chapter screen → "Download war"),
   or use "Download story (offline)" from the war list to fetch the whole
   main story at once.

The first launch builds the war list from the cached Atlas export
(`game/cache/`). Fuyuki (war 100) is built in and cannot be deleted.

## Offline mode

Set `"offline": true` in `game/config.json`, or toggle it in Settings.
In offline mode the reader never touches the network: the war list, war
details, scripts, backgrounds, characters, BGM and sound effects all come
from `game/cache/` (pre-seeded) or from wars you downloaded earlier.
Cache files live under `cache/<region>/atlas_academy/` inside the game
directory (`json/`, `text/`, `asset/` subfolders, named by the SHA-256 of
their URL).

## Downloads

- **One war**: chapter screen → "Download war". Scripts download first
  (in parallel on PC, sequentially on Android), then assets. A downloaded
  war shows "Delete war (X MB)"; Fuyuki shows "Built in".
- **Full story**: war list → "Download story (offline)". Queues the 28
  main-story wars (101–108, 201–204, 300–311, 400, 402, 403, 404).
- **Manifest**: `game/war_downloads.json` records downloaded wars, their
  size and file list, so the UI knows what is on disk. Deleting a war
  removes only files no other downloaded war uses.
- Downloads are never silently skipped: a file that fails after its retries
  aborts that war's download instead of being left out.

## Russian translation

Translation files live in `game/translations/`, one JSON per war:

```json
{
  "102": {
    "L1": "Ха-ха! Ну же, [%1],\nты ведь не разозлился, да?",
    "L2": "..."
  }
}
```

- The key is the war id; inner keys are line ids (`L1`, `L2`, …) matching
  the source text in `texts_en_all.json` / `texts_jp_only.json`.
- `[%1]` is replaced with the Master name, `[&he:she]` picks the form
  matching the Master gender from Settings.
- To add a translation: drop a `texts_<warId>_ru.json` file into
  `game/translations/` — it is picked up automatically (no restart needed;
  the map reloads when files change). On Android, use the in-game
  "Import translations…" button (Settings or war list), which opens the
  system file/folder picker — modern Android does not allow browsing
  `Android/data/` directly.
- To export a war's source text for translation, use the export button in
  the game; it writes the EN/JP lines with their `L`-ids.

## Event promo videos

Optional event promo links are stored in `game/war_promos.json`, keyed by Atlas war ID. A configured
promo is shown as the first plate in that war's chapter list and opens in the user's browser.

```json
{
    "promos": {
        "WAR_ID": {
            "title": "Watch Event Promo",
            "url": "https://www.youtube.com/watch?v=VIDEO_ID"
        }
    }
}
```

Only HTTPS links on `youtube.com` or `youtu.be` are accepted. Add another entry to the `promos`
object when a future event needs a video; no Ren'Py code change is required.

## Reader features

- Main menu, war and chapter selection, settings screen (text speed, auto wait, master name/gender) backed by `game/config.json`
- Script playback engine split into `game/vn_*.rpy`: backgrounds, characters, cut-ins, blur, flashes, screen effects, special figure shaders, voice and sound effects (sound effects are downloaded from Atlas Academy on demand into `game/assets/se/`)
- Optional offline mode (`"offline": true` in `game/config.json`) that disables network requests (also toggled from Settings)

## Talk effects

FGO talk-scene effects (`effect`, `backeffect`, `forwardeffect`, `charaeffect`, ...) are drawn by a particle runtime in `game/fgo_fx_runtime.rpy`.
- `game/fx_generated/` holds one small data file per supported effect (generated from the game's effect prefabs).
- `game/assets/fx/gen/` holds the textures those effects draw, extracted from the game data.
- If an effect's textures are missing, the reader logs a line to `log.txt` and skips that effect; the script keeps playing.
- Special figure effects use two masks in `game/assets/special_fx/` that are not shipped; without them the figure is drawn unmasked.

## Android

Build with Ren'Py's Android support (RAPT) from the Ren'Py Launcher
("Android" → "Build Package"). See `android.json` for the package config
(`ru.fatecustomwars.fgoreader`).

Android specifics:

- Downloads are sequential (1 worker) — parallel fetches on a mobile link
  make Atlas truncate connections more often.
- Built-in translations (`game/translations/` inside the APK) are read
  through Ren'Py's loader, since the APK is not a real filesystem; the
  war-list RU badges use a built-in war-id list, so they show even if the
  loader's file list is incomplete at startup.
- User translations are imported through the in-game picker
  (ACTION_OPEN_DOCUMENT_TREE / file picker) into the app's external files
  directory — the `Android/data/` folder itself is not browsable on modern
  Android.
- The download cache and `war_downloads.json` live in the app's private
  storage (`renpy.config.gamedir`), so they survive app restarts.

## Web

A Ren'Py web build works with the 8.6.2 web SDK: build the project for web
and serve the output with COOP/COEP headers (see `serve.py` in a web
distribution) — otherwise the WASM runtime will not start. Remote files are
loaded progressively.

## Slim build

`tools/prepare_slim_build.py` produces a minimal distributable from a full
project directory:

```sh
python3 tools/prepare_slim_build.py --game-dir path/to/game --yes
```

It wipes the download cache (`game/cache/<NA|JP>/atlas_academy/`), keeps
built-in translations, re-downloads the current war-list exports and the
story/event banners, and resets `war_downloads.json` so the UI does not lie
about what is on disk. In practice it roughly halves the project
(411 MB → 224 MB on the reference copy). Run `--dry-run` first to preview;
`--banners-only` refreshes just the banners.

## Notes

- The parser supports the dialogue, choice, background, character, BGM, SE,
  effect and camera commands found in Atlas Academy script text; unsupported
  commands are logged and skipped.
- Cache files are stored under `cache/<region>/atlas_academy/` inside the
  Ren'Py game directory.
- The frontend is intentionally minimal so the core fetching/caching/parser flow can be validated first.
- War 406 has no quests (it is a digest inside war 407) — this is normal.
- Some event banners do not exist on Atlas Academy (HTTP 404); those rows
  show a name plate instead of a banner image.

## Data and attribution

- All story data, scripts, images and audio come from
  [Atlas Academy](https://atlasacademy.io/) (`api.atlasacademy.io`,
  `static.atlasacademy.io`).
- Fate/Grand Order, its story, characters and assets are © Aniplex,
  Delightworks, Lasengle and TYPE-MOON. This is an unofficial fan project,
  not affiliated with or endorsed by any of them, and not for commercial use.
- The reader itself builds on
  [Fate-Grand-Reader](https://github.com/Quessian-Phaedrus-Sternabite/Fate-Grand-Reader)
  (`pr16` branch) and the effects work in PR #16 by
  [bugbugbugdebug](https://github.com/bugbugbugdebug).
