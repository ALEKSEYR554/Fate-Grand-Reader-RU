# Per-war download / delete (offline storage management).
#
# The full game is far too large to cache whole (204 wars, ~6000 scripts plus
# gigabytes of images), so each war is downloaded on demand from the chapter
# screen and deleted again to save space. The manifest game/war_downloads.json
# records, per war, the game-relative paths of the files that war needs
# (script texts, backgrounds, chara figures, svtScript, BGM, script images,
# sound effects). Deleting a war removes only the files no other downloaded
# war uses, so shared backgrounds / characters / BGM survive. War 100 (Fuyuki)
# is built in and cannot be deleted: its cache holds the RU translation,
# which cannot be re-downloaded.
#
# Downloads run in parallel inside one war (6 workers for scripts, then 6
# for assets; request starts stay rate-limited to ~5/second so Atlas does
# not truncate connections) and the whole main story can be queued at once
# ("Download story"): the batch runs on its own worker thread, one war at a
# time, so hiding the progress screen never stalls it.
#
# The war detail JSON and the global war list are never recorded: they are
# tiny and keep a deleted war selectable (with its chapters listed) so it can
# be downloaded again.

default vn_dl_war_id = 0
default vn_dl_stage = ""
default vn_dl_done = 0
default vn_dl_total = 0
default vn_dl_error = ""
default vn_dl_finished = True
default vn_dl_ok = False
default vn_dl_notified = False
# Web only: the war the web_download_war label is downloading (set by the
# Download button before jumping there).
default vn_web_dl_war_id = 0
# Story batch ("Download story"): how many story wars, how many done,
# and whether the running download is a batch (vs a single war).
default vn_dl_queue_total = 0
default vn_dl_queue_done = 0
default vn_dl_is_story = False
default vn_dl_cancelled = False

init -10 python:
    import json as _wd_json
    import os as _wd_os
    import re as _wd_re
    import time as _wd_time
    import threading as _wd_threading
    from concurrent.futures import ThreadPoolExecutor as _WD_Pool
    from concurrent.futures import as_completed as _WD_completed
    from pathlib import Path as _wd_Path

    # Ren'Py's store replaces the builtin dict/list with RevertableDict /
    # RevertableList (rollback support), and a plain dict from json.load is
    # NOT an instance of RevertableDict -- so isinstance(data, dict) is False
    # for JSON data in .rpy code. Use the real builtin types for such checks.
    import builtins as _wd_builtins
    _WD_DICT = _wd_builtins.dict
    _WD_LIST = _wd_builtins.list

    import fgo_parser as _wd_fgo_parser

    _WD_SE_TAG_RE = _wd_re.compile(r"\[(se|cueSe)\s+([^\]]+)\]")

    # Parallel fetches per war (scripts + assets). The Atlas static host
    # truncates connections when hammered, so request *starts* stay
    # rate-limited (see _wd_throttle); the win is overlapping the downloads.
    # Android: 4 workers. One at a time was too slow (a Lostbelt took hours:
    # each asset pays a full TLS handshake + Atlas' truncation/resume, and
    # sequential means that latency is paid in full for every file). 4 is
    # far below the 12 that made Atlas drop connections and skip files, and
    # the 40-attempt retry in _request_bytes still stands -- a file is only
    # skipped after 40 consecutive failures, so no-skip is kept.
    _WD_WORKERS = 4 if ("ANDROID_PRIVATE" in _wd_os.environ
                        or "ANDROID_ARGUMENT" in _wd_os.environ) else 6

    # The full main story, by war id (Singularities, Pseudo-Singularities,
    # Lostbelts, Ordeal Call). War 100 is built in; 200/205-210 and 401/405
    # are empty (0 lines) and are not listed.
    _WD_STORY_WARS = [101, 102, 103, 104, 105, 106, 107, 108,
                      201, 202, 203, 204,
                      300, 301, 302, 303, 304, 305, 306, 307, 308, 309, 310, 311,
                      400, 402, 403, 404]
    # Running story batch state (worker thread only; the screen reads the
    # vn_dl_queue_* store vars for display). The queue itself is a plain
    # module list, not a store var, so the worker can read it without
    # touching Ren'Py's rollback-tracked RevertableList.
    _WD_STORY_QUEUE = []
    _WD_STORY_FAILED = []
    _WD_STORY_API = None

    # ------------------------------------------------------------------
    # Manifest
    # ------------------------------------------------------------------

    def vn_war_downloads_path():
        return _wd_os.path.join(renpy.config.gamedir, "war_downloads.json")

    def vn_load_war_downloads():
        try:
            with open(vn_war_downloads_path(), "r", encoding="utf-8") as fp:
                data = _wd_json.load(fp)
            return data if isinstance(data, _WD_DICT) else {}
        except Exception:
            return {}

    def vn_save_war_downloads(manifest):
        try:
            with open(vn_war_downloads_path(), "w", encoding="utf-8") as fp:
                _wd_json.dump(manifest, fp, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def vn_war_downloaded(war_id):
        entry = vn_load_war_downloads().get(str(war_id))
        return bool(entry and entry.get("downloaded"))

    def vn_war_download_bytes(war_id):
        entry = vn_load_war_downloads().get(str(war_id)) or {}
        try:
            return int(entry.get("bytes") or 0)
        except Exception:
            return 0

    def vn_format_mb(num_bytes):
        try:
            mb = float(num_bytes) / (1024.0 * 1024.0)
        except Exception:
            mb = 0.0
        if mb >= 100:
            return "%d MB" % int(round(mb))
        return "%.1f MB" % mb

    # ------------------------------------------------------------------
    # Asset collection from parsed script nodes
    # ------------------------------------------------------------------

    def _wd_collect_from_nodes(nodes, assets):
        for node in nodes or []:
            ntype = node.get("type")
            if ntype == "scene":
                if node.get("scene_id"):
                    assets["backgrounds"].add(str(node["scene_id"]))
            elif ntype == "bgm":
                if node.get("name"):
                    assets["bgms"].add(str(node["name"]))
            elif ntype in ("chara_set", "communication_chara", "communication_charaloop"):
                if node.get("chara_id"):
                    assets["charas"].add(str(node["chara_id"]))
            elif ntype == "command":
                name = str(node.get("name") or "").lower()
                args = node.get("args") or []
                if name in ("imageset", "horizontalimageset", "verticalimageset") and len(args) >= 2:
                    assets["images"].add(str(args[1]))
                    if name != "imageset":
                        assets["images"].add(str(args[1]) + "a")
                elif name == "sceneset" and len(args) >= 2:
                    assets["backgrounds"].add(str(args[1]))
                elif (name == "subcamerafilter" and len(args) >= 2
                        and str(args[0]).lower().startswith("mask")
                        and not str(args[1]).startswith("#")):
                    assets["images"].add(str(args[1]))
                elif name in ("pictureframe", "pictureframetop") and args:
                    assets["images"].add(str(args[0]))
            elif ntype == "choice_block":
                for choice in node.get("choices") or []:
                    _wd_collect_from_nodes(choice.get("nodes") or [], assets)

    def _wd_collect_se(raw_text, ses):
        # [se NAME] and [cueSe SHEET NAME]; get_se_path(name, sheet).
        for tag, rest in _WD_SE_TAG_RE.findall(raw_text or ""):
            parts = rest.split()
            if not parts:
                continue
            if tag == "cueSe" and len(parts) >= 2:
                ses.add((parts[1], parts[0]))
            else:
                ses.add((parts[0], None))

    def _wd_rel(path):
        """Game-relative path for a cache file, or None for a bundled file."""
        if not path:
            return None
        rel = str(path).replace("\\", "/")
        return rel if rel.startswith("cache/") or rel.startswith("assets/se/") else None

    def _wd_rel_cache_path(cache, abs_path):
        """Game-relative path for an absolute cache file path."""
        try:
            return str(_wd_Path(abs_path).relative_to(cache.game_dir)).replace("\\", "/")
        except Exception:
            return None

    def _wd_cache_text_path(cache, url):
        return _wd_rel_cache_path(cache, cache._file_path(url, cache.text_dir, ".txt"))

    # ------------------------------------------------------------------
    # Download (worker thread; only file I/O + network, no UI calls)
    # ------------------------------------------------------------------

    # Shared rate limit: at most ~5 request *starts* per second across all
    # threads. The lock makes the check-and-record atomic; a thread whose
    # turn has not come releases the lock and sleeps, so the lock is never
    # held while waiting and the actual downloads overlap freely.
    _WD_RATE_LOCK = _wd_threading.Lock()
    _WD_LAST_CALL = [0.0]
    # 0.05 s between real HTTP requests (~20/sec across the pool). The old
    # 0.2 s throttled _wd_call() -- i.e. per api.* call, not per network
    # request -- so cached files waited 0.2 s for nothing while the 8
    # probes inside get_se_path() went unthrottled. Now the throttle lives
    # in the transport (api._net_throttle, called per real request in
    # _http_get_once), and with Keep-Alive there is no fresh TLS handshake
    # per request, so the server is not hammered at this rate.
    _WD_RATE_INTERVAL = 0.05

    def _wd_throttle():
        while True:
            with _WD_RATE_LOCK:
                now = _wd_time.time()
                wait = _WD_RATE_INTERVAL - (now - _WD_LAST_CALL[0])
                if wait <= 0:
                    _WD_LAST_CALL[0] = now
                    return
            _wd_time.sleep(wait)

    def _wd_call(fn, *args):
        """Call an AtlasAPI fetch, retrying transient network failures (e.g.
        IncompleteRead on ~1 MB figures) up to 2 times with backoff.
        Returns None when it keeps failing; the caller skips that file
        instead of aborting the whole war. Only 2 attempts here on purpose:
        _request_bytes already retries up to 40 times with Range-resume
        inside, so 5 attempts here used to mean up to 5 x 40 = 200 tries
        per file. The rate limit is NOT applied here anymore -- it lives in
        the transport (api._net_throttle), so cache hits are instant and
        every real HTTP request (including the probes inside get_se_path)
        is throttled. Safe to call from any of the pool threads: the
        fetch itself uses only per-call state (each URL maps to its own
        cache file, and the parser is a pure function)."""
        for attempt in range(2):
            try:
                return fn(*args)
            except Exception:
                if attempt == 1:
                    return None
                _wd_time.sleep(1.0)
        return None

    def _wd_fetch_script(api, cache, url):
        """One script (pool task): fetch it, parse it, collect its assets.
        Returns (cache rel path or None, assets dict or None). Never raises
        and never touches the store: the caller (the download worker) merges
        the results and owns all progress updates."""
        try:
            raw = _wd_call(api.get_raw_script, url)
            if raw is None:
                return (None, None)
            assets = {"backgrounds": set(), "charas": set(), "bgms": set(),
                      "images": set(), "ses": set()}
            nodes = _wd_fgo_parser.parse_script_text(raw)
            _wd_collect_from_nodes(nodes, assets)
            _wd_collect_se(raw, assets["ses"])
            return (_wd_cache_text_path(cache, url), assets)
        except Exception:
            return (None, None)

    def _wd_fetch_asset(api, cache, task):
        """One asset (pool task): fetch it, return ([rel paths], done units).
        A chara counts as 2 units (figure + svtScript); everything else 1.
        On the web build chara tasks are never created -- figures load
        per-phase during playback (vn_preload_phase_charas) instead.
        Never raises and never touches the store."""
        kind, ident = task
        units = 2 if kind == "chara" else 1
        try:
            if kind == "banner":
                rel = _wd_rel(_wd_call(api.get_banner_path, ident))
                return ([rel] if rel else [], units)
            if kind == "background":
                rel = _wd_rel(_wd_call(api.get_background_path, ident))
                return ([rel] if rel else [], units)
            if kind == "chara":
                rels = []
                rel = _wd_rel(_wd_call(api.get_character_path, ident))
                if rel:
                    rels.append(rel)
                offsets = _wd_call(api.get_chara_script_offsets, ident)
                if offsets is not None:
                    svt_url = api._build_url("raw/JP/svtScript", {"charaId": str(ident)})
                    rel = _wd_rel_cache_path(cache, cache._file_path(svt_url, cache.json_dir, ".json"))
                    if rel:
                        rels.append(rel)
                return (rels, units)
            if kind == "bgm":
                rel = _wd_rel(_wd_call(api.get_bgm_path, ident))
                return ([rel] if rel else [], units)
            if kind == "image":
                rel = _wd_rel(_wd_call(api.get_script_image_path, ident))
                return ([rel] if rel else [], units)
            if kind == "se":
                se_name, sheet = ident
                rel = _wd_rel(_wd_call(api.get_se_path, se_name, sheet))
                return ([rel] if rel else [], units)
        except Exception:
            pass
        return ([], units)

    def vn_preload_phase_charas(phase_nodes, api, war_id):
        """Download the character figures (and svtScript offsets) this phase
        uses, so they are on disk before the dialogue starts. Called from
        play_war right after the phase script loads, while the "Loading
        phase..." screen is still up. Figures already in the cache are
        skipped (no network). Figures fetched here are added to the war's
        download manifest (when the war is marked downloaded) so "Delete
        war" removes them again. Best-effort: a figure that fails to
        download is left for the on-demand fetch in get_character_path when
        its chara_set node plays (the sprite then pops in late instead of
        aborting the phase). Respects api.offline -- in offline mode nothing
        is fetched and missing figures simply stay hidden.
        """
        if not phase_nodes or api is None:
            return
        assets = {"backgrounds": set(), "charas": set(), "bgms": set(),
                  "images": set(), "ses": set()}
        _wd_collect_from_nodes(phase_nodes, assets)
        charas = sorted(assets["charas"])
        if not charas:
            return
        new_rels = []
        for chara_id in charas:
            try:
                path = api.get_character_path(chara_id)
            except Exception:
                path = None
            try:
                api.get_chara_script_offsets(chara_id)
            except Exception:
                pass
            if not path:
                continue
            rel = _wd_rel(path)
            if not rel:
                continue
            # Only a file actually on disk -- never an APK asset (those are
            # pre-seeded and must not land in the manifest).
            try:
                full = _wd_os.path.join(api.cache.game_dir, rel)
                if _wd_os.path.exists(full):
                    new_rels.append(rel)
            except Exception:
                pass
        if not new_rels:
            return
        # Record the figures in the war's manifest so "Delete war" cleans
        # them up. Only when the war is marked downloaded; a war read
        # without downloading gets no manifest entry.
        try:
            manifest = vn_load_war_downloads()
            entry = manifest.get(str(war_id))
            if entry and entry.get("downloaded"):
                files = set(entry.get("files") or [])
                added_bytes = 0
                changed = False
                for rel in new_rels:
                    if rel in files:
                        continue
                    try:
                        full = _wd_os.path.join(api.cache.game_dir, rel)
                        added_bytes += _wd_os.path.getsize(full)
                    except Exception:
                        pass
                    files.add(rel)
                    changed = True
                if changed:
                    entry["files"] = sorted(files)
                    entry["bytes"] = int(entry.get("bytes") or 0) + added_bytes
                    vn_save_war_downloads(manifest)
        except Exception:
            pass

    def _wd_download_one(war_id, api):
        """Download one war: scripts in parallel, then assets in parallel.
        Returns True/False. Owns the per-war store.vn_dl_* progress vars
        (stage/done/total/error/ok) but NOT vn_dl_finished -- the caller
        sets that when the war (single) or the whole batch (story) is done.
        Only this function (the download worker thread) writes the store;
        the pool tasks only fetch and return data."""
        store = renpy.store
        war_id = int(war_id)
        cache = api.cache
        # Web: renpy.fetch is main-thread only, so the worker pool cannot
        # fetch here. This function runs on the main thread on web (see
        # web_download_war) and fetches sequentially, yielding with
        # renpy.pause(0) between files so the progress screen redraws.
        # PC/Android keep the pool (worker thread).
        is_web = renpy.variant("web")
        # Downloading is a deliberate network operation: lift offline mode
        # for this API object while the download runs, then restore it.
        # Without this, _request_bytes refuses every fetch and the download
        # can only record files that happen to be cached already.
        was_offline = bool(getattr(api, "offline", False))
        api.offline = False
        # Throttle real HTTP requests (not api.* calls): _request_bytes
        # calls this per actual network request inside _http_get_once, so
        # cache hits are instant and the probes inside get_se_path() are
        # throttled too. Restored in the finally below.
        prev_throttle = getattr(api, "_net_throttle", None)
        api._net_throttle = _wd_throttle
        store.vn_dl_war_id = war_id
        store.vn_dl_stage = "scripts"
        store.vn_dl_done = 0
        store.vn_dl_total = 0
        store.vn_dl_error = ""
        store.vn_dl_ok = False
        files = []
        try:
            # The war record from the cached export first (_resolve_war
            # prefers the export, falling back to the detail endpoint):
            # on a flaky mobile link a bare detail fetch can fail and
            # abort the whole download before it starts, while the
            # export is already on disk from the slim build.
            detail = _wd_call(api._resolve_war, war_id)
            if not detail:
                store.vn_dl_error = "War detail not found. Are you online?"
                return False
            # The war's banner art: fetching it makes the downloaded war show
            # its banner on the war list (like built-in Fuyuki) instead of a
            # bare name plate, so downloaded chapters are visible at a glance.
            banner_url = detail.get("banner") or ""
            quests = _wd_call(api.get_reader_quests, detail)
            if quests is None:
                store.vn_dl_error = "Could not list this war's chapters. Are you online?"
                return False
            script_urls = []
            intro = detail.get("script")
            if intro and not str(intro).endswith("/NONE.txt"):
                script_urls.append(intro)
            # phase_scripts is a flat list of {phase, scriptId, script} per quest
            # (get_story_quests builds it from phaseScripts[].scripts[]); the
            # war intro is already its own quest in the list, so no separate
            # intro handling is needed.
            for quest in quests or []:
                for phase in quest.get("phase_scripts") or []:
                    url = phase.get("script")
                    if url and not str(url).endswith("/NONE.txt") and url not in script_urls:
                        script_urls.append(url)

            assets = {"backgrounds": set(), "charas": set(), "bgms": set(),
                      "images": set(), "ses": set()}
            store.vn_dl_total = len(script_urls)
            if is_web:
                # Web: no pool (renpy.fetch is main-thread only). Fetch
                # scripts one by one; renpy.pause(0) lets the progress
                # screen redraw between files.
                for url in script_urls:
                    try:
                        rel, got = _wd_fetch_script(api, cache, url)
                    except Exception:
                        rel, got = None, None
                    if rel:
                        files.append(rel)
                    if got:
                        for key in assets:
                            assets[key].update(got.get(key) or ())
                    store.vn_dl_done += 1
                    renpy.pause(0)
            else:
                # Scripts in parallel: fetch + parse, merging assets as each
                # finishes (as_completed, so the bar moves in completion order).
                with _WD_Pool(max_workers=_WD_WORKERS) as pool:
                    futs = [pool.submit(_wd_fetch_script, api, cache, url) for url in script_urls]
                    for fut in _WD_completed(futs):
                        try:
                            rel, got = fut.result()
                        except Exception:
                            rel, got = None, None
                        if rel:
                            files.append(rel)
                        if got:
                            for key in assets:
                                assets[key].update(got.get(key) or ())
                        store.vn_dl_done += 1

            # Assets in parallel. One task per asset; a chara costs two
            # progress units (figure + svtScript) and the banner one more.
            # On the web build, character figures are NOT downloaded here:
            # they load per-phase during playback (vn_preload_phase_charas),
            # so a web war download no longer pays for figures the reader
            # may never reach. PC/Android keep the old behaviour (all
            # figures up front).
            tasks = []
            if banner_url:
                tasks.append(("banner", banner_url))
            for scene_id in sorted(assets["backgrounds"]):
                tasks.append(("background", scene_id))
            if not renpy.variant("web"):
                for chara_id in sorted(assets["charas"]):
                    tasks.append(("chara", chara_id))
            for bgm_name in sorted(assets["bgms"]):
                tasks.append(("bgm", bgm_name))
            for image_name in sorted(assets["images"]):
                tasks.append(("image", image_name))
            for se_name, sheet in sorted(assets["ses"], key=lambda t: (t[0], t[1] or "")):
                tasks.append(("se", (se_name, sheet)))
            store.vn_dl_stage = "assets"
            store.vn_dl_done = 0
            store.vn_dl_total = sum(2 if kind == "chara" else 1 for kind, _ in tasks)
            if is_web:
                # Web: no pool. Fetch assets one by one on the main thread.
                for kind, ident in tasks:
                    try:
                        rels, units = _wd_fetch_asset(api, cache, (kind, ident))
                    except Exception:
                        rels, units = [], (2 if kind == "chara" else 1)
                    files.extend(r for r in rels if r)
                    store.vn_dl_done += units
                    renpy.pause(0)
            else:
                with _WD_Pool(max_workers=_WD_WORKERS) as pool:
                    futs = {pool.submit(_wd_fetch_asset, api, cache, t): t for t in tasks}
                    for fut in _WD_completed(futs):
                        kind, _ident = futs[fut]
                        try:
                            rels, units = fut.result()
                        except Exception:
                            rels, units = [], (2 if kind == "chara" else 1)
                        files.extend(r for r in rels if r)
                        store.vn_dl_done += units

            # Deduplicate, keep only files that actually exist, sum the size.
            seen = set()
            total_bytes = 0
            kept = []
            for rel in files:
                if not rel or rel in seen:
                    continue
                seen.add(rel)
                full = _wd_os.path.join(cache.game_dir, rel)
                if _wd_os.path.exists(full):
                    kept.append(rel)
                    total_bytes += _wd_os.path.getsize(full)
            manifest = vn_load_war_downloads()
            manifest[str(war_id)] = {"downloaded": True, "bytes": total_bytes, "files": kept}
            vn_save_war_downloads(manifest)
            store.vn_dl_ok = True
            return True
        except Exception as exc:
            store.vn_dl_error = str(exc)
            return False
        finally:
            api.offline = was_offline
            api._net_throttle = prev_throttle

    def vn_download_war(war_id, api=None):
        """Worker thread: download one war. Sets vn_dl_finished when done."""
        store = renpy.store
        war_id = int(war_id)
        if api is None:
            api = get_api()
        store.vn_dl_finished = False
        store.vn_dl_notified = False
        try:
            return _wd_download_one(war_id, api)
        finally:
            store.vn_dl_finished = True

    def vn_start_war_download(war_id):
        """Main thread: set up progress and start the worker.

        Only one download at a time: two concurrent vn_download_war threads
        share the api object (offline flag), the vn_dl_* progress variables
        and the manifest file, so the second one corrupts the first (and
        itself) -- incomplete files recorded as downloaded, manifest entries
        lost on save. Refuse while one is running.
        """
        store = renpy.store
        if not store.vn_dl_finished:
            renpy.notify("A download is already in progress.")
            return
        store.vn_dl_war_id = int(war_id)
        store.vn_dl_stage = "scripts"
        store.vn_dl_done = 0
        store.vn_dl_total = 0
        store.vn_dl_error = ""
        store.vn_dl_finished = False
        store.vn_dl_ok = False
        store.vn_dl_notified = False
        renpy.invoke_in_thread(vn_download_war, int(war_id), vn_get_war_api(war_id))
        renpy.show_screen("war_download_progress")

    # ------------------------------------------------------------------
    # Full story batch ("Download story")
    # ------------------------------------------------------------------

    def vn_start_story_download():
        """Main thread: queue every not-yet-downloaded story war and start
        the batch in a worker thread. Already-downloaded wars are skipped;
        war 100 is built in and never queued. The batch runs on its own
        worker thread (vn_download_story), so hiding the progress screen
        does not stall it -- the screen timer is only for display."""
        store = renpy.store
        if not store.vn_dl_finished:
            renpy.notify("A download is already in progress.")
            return
        manifest = vn_load_war_downloads()
        queue = [w for w in _WD_STORY_WARS
                 if not (manifest.get(str(w)) or {}).get("downloaded")]
        if not queue:
            renpy.notify("The full story is already downloaded.")
            return
        global _WD_STORY_QUEUE, _WD_STORY_FAILED, _WD_STORY_API
        _WD_STORY_QUEUE = list(queue)
        _WD_STORY_FAILED = []
        # One API for the whole batch (story wars are all NA); obtained on
        # the main thread so the worker never calls get_api(), which touches
        # player settings.
        _WD_STORY_API = vn_get_war_api(queue[0])
        store.vn_dl_queue_total = len(queue)
        store.vn_dl_queue_done = 0
        store.vn_dl_is_story = True
        store.vn_dl_cancelled = False
        store.vn_dl_war_id = queue[0]
        store.vn_dl_stage = "scripts"
        store.vn_dl_done = 0
        store.vn_dl_total = 0
        store.vn_dl_error = ""
        store.vn_dl_finished = False
        store.vn_dl_ok = False
        store.vn_dl_notified = False
        renpy.invoke_in_thread(vn_download_story)
        renpy.show_screen("war_download_progress")

    def vn_download_story():
        """Worker thread: download every queued story war in turn, one at a
        time (each war itself downloads in parallel). Stops after the
        current war when the user cancels, and aborts after 2 consecutive
        failures (almost certainly offline). Sets vn_dl_finished when the
        batch is over; vn_dl_poll (main thread) reports the summary."""
        store = renpy.store
        fails = 0
        for war_id in list(_WD_STORY_QUEUE):
            if store.vn_dl_cancelled:
                break
            ok = _wd_download_one(war_id, _WD_STORY_API)
            store.vn_dl_queue_done += 1
            if ok:
                fails = 0
            else:
                fails += 1
                _WD_STORY_FAILED.append(war_id)
            if fails >= 2:
                store.vn_dl_error = "Download stopped: check your connection."
                break
        store.vn_dl_finished = True
        store.vn_dl_ok = (len(_WD_STORY_FAILED) == 0 and not store.vn_dl_cancelled)

    def vn_cancel_story_download():
        """Main thread: stop the story batch after the current war finishes.
        The current war is not interrupted (its files stay consistent)."""
        renpy.store.vn_dl_cancelled = True
        renpy.notify("Story download will stop after the current war.")

    def vn_refresh_war_banners():
        """Re-resolve the in-memory war list's banner art from the cache.

        vn_resolve_banners is cache-only and cheap, and it runs on every
        war-list load -- but the in-memory rows go stale within a session:
        a banner fetched by a download (or removed by a delete) only shows
        up after a restart unless the rows are re-resolved here.
        """
        try:
            rows = getattr(renpy.store, "war_list", None)
            if rows:
                vn_resolve_banners(rows)
        except Exception:
            pass

    def vn_dl_poll():
        """Progress screen timer (main thread): refresh, and on completion
        notify once and close the progress screen. For a story batch the
        summary counts the wars; a single war reports its size. (If the
        screen was hidden, this never runs and the batch still finishes in
        its worker thread -- the wars simply show as downloaded on the war
        list, with no toast.)"""
        store = renpy.store
        if store.vn_dl_finished and not store.vn_dl_notified:
            store.vn_dl_notified = True
            if store.vn_dl_is_story:
                total = store.vn_dl_queue_total
                done = store.vn_dl_queue_done
                failed = list(_WD_STORY_FAILED)
                vn_refresh_war_banners()
                if store.vn_dl_cancelled:
                    renpy.notify("Story download cancelled: %d/%d wars done." % (done, total))
                elif not failed:
                    renpy.notify("Full story downloaded: %d wars." % total)
                else:
                    renpy.notify("Story download: %d/%d wars done, %d failed." % (done, total, len(failed)))
                store.vn_dl_is_story = False
            elif store.vn_dl_ok:
                vn_refresh_war_banners()
                renpy.notify("War downloaded: %s" % vn_format_mb(vn_war_download_bytes(store.vn_dl_war_id)))
            else:
                renpy.notify("Download failed: %s" % (store.vn_dl_error or "unknown error"))
            renpy.hide_screen("war_download_progress")
            renpy.restart_interaction()
        else:
            renpy.restart_interaction()

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------

    def vn_delete_war(war_id):
        """Remove a downloaded war's files, keeping any file another
        downloaded war still uses. Returns (ok, freed_bytes_or_message)."""
        war_id = int(war_id)
        if war_id == 100:
            return (False, "Fuyuki is built in and cannot be deleted.")
        manifest = vn_load_war_downloads()
        entry = manifest.get(str(war_id))
        if not entry or not entry.get("downloaded"):
            return (False, "This war is not downloaded.")
        keep = set()
        for wid, other in manifest.items():
            if wid == str(war_id) or not other.get("downloaded"):
                continue
            keep.update(other.get("files") or [])
        freed = 0
        for rel in entry.get("files") or []:
            if rel in keep:
                continue
            full = _wd_os.path.join(renpy.config.gamedir, rel)
            try:
                if _wd_os.path.exists(full):
                    freed += _wd_os.path.getsize(full)
                    _wd_os.remove(full)
            except Exception:
                pass
        entry["downloaded"] = False
        entry["files"] = []
        entry["bytes"] = 0
        vn_save_war_downloads(manifest)
        return (True, freed)

    def vn_delete_war_action(war_id):
        ok, result = vn_delete_war(war_id)
        if ok:
            # The banner file was removed with the war; re-resolve so the
            # war list drops back to a name plate without a restart.
            vn_refresh_war_banners()
            renpy.notify("War deleted, freed %s" % vn_format_mb(result))
        else:
            renpy.notify(str(result))
        renpy.restart_interaction()

# ------------------------------------------------------------------
# Web download (main thread)
# ------------------------------------------------------------------
# On the web build renpy.fetch is main-thread only, so the download
# worker thread cannot fetch. The Download button jumps here instead of
# starting a worker: the download runs sequentially on the main thread,
# and _wd_download_one yields with renpy.pause(0) between files so the
# progress screen redraws. PC/Android keep the worker thread.
label web_download_war:
    $ store.vn_dl_war_id = int(vn_web_dl_war_id)
    $ store.vn_dl_stage = "scripts"
    $ store.vn_dl_done = 0
    $ store.vn_dl_total = 0
    $ store.vn_dl_error = ""
    $ store.vn_dl_finished = False
    $ store.vn_dl_ok = False
    $ store.vn_dl_notified = False
    show screen war_download_progress
    $ _web_dl_ok = _wd_download_one(int(vn_web_dl_war_id), vn_get_war_api(int(vn_web_dl_war_id)))
    $ store.vn_dl_finished = True
    hide screen war_download_progress
    if _web_dl_ok:
        $ renpy.notify("War downloaded.")
    else:
        $ renpy.notify("Download failed: [vn_dl_error]")
    # Back to the war list, which now shows the war as downloaded.
    jump war_list_refresh
