#!/usr/bin/env python3
"""Prepare a slim distribution build of the FGO Ren'Py reader.

The fat worktree ships a fully pre-seeded cache (game/cache/NA + JP,
~330 MB: every war's scripts, war details and downloaded-war assets).
A slim build ships only what the game needs before the player downloads
anything themselves:

  KEPT (data, not cache -- never deleted):
    game/texts_en_all.json, game/texts_jp_only.json, game/jp_wars.json
      (source texts for the translation map + the JP war list)
    game/texts_en.json, game/texts_ru_fuyuki.json
      (Fuyuki EN text + the old-RU source the map also keys on)
    game/translations/*.json  (all 96 RU files; the player never
      re-downloads these -- translations stay built in)
    game/fonts, game/assets, game/gui, *.rpy, config.json

  REBUILT (downloaded fresh from Atlas Academy):
    game/cache/<region>/atlas_academy/json/<sha256(url)>.json
      the two war-list exports (export/NA/nice_war.json,
      export/JP/nice_war.json). REQUIRED: without them the war list is
      empty in offline mode (get_war_list reads the cache only).
    game/cache/<region>/atlas_academy/asset/<sha256(url)>.<ext>
      one banner per displayed war (story/part rows + first run of each
      event group), exactly the set vn_download_banners() fetches, so
      the war list shows banner art offline.

  WIPED:
    everything else under game/cache/<region>/atlas_academy/{json,text,asset}
    (war scripts, war details, downloaded-war images/audio). The player
    downloads a war on demand in-game; the download badge / "Delete war
    (X MB)" button is the source of truth for what is downloaded.

  RESET (so the download UI does not lie after the wipe):
    game/war_downloads.json -> {} (the manifest said war 100 was
    downloaded; its assets are gone, so it must read as not downloaded).

SAFETY:
  * --dry-run prints everything it would do and changes nothing.
  * A real run needs --yes; without it (and without --dry-run) the
    script refuses to delete anything.
  * Deletion is confined to game/cache/<region>/atlas_academy/{json,text,asset}.
    Nothing outside game/cache/ is deleted. game/translations/
    texts_100_ru.json and texts_101_ru.json (the user's own files) are
    never copied, overwritten or deleted.
  * No .rpy file is modified. No Telegram, no upload.

USAGE:
  python3 tools/prepare_slim_build.py --dry-run
  python3 tools/prepare_slim_build.py --yes
  python3 tools/prepare_slim_build.py --game-dir /path/to/game --yes
  python3 tools/prepare_slim_build.py --game-dir /path/to/game --ru-src /path/to/ru --yes

EXIT CODE: 0 when every essential step succeeded, 1 when any did not
(export download failed, offline verification failed, ...). The report
is printed either way.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.parse

PROTECTED_RU = {"texts_100_ru.json", "texts_101_ru.json"}
CACHE_SUBDIRS = ("json", "text", "asset")
REGIONS = ("NA", "JP")

# --- translation-map spot check: the exact normalisation vn_engine.rpy
# applies (message 467). The map key comes from the export source text,
# the lookup key from the displayed text (parser already substituted
# [%1] -> the Master name). Both must strip to the same string.
_VN_TAG_RE = re.compile(r"\[[0-9a-fA-F]{6}\]|\[-\]")
_VN_COLOR_RE = re.compile(r"\{color=#[0-9a-fA-F]{6}\}|\{/color\}")
_VN_DASH_LINE_RE = re.compile(r"(^|\n)[―—–\-]+")


def _vn_strip_tags(s, player_name, gender_index=1):
    s = s or ""
    s = _VN_COLOR_RE.sub("", s)
    s = _VN_TAG_RE.sub("", s)
    s = s.replace("―", "")
    s = _VN_DASH_LINE_RE.sub(lambda mm: mm.group(1), s)
    # [%N] (Master name) and [&a:b] (gender) are substituted by the parser
    # in the displayed text but stay literal in the map key.
    s = re.sub(r"\[%\d+\]", "", s)
    def _gender(mm):
        opts = mm.group(1).split(":")
        return opts[min(gender_index, len(opts) - 1)]
    s = re.sub(r"\[&([^]]+)\]", _gender, s)
    if player_name and len(player_name) >= 2:
        s = s.replace(player_name, "")
    return s.strip()


def fmt_bytes(n):
    if n < 0:
        return "-" + fmt_bytes(-n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%d %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0
    return "%d B" % n


def dir_size(path):
    # A single file (e.g. texts_en_all.json) has no directory to walk.
    if os.path.isfile(path):
        try:
            return os.path.getsize(path), 1
        except OSError:
            return 0, 0
    total = 0
    count = 0
    if not os.path.exists(path):
        return 0, 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
                count += 1
            except OSError:
                pass
    return total, count


def report_sizes(game_dir, label):
    parts = [
        ("game/", game_dir),
        ("game/cache/", os.path.join(game_dir, "cache")),
        ("game/cache/NA/", os.path.join(game_dir, "cache", "NA")),
        ("game/cache/JP/", os.path.join(game_dir, "cache", "JP")),
        ("game/translations/", os.path.join(game_dir, "translations")),
        ("game/texts_en_all.json", os.path.join(game_dir, "texts_en_all.json")),
        ("game/texts_jp_only.json", os.path.join(game_dir, "texts_jp_only.json")),
        ("game/jp_wars.json", os.path.join(game_dir, "jp_wars.json")),
        ("game/fonts/", os.path.join(game_dir, "fonts")),
        ("game/assets/", os.path.join(game_dir, "assets")),
        ("game/gui/", os.path.join(game_dir, "gui")),
    ]
    print("== sizes: %s ==" % label)
    out = {}
    for name, path in parts:
        size, count = dir_size(path)
        out[name] = size
        print("  %-28s %10s  (%d files)" % (name, fmt_bytes(size), count))
    return out


def game_dir_looks_right(game_dir):
    for needed in ("config.json", "atlas_api.py", "cache.py", "vn_flow.rpy",
                   "texts_en_all.json", "texts_jp_only.json", "jp_wars.json"):
        if not os.path.isfile(os.path.join(game_dir, needed)):
            return False, needed
    return True, ""


# --- cache wipe -----------------------------------------------------------

def wipe_cache(game_dir, dry_run):
    """Delete every file under cache/<region>/atlas_academy/{json,text,asset}.

    Returns (files_removed, bytes_removed). Directories are kept (recreated
    empty), so a later CacheManager.save_* never fails on a missing dir.
    """
    cache_root = os.path.realpath(os.path.join(game_dir, "cache"))
    removed_files = 0
    removed_bytes = 0
    for region in REGIONS:
        for sub in CACHE_SUBDIRS:
            d = os.path.join(game_dir, "cache", region, "atlas_academy", sub)
            # Safety: never delete outside game/cache/.
            if os.path.realpath(d) != d or not os.path.realpath(d).startswith(cache_root + os.sep):
                raise RuntimeError("unsafe cache path: %s" % d)
            if not os.path.isdir(d):
                continue
            for name in os.listdir(d):
                p = os.path.join(d, name)
                if not os.path.isfile(p):
                    continue
                size = os.path.getsize(p)
                removed_files += 1
                removed_bytes += size
                if not dry_run:
                    os.remove(p)
            if not dry_run:
                os.makedirs(d, exist_ok=True)
    return removed_files, removed_bytes


# --- translations ---------------------------------------------------------

def sync_translations(game_dir, ru_src, dry_run):
    """Copy RU files missing from game/translations/.

    Never touches texts_100_ru.json / texts_101_ru.json (the user's own
    files, canonical). Never overwrites a file that is already present.
    Returns (copied, already_present, protected_skipped, missing_in_src).
    """
    trans_dir = os.path.join(game_dir, "translations")
    if not os.path.isdir(ru_src):
        # The RU source lives on the author's machine; on the user's PC it
        # usually does not exist, while the translations already ship inside
        # game/translations/ (the full project archive). Nothing to copy
        # then -- warn and continue, do not fail the run. Only a genuinely
        # empty translations folder is an error.
        present = []
        if os.path.isdir(trans_dir):
            present = [n for n in sorted(os.listdir(trans_dir))
                       if n.lower().endswith(".json")]
        if present:
            print("  NOTE: RU source dir not found: %s" % ru_src)
            print("  game/translations/ already has %d file(s) -- nothing to copy."
                  % len(present))
            return [], present, []
        raise RuntimeError("RU source dir not found: %s (and game/translations/ is empty)"
                           % ru_src)
    if not dry_run:
        os.makedirs(trans_dir, exist_ok=True)
    copied, present, protected = [], [], []
    for name in sorted(os.listdir(ru_src)):
        if not name.lower().endswith(".json"):
            continue
        if name in PROTECTED_RU:
            protected.append(name)
            continue
        dst = os.path.join(trans_dir, name)
        if os.path.exists(dst):
            present.append(name)
            continue
        src = os.path.join(ru_src, name)
        copied.append(name)
        if not dry_run:
            shutil.copyfile(src, dst)
    return copied, present, protected


# --- war-list exports + banners (mirror vn_flow.rpy) ----------------------

def vn_war_has_scripts(war):
    """Mirror vn_flow.rpy vn_war_has_scripts (same docstring logic)."""
    opening = war.get("script") or ""
    if opening and war.get("scriptId") != "NONE" and not opening.endswith("/NONE.txt"):
        return True
    for spot in war.get("spots") or []:
        for quest in spot.get("quests") or []:
            for pg in quest.get("phaseScripts") or []:
                for s in pg.get("scripts") or []:
                    url = s.get("script") or ""
                    if url and not url.endswith("/NONE.txt"):
                        return True
    return False


def vn_war_is_displayed(war_id):
    """Mirror vn_flow.rpy vn_war_is_displayed."""
    war_id = war_id or 0
    return (war_id // 1000 >= 11 and war_id % 1000 == 0) or (1 <= war_id // 100 <= 5)


def build_rows(na_list, jp_wars):
    """Merge NA export + JP wars into war-list rows, then mark event rows.

    Mirrors war_list_refresh (merge + OC4 stub replacement) and
    vn_mark_event_rows (event rank + bannerUrls fallback chain).
    Returns (rows, jp_ids, event_groups).
    """
    from atlas_api import AtlasAPI
    jp_ids = {int(w.get("id", 0)) for w in jp_wars}
    merged = list(na_list or [])
    existing = {w.get("id"): i for i, w in enumerate(merged)}
    for w in jp_wars:
        wid = w.get("id")
        if wid not in existing:
            merged.append(w)
        elif vn_war_has_scripts(w) and not vn_war_has_scripts(merged[existing[wid]]):
            # NA lists the war as an empty stub (not released on global yet,
            # e.g. OC4 war 405) while JP has the real content: prefer JP.
            merged[existing[wid]] = w
    rows = {}
    for w in merged:
        rows[w.get("id")] = {
            "id": w.get("id"),
            "name": w.get("name", ""),
            "longName": w.get("longName", ""),
            "scriptId": w.get("scriptId", ""),
            "script": w.get("script", ""),
            "bannerUrl": w.get("banner") or "",
            "bannerUrls": None,
            "event": None,
        }
    groups = AtlasAPI.group_event_reruns(merged)
    rank = 0
    for runs in groups:
        row = rows.get(runs[0].get("id"))
        if row is None:
            continue
        rank += 1
        row["event"] = rank
        row["eventName"] = (runs[0].get("eventName") or "").strip()
        urls = []
        for war in runs:
            url = war.get("banner") or ""
            if url and url not in urls:
                urls.append(url)
        row["bannerUrls"] = urls
    return list(rows.values()), jp_ids, groups


def download_banners(game_dir, rows, jp_ids, apis, dry_run):
    """Fetch one banner per displayed/event row, mirroring vn_download_banners.

    In order, stopping at the first URL that exists: a rerun's banner is
    only fetched when the first run's 404s. A URL that 404s is logged and
    skipped; it never fails the run. A transient network error (the
    static host closes the connection -- the same flakiness _request_bytes
    documents for large downloads) is retried a few times before the URL
    is given up on: without a retry, a quarter of the rows end up
    bannerless on a flaky run.
    Returns a dict of counts + the list of banner URLs that resolved.
    """
    counts = {"rows": 0, "fetched": 0, "already_cached": 0,
              "no_banner_url": 0, "failed_all_urls": 0, "bytes": 0,
              "retries": 0}
    resolved = []
    failed_urls = []
    for row in rows:
        wid = row.get("id") or 0
        if not (vn_war_is_displayed(wid) or row.get("event")):
            continue
        counts["rows"] += 1
        urls = row.get("bannerUrls") or ([row.get("bannerUrl")] if row.get("bannerUrl") else [])
        if not urls:
            counts["no_banner_url"] += 1
            continue
        api = apis["JP"] if wid in jp_ids else apis["NA"]
        done = False
        for url in urls:
            if dry_run:
                # Do not touch the network in a dry run; the first URL is
                # what a real run would attempt.
                resolved.append(url)
                done = True
                break
            if api.cache.get_asset_path(url):
                counts["already_cached"] += 1
                resolved.append(url)
                done = True
                break
            # Try the URL; retry transient errors, but a 404 is final
            # for this URL (move on to the next fallback immediately).
            path = None
            for attempt in range(3):
                path = api.get_banner_path(url)
                if path:
                    break
                if "HTTP 404" in (api.last_error or ""):
                    break
                counts["retries"] += 1
                if attempt < 2:
                    time.sleep(1.0)
            if path:
                counts["fetched"] += 1
                resolved.append(url)
                try:
                    counts["bytes"] += os.path.getsize(
                        os.path.join(api.cache.game_dir, path))
                except OSError:
                    pass
                done = True
                break
            failed_urls.append((wid, url, api.last_error or "fetch failed"))
        if not done:
            counts["failed_all_urls"] += 1
    return counts, resolved, failed_urls


# --- war_downloads.json reset ---------------------------------------------

def reset_war_downloads(game_dir, dry_run):
    """Reset the download manifest so the UI does not lie after the wipe.

    vn_war_downloaded() reads war_downloads.json; a war marked downloaded
    whose assets were wiped would show "Delete war (X MB)" and fail to
    play. Returns the previous entries (war id -> {downloaded, bytes}).
    """
    path = os.path.join(game_dir, "war_downloads.json")
    old = {}
    try:
        with open(path, "r", encoding="utf-8") as fp:
            old = json.load(fp) or {}
    except Exception:
        old = {}
    if not dry_run:
        with open(path, "w", encoding="utf-8") as fp:
            json.dump({}, fp, ensure_ascii=False, indent=2)
    return old


# --- verification ---------------------------------------------------------

def verify(game_dir, banner_urls, dry_run=False, ru_src=None):
    """Verify the slim build the way the game will use it (offline).

    (a) fresh AtlasAPI instances (offline from config.json) load both war
        lists from the cache; (b) a sample of banner URLs resolves via
        cache.get_asset_path with no network; (c) the translation map
        builds -- spot-check war 102 L1 (plain line) and L960 ([%1] line).
    In a dry run nothing was downloaded or copied yet, so (b) and (c)
    are skipped (the banner URLs are not cached and the RU files are not
    in game/translations/ yet) and only (a) is checked against the
    current cache. Returns a dict of results.
    """
    import atlas_api as _api_mod
    results = {}
    # (a) offline war lists (fresh instances, offline=True from config).
    for region in REGIONS:
        api = _api_mod.AtlasAPI(region)
        data = api.get_war_list()
        results["war_list_" + region] = len(data) if data else None
        results["war_list_" + region + "_error"] = api.last_error or ""
    if dry_run:
        results["banner_sample_checked"] = 0
        results["banner_sample_resolved"] = 0
        results["skipped_dry_run"] = True
        return results
    # (b) banner sample resolves offline (no network: get_asset_path only).
    sample = banner_urls[:10]
    na_cache = _api_mod.AtlasAPI("NA").cache
    jp_cache = _api_mod.AtlasAPI("JP").cache
    ok = 0
    for url in sample:
        if na_cache.get_asset_path(url) or jp_cache.get_asset_path(url):
            ok += 1
    results["banner_sample_checked"] = len(sample)
    results["banner_sample_resolved"] = ok
    # (c) translation map spot-check (faithful _vn_strip_tags, message 467).
    try:
        with open(os.path.join(game_dir, "config.json"), encoding="utf-8") as fp:
            _cfg = json.load(fp) or {}
            player_name = _cfg.get("masterName") or "Fujimaru"
            try:
                gender_index = 1 if int(_cfg.get("masterGender") or 0) else 0
            except Exception:
                gender_index = 1
    except Exception:
        player_name = "Fujimaru"
        gender_index = 1
    ru_dir = os.path.join(game_dir, "translations")
    ru_files = sorted(n for n in os.listdir(ru_dir) if n.lower().endswith(".json")) \
        if os.path.isdir(ru_dir) else []
    results["ru_files_in_game"] = len(ru_files)
    results["ru_405_present"] = "texts_405_ru.json" in ru_files
    results["ru_407_present"] = "texts_407_ru.json" in ru_files
    try:
        with open(os.path.join(game_dir, "texts_en_all.json"), encoding="utf-8") as fp:
            en_all = json.load(fp)
        with open(os.path.join(ru_dir, "texts_102_ru.json"), encoding="utf-8") as fp:
            ru102_data = json.load(fp)
        # RU files are {warId: {L-id: RU}} (nested); tolerate a flat {L-id: RU} file.
        if isinstance(ru102_data, dict) and isinstance(ru102_data.get("102"), dict):
            ru102 = ru102_data["102"]
        else:
            ru102 = ru102_data if isinstance(ru102_data, dict) else {}
    except Exception as exc:
        results["translation_check_error"] = str(exc)
        return results
    # Map key from the export source; lookup key from the displayed text
    # (parser substitutes [%1] -> the Master name before lookup).
    def lookup(en_text):
        displayed = en_text.replace("[%1]", player_name)
        return _vn_strip_tags(displayed, player_name, gender_index)
    l1_en = (en_all.get("102") or {}).get("L1", "")
    l1_ok = (_vn_strip_tags(l1_en, player_name, gender_index) == lookup(l1_en)
             and ru102.get("L1") == "Кюуу! Кяу!")
    results["spot_L1_plain_line"] = bool(l1_ok)
    l960_en = (en_all.get("102") or {}).get("L960", "")
    l960_ru = ru102.get("L960")
    map_key = _vn_strip_tags(l960_en, player_name, gender_index)
    lookup_key = lookup(l960_en)
    results["spot_L960_map_key"] = map_key
    results["spot_L960_lookup_key"] = lookup_key
    results["spot_L960_keys_match"] = (map_key == lookup_key)
    results["spot_L960_ru_present"] = bool(l960_ru)
    return results


# --- main -----------------------------------------------------------------

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    default_game = os.path.join(os.path.dirname(here), "game")
    default_ru = os.path.expanduser("~/workspace/translation_full/ru")
    ap = argparse.ArgumentParser(
        description="Prepare a slim distribution build of the FGO reader.")
    ap.add_argument("--game-dir", default=default_game,
                    help="game/ directory (default: %(default)s)")
    ap.add_argument("--ru-src", default=default_ru,
                    help="directory with the RU translation files (default: %(default)s)")
    ap.add_argument("--dry-run", action="store_true",
                    help="print what would be done, change nothing")
    ap.add_argument("--yes", action="store_true",
                    help="actually perform the clean + downloads")
    ap.add_argument("--banners-only", action="store_true",
                    help="only (re)fetch banners from the cached war-list exports; "
                         "skips the cache wipe, translation sync, export download "
                         "and war_downloads reset (use after a flaky run left rows "
                         "bannerless, or to top up banners without re-downloading "
                         "the exports)")
    args = ap.parse_args()

    game_dir = os.path.abspath(args.game_dir)
    ru_src = os.path.abspath(os.path.expanduser(args.ru_src))
    dry_run = args.dry_run
    banners_only = args.banners_only
    if not dry_run and not args.yes:
        print("Refusing to delete anything without --yes (or --dry-run).")
        print("Run with --dry-run to preview, --yes to do it.")
        return 2
    ok, missing = game_dir_looks_right(game_dir)
    if not ok:
        print("ERROR: %s does not look like the reader's game/ (missing %s)."
              % (game_dir, missing))
        return 2

    print("Slim build: %s" % game_dir)
    print("RU source:  %s" % ru_src)
    if banners_only:
        print("Mode:       BANNERS ONLY (no wipe, no export download)")
    else:
        print("Mode:       %s" % ("DRY RUN (no changes)" if dry_run else "REAL RUN"))
    print()
    before = report_sizes(game_dir, "BEFORE")
    print()

    errors = []

    # 1. Wipe the pre-seeded cache.
    if banners_only:
        print("== 1. wipe cache ==\n  skipped (--banners-only)\n")
        n_files, n_bytes = 0, 0
    else:
        print("== 1. wipe cache ==")
        try:
            n_files, n_bytes = wipe_cache(game_dir, dry_run)
            print("  %s %d files, %s under cache/<NA|JP>/atlas_academy/{json,text,asset}"
                  % ("would delete" if dry_run else "deleted", n_files, fmt_bytes(n_bytes)))
        except Exception as exc:
            print("  ERROR wiping cache: %s" % exc)
            errors.append("wipe-cache")
            n_files, n_bytes = 0, 0
        print()

    # 2. Translations stay built in.
    if banners_only:
        print("== 2. translations (kept built in) ==\n  skipped (--banners-only)\n")
        copied, present, protected = [], [], []
    else:
        print("== 2. translations (kept built in) ==")
        try:
            copied, present, protected = sync_translations(game_dir, ru_src, dry_run)
            print("  %s %d file(s) from %s" % ("would copy" if dry_run else "copied",
                                                len(copied), ru_src))
            for name in copied[:10]:
                print("    + %s" % name)
            if len(copied) > 10:
                print("    ... and %d more" % (len(copied) - 10))
            print("  already present: %d file(s); protected (never touched): %s"
                  % (len(present), ", ".join(protected) or "none"))
        except Exception as exc:
            print("  ERROR syncing translations: %s" % exc)
            errors.append("translations")
            copied, present, protected = [], [], []
        print()

    # 3-4. War-list exports + banners (needs the project's own AtlasAPI).
    sys.path.insert(0, game_dir)
    try:
        import atlas_api
    except Exception as exc:
        print("ERROR: cannot import atlas_api from %s: %s" % (game_dir, exc))
        return 2

    print("== 3. war-list exports (required for the offline war list) ==")
    apis = {}
    war_lists = {}
    for region in REGIONS:
        api = atlas_api.AtlasAPI(region)
        api.offline = False  # config.json says offline; this is a build tool.
        apis[region] = api
        if banners_only:
            # No download: read the exports already cached by a previous run.
            data = atlas_api.AtlasAPI(region).get_war_list()
            if not data:
                print("  %s: exports are NOT cached -- run a full build first "
                      "(--banners-only needs the cached war lists)" % region)
                errors.append("export-" + region + "-not-cached")
                war_lists[region] = None
                continue
            print("  %s: %d wars (from cache)" % (region, len(data)))
            war_lists[region] = data
            continue
        if dry_run:
            print("  %s: would download export/%s/nice_war.json" % (region, region))
            continue
        data = api.get_war_list(force_refresh=True)
        if not data:
            print("  %s: FAILED to download export: %s" % (region, api.last_error))
            errors.append("export-" + region)
            war_lists[region] = None
            continue
        url = api._build_url(api.EXPORT_WAR_LIST_PATH)
        cache_path = api.cache._file_path(url, api.cache.json_dir, ".json")
        size = os.path.getsize(cache_path) if os.path.exists(cache_path) else 0
        print("  %s: %d wars, cached at %s (%s)"
              % (region, len(data), os.path.relpath(cache_path, game_dir), fmt_bytes(size)))
        war_lists[region] = data
    print()

    print("== 4. banners (story + event rows) ==")
    jp_wars = []
    try:
        with open(os.path.join(game_dir, "jp_wars.json"), encoding="utf-8") as fp:
            jp_wars = json.load(fp) or []
    except Exception as exc:
        print("  WARNING: cannot read jp_wars.json: %s (JP banners may be missed)" % exc)
    banner_counts = {"rows": 0, "fetched": 0, "already_cached": 0,
                     "no_banner_url": 0, "failed_all_urls": 0, "bytes": 0}
    banner_urls = []
    failed_urls = []
    try:
        if dry_run:
            # Build rows from whatever exports are currently cached (no
            # download) just to count the banner set.
            lists = {}
            for region in REGIONS:
                off = atlas_api.AtlasAPI(region)  # offline=True from config
                lists[region] = off.get_war_list()
            if not lists.get("NA"):
                print("  (exports are not cached, so the banner set cannot be "
                      "counted in a dry run -- it will be built after step 3)")
            else:
                rows, _jp_ids, _groups = build_rows(lists["NA"], jp_wars)
                banner_counts, banner_urls, failed_urls = download_banners(
                    game_dir, rows, _jp_ids, apis, dry_run=True)
                print("  rows needing a banner: %d (first URL each would be fetched)"
                      % banner_counts["rows"])
                print("  rows with no banner URL: %d" % banner_counts["no_banner_url"])
        else:
            if war_lists.get("NA") is None:
                print("  SKIPPED: NA war list failed to download, cannot build rows.")
                errors.append("banners-no-list")
            else:
                rows, jp_ids, _groups = build_rows(war_lists["NA"], jp_wars)
                banner_counts, banner_urls, failed_urls = download_banners(
                    game_dir, rows, jp_ids, apis, dry_run=False)
                print("  rows needing a banner: %d" % banner_counts["rows"])
                print("  fetched: %d (%s), already cached: %d, transient retries: %d"
                      % (banner_counts["fetched"], fmt_bytes(banner_counts["bytes"]),
                         banner_counts["already_cached"], banner_counts.get("retries", 0)))
                print("  rows with no banner URL: %d; rows whose URLs all failed: %d"
                      % (banner_counts["no_banner_url"], banner_counts["failed_all_urls"]))
                for wid, url, err in failed_urls[:10]:
                    print("    404/fail war %s: %s (%s)" % (wid, url, err))
                if len(failed_urls) > 10:
                    print("    ... and %d more failed URLs" % (len(failed_urls) - 10))
    except Exception as exc:
        print("  ERROR downloading banners: %s" % exc)
        errors.append("banners")
    print()

    # 5. Reset the download manifest so the UI does not lie.
    if banners_only:
        print("== 5. reset war_downloads.json ==\n  skipped (--banners-only)\n")
    else:
        print("== 5. reset war_downloads.json ==")
        try:
            old = reset_war_downloads(game_dir, dry_run)
            if old:
                print("  %s %d entr(ies): %s"
                      % ("would clear" if dry_run else "cleared", len(old),
                         ", ".join("%s (%s, %s)" % (wid, ("downloaded" if v.get("downloaded") else "not downloaded"),
                                                    fmt_bytes(v.get("bytes") or 0))
                                    for wid, v in old.items())))
            else:
                print("  already empty.")
            print("  (wars will show as not downloaded; the player downloads on demand)")
        except Exception as exc:
            print("  ERROR resetting war_downloads.json: %s" % exc)
            errors.append("war-downloads")
        print()

    # 6. Verification.
    print("== 6. verification %s ==" % ("(current state -- dry run, nothing was changed)"
                                        if dry_run else "(offline, as the player will see it)"))
    results = {}
    try:
        results = verify(game_dir, banner_urls, dry_run=dry_run, ru_src=ru_src)
        for region in REGIONS:
            n = results.get("war_list_" + region)
            if n:
                print("  war list %s loads offline: %d wars" % (region, n))
            else:
                print("  war list %s FAILED offline: %s"
                      % (region, results.get("war_list_" + region + "_error") or "empty"))
                errors.append("verify-war-list-" + region)
        if results.get("skipped_dry_run"):
            print("  banner sample + translation spot-check: SKIPPED in dry run")
            print("    (nothing was downloaded or copied yet; a real run verifies them)")
        else:
            print("  banner sample: %d/%d resolved from cache (no network)"
                  % (results.get("banner_sample_resolved", 0),
                     results.get("banner_sample_checked", 0)))
            if results.get("banner_sample_checked") and \
                    results.get("banner_sample_resolved") != results.get("banner_sample_checked"):
                errors.append("verify-banners")
            print("  RU files in game/translations/: %d (405: %s, 407: %s)"
                  % (results.get("ru_files_in_game", 0),
                     "yes" if results.get("ru_405_present") else "NOT YET (translation in progress)",
                     "yes" if results.get("ru_407_present") else "NOT YET (translation in progress)"))
            if results.get("translation_check_error"):
                print("  translation spot-check ERROR: %s" % results["translation_check_error"])
                errors.append("verify-translation")
            else:
                print("  spot-check war 102 L1 (plain line): %s"
                      % ("OK -- RU found" if results.get("spot_L1_plain_line") else "FAILED"))
                if not results.get("spot_L1_plain_line"):
                    errors.append("verify-translation-L1")
                print("  spot-check war 102 L960 ([%%1] line): map key %s lookup key"
                      % ("== " if results.get("spot_L960_keys_match") else "!= "))
                print("    map key:    %r" % results.get("spot_L960_map_key"))
                print("    lookup key: %r" % results.get("spot_L960_lookup_key"))
                print("    RU text present in texts_102_ru.json: %s"
                      % ("yes" if results.get("spot_L960_ru_present") else "no"))
                if not results.get("spot_L960_keys_match"):
                    print("    NOTE: the [%1] lookup mismatch means vn_engine.rpy's")
                    print("    _vn_strip_tags and this script's copy disagree -- make")
                    print("    sure the game has the message 467 fix (strip [%N] and")
                    print("    substitute [&a:b] by gender in _vn_strip_tags). The")
                    print("    translation files themselves are present and intact.")
    except Exception as exc:
        print("  verification ERROR: %s" % exc)
        errors.append("verify")
    print()

    after = report_sizes(game_dir, "AFTER")
    print()
    print("== summary ==")
    _saved = before.get("game/", 0) - after.get("game/", 0)
    print("  game/ before: %s -> after: %s (%s %s)"
          % (fmt_bytes(before.get("game/", 0)), fmt_bytes(after.get("game/", 0)),
             "saved" if _saved >= 0 else "grew by", fmt_bytes(abs(_saved))))
    print("  cache wiped: %d files, %s" % (n_files, fmt_bytes(n_bytes)))
    print("  translations copied: %d" % len(copied))
    print("  banners: %d fetched, %d already cached, %d rows without a banner URL, "
          "%d rows failed all URLs (%d transient retries)"
          % (banner_counts["fetched"], banner_counts["already_cached"],
             banner_counts["no_banner_url"], banner_counts["failed_all_urls"],
             banner_counts.get("retries", 0)))
    if errors:
        print("  ERRORS: %s" % ", ".join(errors))
        print("  RESULT: FAILED (see above)")
        return 1
    print("  RESULT: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
