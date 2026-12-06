import http.client
import json
import os
import threading
import time
import urllib.parse
import urllib.request
import zlib
from urllib.error import HTTPError, URLError

try:
    import ssl
except ImportError:
    # Web (Emscripten) has no _ssl: the browser owns TLS (renpy.fetch),
    # so the urllib SSL contexts below are never built there.
    ssl = None

from cache import CacheManager
from fgo_parser import parse_script_text

try:
    import renpy
except ImportError:
    renpy = None


class AtlasAPI:
    # To read Config.json. On Android __file__ is a Ren'Py virtual path
    # ('$game/atlas_api.py'), so os.path.dirname(__file__) gives the
    # literal '$game' and open() fails; read through Ren'Py's loader
    # instead (it opens files inside the APK). NOTE: the function lives in
    # renpy.exports; plain `renpy.open_file` is not an attribute of the
    # `renpy` module from a .py file.
    config = {}
    try:
        from renpy.exports import open_file as _rp_open
        with _rp_open("config.json") as _cf:
            config = json.load(_cf)
    except Exception:
        try:
            _base_dir = os.path.dirname(__file__)
            _config_path = os.path.join(_base_dir, 'config.json')
            with open(_config_path, "r", encoding="utf-8") as file:
                config = json.load(file)
        except Exception:
            config = {}

    # Defining variable from config with form <var_name> = config.get("data","default value")
    lang = config.get("language", "NA")

    # API URLs
    API_BASE_URL = "https://api.atlasacademy.io"
    STATIC_BASE_URL = "https://static.atlasacademy.io"

    SE_FOLDERS = ("SE", "Battle", "SE2", "ResidentSE")

    def __init__(self, region: str | None = None, lang: str | None = None):
        self.region = str(region or self.lang).upper()
        if self.region not in ("NA", "JP"):
            self.region = "NA"
        # Atlas's language parameter controls translated metadata. JP mode should
        # keep Japanese names; NA mode uses the English localization.
        self.lang = lang or ("jp" if self.region == "JP" else "en")
        self.EXPORT_WAR_LIST_PATH = f"export/{self.region}/nice_war.json"
        self.EXPORT_BGM_LIST_PATH = f"export/{self.region}/nice_bgm.json"
        self.cache = CacheManager(self.region)
        self.active_war = None
        self.last_error = ""
        self._ssl_context = self._build_ssl_context()
        self._fallback_ssl_context = None
        self._bgm_index = None
        # Per-thread Keep-Alive connections (threading.local), one per
        # (scheme, host, port, ssl context). A thread never shares a socket
        # with another, so no cross-thread use of one connection.
        self._thread_local = threading.local()
        # Guards the one-time caches (war list, BGM index, fallback SSL
        # context) so 4-6 pool workers do not each download+parse
        # nice_bgm.json / nice_war.json in parallel.
        self._data_lock = threading.Lock()
        # URLs that answered 404/410 this session (SE/voice probing hits the
        # same missing URL for every war). A 404 on Atlas is stable, so
        # re-probing it is pure overhead (a TLS handshake per miss).
        self._missing_urls = set()
        # Optional throttle callback for real HTTP requests, set by the
        # downloader (vn_war_download.rpy). Called once per actual network
        # request inside _http_get_once -- NOT per api.* call, so cache hits
        # are instant and the 8 probes inside get_se_path are throttled too.
        self._net_throttle = None
        # Parsed nice_war.json, held for the session (get_api() keeps one AtlasAPI), and the
        # per-war chapter lists built off it. See get_war_list / get_war_chapters.
        self._war_list_cache = None
        self._chapter_cache = {}
        # First-run war id -> its rerun wars (group_event_reruns), built off the same export.
        self._rerun_cache = None
        # Offline mode: when True, only cached data loads and no network requests are made. Seeded from
        # config.json ("offline"); the reader's Settings toggle flips it live via get_api()/api.offline.
        self.offline = bool(AtlasAPI.config.get("offline", False))

    def _build_ssl_context(self):
        if ssl is None:
            return None
        try:
            import certifi

            return ssl.create_default_context(cafile=certifi.where())
        except Exception:
            return ssl.create_default_context()

    def _build_fallback_ssl_context(self):
        if ssl is None:
            return None
        with self._data_lock:
            if self._fallback_ssl_context is None:
                self._fallback_ssl_context = ssl._create_unverified_context()
            return self._fallback_ssl_context

    def _is_certificate_error(self, exc: URLError) -> bool:
        reason = getattr(exc, "reason", exc)
        if ssl is not None and isinstance(reason, ssl.SSLCertVerificationError):
            return True
        return "CERTIFICATE_VERIFY_FAILED" in str(reason)

    def _build_url(self, path: str, params: dict[str, str] | None = None) -> str:
        path = path.lstrip("/")
        url = f"{self.API_BASE_URL.rstrip('/')}/{path}"
        if params:
            url = url + "?" + urllib.parse.urlencode(params)
        return url

    def _get_conn(self, scheme: str, host: str, port: int, ssl_context):
        """A Keep-Alive connection for this thread, or a fresh one.

        urllib.request.urlopen() opens a new socket + full TLS handshake per
        request (it always sends Connection: close). On a phone that is one
        handshake per file and per Range chunk -- the main cost of a war
        download. http.client keeps the socket open, so the 2nd..Nth request
        on it skips TCP + TLS entirely. Keyed per thread (threading.local),
        per host and per SSL context (primary vs fallback)."""
        conns = getattr(self._thread_local, "conns", None)
        if conns is None:
            conns = {}
            self._thread_local.conns = conns
        key = (scheme, host, port, id(ssl_context))
        conn = conns.get(key)
        if conn is None:
            if scheme == "https":
                conn = http.client.HTTPSConnection(host, port, timeout=20, context=ssl_context)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=20)
            conns[key] = conn
        return conn, key

    def _drop_conn(self, key):
        conns = getattr(self._thread_local, "conns", None)
        if not conns:
            return
        conn = conns.pop(key, None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def _is_ssl_cert_exc(self, exc) -> bool:
        if ssl is None:
            return False
        if isinstance(exc, ssl.SSLCertVerificationError):
            return True
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, ssl.SSLCertVerificationError):
            return True
        return "CERTIFICATE_VERIFY_FAILED" in str(exc)

    def _http_get_once(self, url: str, headers: dict, ssl_context):
        """One HTTP(S) GET over a (possibly reused) Keep-Alive connection,
        following up to 5 redirects. Returns (status, resp_headers, body,
        truncated). Atlas closes idle Keep-Alive sockets, so a reuse that
        hits a dead socket (RemoteDisconnected / SSLError WRONG_VERSION_NUMBER
        / reset / broken pipe) is retried once on a fresh connection."""
        current_url = url
        for _ in range(5):  # up to 5 redirects
            parsed = urllib.parse.urlsplit(current_url)
            scheme = parsed.scheme.lower()
            host = parsed.hostname
            port = parsed.port or (443 if scheme == "https" else 80)
            path = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))

            resp = None
            key = None
            for sock_try in range(2):
                conn, key = self._get_conn(scheme, host, port, ssl_context)
                try:
                    if self._net_throttle is not None:
                        self._net_throttle()
                    conn.request("GET", path, headers=headers)
                    resp = conn.getresponse()
                    break
                except (OSError, http.client.BadStatusLine):
                    # Dead idle socket (server closed it) or a reset: drop it
                    # and try once on a fresh connection.
                    self._drop_conn(key)
                    if sock_try == 1:
                        raise
                except Exception:
                    self._drop_conn(key)
                    raise

            status = resp.status
            resp_headers = resp.headers

            if status in (301, 302, 303, 307, 308):
                loc = resp_headers.get("Location")
                try:
                    resp.read()  # drain the body to keep the socket reusable
                except Exception:
                    self._drop_conn(key)
                if resp_headers.get("Connection", "").lower() == "close":
                    self._drop_conn(key)
                if not loc:
                    return status, resp_headers, b"", False
                current_url = urllib.parse.urljoin(current_url, loc)
                continue

            truncated = False
            try:
                body = resp.read()
            except http.client.IncompleteRead as exc:
                body = exc.partial or b""
                truncated = True
                self._drop_conn(key)  # a cut socket never goes back in the pool
                return status, resp_headers, body, truncated
            except Exception:
                self._drop_conn(key)
                raise

            if resp_headers.get("Connection", "").lower() == "close":
                self._drop_conn(key)
            return status, resp_headers, body, truncated

        return 508, {}, b"", False

    def _request_bytes(self, url: str) -> bytes | None:
        # Offline mode (toggled from the reader's Settings): skip the network entirely. Cached data
        # still loads via fetch_json/fetch_text/get_cached_asset; anything not cached simply fails.
        if self.offline:
            self.last_error = "Network requests disabled (offline mode)"
            return None

        self.last_error = ""
        # Web (Emscripten): sockets/urllib do not work in the browser, so
        # every fetch goes through renpy.fetch, which runs on the main
        # thread and honours CORS (Atlas sends Access-Control-Allow-Origin:
        # *). No Range/resume here: fetch returns the whole body or raises,
        # so a truncated download is retried from scratch. Main thread
        # only -- on web the download worker must not call this (see
        # vn_war_download.rpy); a worker-thread call fails closed.
        # (In a .py module renpy.variant/renpy.fetch live in renpy.exports,
        # not on the renpy package itself.)
        # No custom headers: a non-safelisted header (e.g. User-Agent)
        # forces the browser to send a CORS preflight OPTIONS request, and
        # Atlas answers preflights with 400/401, so the fetch is blocked.
        # A plain GET with no extra headers is a simple request -- no
        # preflight -- and Atlas' Access-Control-Allow-Origin: * lets it
        # through.
        if renpy is not None and renpy.exports.variant("web"):
            import threading
            if threading.current_thread() is not threading.main_thread():
                self.last_error = "Web fetch called from a worker thread for %s" % url
                return None
            for attempt in range(5):
                try:
                    return renpy.exports.fetch(url, timeout=120, result="bytes")
                except Exception as exc:
                    self.last_error = "Fetch failed for %s: %s" % (url, exc)
                    if attempt == 4:
                        return None
                    time.sleep(0.3)
            return None

        # Atlas' static host truncates large downloads at random points
        # (IncompleteRead after 45 KB .. 1 MB of a ~1.4 MB figure). Resume the
        # remainder with an HTTP Range header instead of restarting the whole
        # file: a plain retry almost never completes a large file. The total
        # length is taken from the response headers (Content-Length for a
        # plain 200, Content-Range total for a 206) and the body is only
        # returned once that many bytes are in hand -- a read() that ends
        # early without raising must not be mistaken for a complete file.
        #
        # Transport: Keep-Alive via _http_get_once (one TLS handshake per
        # thread per host, not per file -- urllib opened a fresh socket +
        # handshake for every request and every Range chunk), gzip for text
        # (JSON/.txt compress 4-8x; PNG/MP3 are already compressed and get
        # no Content-Encoding from the server), and a 404 cache so SE/voice
        # probing does not re-handshake the same missing URL for every war.
        if url in self._missing_urls:
            return None

        data = b""
        total = None
        allow_gzip = True
        ssl_ctx = self._ssl_context

        for attempt in range(40):
            if attempt > 0:
                # Short pause on resume (the socket is usually already open
                # now, so no fresh handshake to wait for); a little longer
                # when nothing is in hand yet.
                time.sleep(0.05 if len(data) > 0 else 0.2)

            ranged = len(data) > 0
            headers = {
                "User-Agent": "RenPy FGO Wars Reader",
                "Connection": "keep-alive",
                # A byte Range only lines up with Content-Length on the
                # identity encoding -- a gzipped Range is the compressed
                # bytes, not the file bytes -- so gzip is only asked for on
                # the first (unranged) attempt, and turned off for good once
                # a gzipped body is ever cut short.
                "Accept-Encoding": "gzip, deflate" if (allow_gzip and not ranged) else "identity",
            }
            if ranged:
                headers["Range"] = "bytes=%d-" % len(data)

            try:
                status, resp_headers, chunk, truncated = self._http_get_once(url, headers, ssl_ctx)
            except OSError as exc:
                if self._is_ssl_cert_exc(exc) and ssl_ctx is not self._build_fallback_ssl_context():
                    # Cert problem (e.g. an old Android trust store): retry
                    # the whole fetch unverified instead of failing the file.
                    ssl_ctx = self._build_fallback_ssl_context()
                    continue
                if attempt < 3 and len(data) > 0:
                    continue
                self.last_error = f"Network error while contacting Atlas Academy: {exc}"
                return None

            if status >= 400:
                if status in (404, 410):
                    self._missing_urls.add(url)
                self.last_error = f"Atlas Academy returned HTTP {status} for {url}"
                return None

            encoding = (resp_headers.get("Content-Encoding") or "").lower().strip()

            if ranged and status == 200:
                # Server ignored Range; this body restarts from byte 0.
                data = b""
                total = None

            if status == 206:
                # Verify the resumed body really starts where we left
                # off: a CDN edge that restarts from byte 0 (or serves
                # a different range) would otherwise silently corrupt
                # the file while the length still adds up.
                cr = resp_headers.get("Content-Range") or ""
                range_start = None
                if cr.startswith("bytes "):
                    try:
                        range_part, total_part = cr[6:].split("/", 1)
                        range_start = int(range_part.split("-", 1)[0])
                        if total is None and total_part != "*":
                            total = int(total_part)
                    except ValueError:
                        range_start = None
                if range_start is not None and range_start != len(data):
                    if range_start == 0:
                        data = b""
                    else:
                        continue

            if total is None:
                cl = resp_headers.get("Content-Length")
                if cl is not None:
                    try:
                        cl_int = int(cl)
                        total = (len(data) + cl_int) if status == 206 else cl_int
                    except (TypeError, ValueError):
                        total = None

            # A gzipped 200 that was cut short cannot be resumed (the Range
            # would address compressed bytes): drop it and refetch plain.
            if encoding in ("gzip", "deflate") and truncated:
                data = b""
                total = None
                allow_gzip = False
                continue

            data += chunk

            complete = (not truncated) if total is None else (len(data) >= total)
            if complete:
                if encoding == "gzip":
                    try:
                        return zlib.decompress(data, 16 + zlib.MAX_WBITS)
                    except zlib.error:
                        data = b""
                        total = None
                        allow_gzip = False
                        continue
                if encoding == "deflate":
                    try:
                        return zlib.decompress(data)
                    except zlib.error:
                        data = b""
                        total = None
                        allow_gzip = False
                        continue
                return data
            # Total known but short: resume on the next attempt.
        if data:
            self.last_error = "Download incomplete for %s" % url
            raise http.client.IncompleteRead(data, total)
        return None

    def fetch_json(self, url: str, force_refresh: bool = False):
        if not force_refresh:
            cached = self.cache.load_json(url)
            if cached is not None:
                return cached

        content = self._request_bytes(url)
        if content is None:
            return None

        try:
            data = json.loads(content.decode("utf-8"))
        except json.JSONDecodeError as exc:
            self.last_error = f"Atlas Academy returned invalid JSON for {url}: {exc}"
            return None

        self.cache.save_json(url, data)
        return data

    def fetch_text(self, url: str, force_refresh: bool = False):
        if not force_refresh:
            cached = self.cache.load_text(url)
            if cached is not None:
                return cached

        content = self._request_bytes(url)
        if content is None:
            return None

        text = content.decode("utf-8", errors="replace")
        self.cache.save_text(url, text)
        return text

    def get_war_list(self, force_refresh: bool = False):
        # The export is ~41 MB and json.loads on it costs ~0.3 s. get_export_war scans it, so
        # the chapter-select screen would pay that on every war the user browses. Hold the
        # parsed list on the instance; force_refresh still goes back through fetch_json.
        # Double-checked locking: without it, 4-6 pool workers starting the
        # asset stage all see _war_list_cache is None and each downloads +
        # parses the export in parallel.
        if self._war_list_cache is not None and not force_refresh:
            return self._war_list_cache

        with self._data_lock:
            if self._war_list_cache is not None and not force_refresh:
                return self._war_list_cache
            url = self._build_url(self.EXPORT_WAR_LIST_PATH)
            data = self.fetch_json(url, force_refresh)
            if data:
                self._war_list_cache = data
                if force_refresh:
                    # A refreshed export can move quests about, and chapter indices are positional.
                    self._chapter_cache = {}
                    self._rerun_cache = None
            return data

    def get_bgm_index(self, force_refresh: bool = False):
        if self._bgm_index is not None and not force_refresh:
            return self._bgm_index

        with self._data_lock:
            if self._bgm_index is not None and not force_refresh:
                return self._bgm_index
            url = self._build_url(self.EXPORT_BGM_LIST_PATH)
            data = self.fetch_json(url, force_refresh)
            if not data:
                return {}

            self._bgm_index = {
                item.get("fileName"): item.get("audioAsset")
                for item in data
                if item.get("fileName") and item.get("audioAsset")
            }
            return self._bgm_index

    def get_export_war(self, war_id: int, force_refresh: bool = False):
        war_list = self.get_war_list(force_refresh=force_refresh)
        if not war_list:
            return None

        for war in war_list:
            if war.get("id") == war_id:
                return war
        return None
    
    def get_banner_path(self, banner_url: str, force_refresh: bool = False):
        if not banner_url:
            return None
        return self.get_cached_asset(banner_url, force_refresh=force_refresh)

    def get_war_detail(self, war_id: int, force_refresh: bool = False):
        url = self._build_url(f"nice/{self.region}/war/{war_id}", {"lang": self.lang})
        return self.fetch_json(url, force_refresh)

    def get_script_info(self, script_id: str, force_refresh: bool = False):
        url = self._build_url(f"nice/{self.region}/script/{script_id}", {"lang": self.lang})
        return self.fetch_json(url, force_refresh)

    def get_raw_script(self, script_url: str, force_refresh: bool = False):
        if not script_url:
            return None
        return self.fetch_text(script_url, force_refresh)

    def get_background_path(self, scene_id: str, force_refresh: bool = False):
        if not scene_id:
            return None
        url = f"{self.STATIC_BASE_URL}/{self.region}/Back/back{scene_id}.png"
        return self.get_cached_asset(url, force_refresh=force_refresh)

    def get_script_image_path(self, image_name: str, force_refresh: bool = False):
        """A named Image/ asset (e.g. a subCameraFilter maskEdge mask like 'cut359_mask05').

        Bundled masks under game/gui/cutin/ win over the network copy. The Lostbelt 7
        cutin masks (the cut359_* family) ship with the reader, so they are present on a
        fresh install and survive a cache clear; anything else still downloads as before.
        Returns a game-relative path either way, which is what the caller feeds to
        renpy.load_surface / im.MatrixColor.
        """
        if not image_name:
            return None
        # FGO's UIImageRender accepts either a bare name or its Image/ form.
        # Atlas's static endpoint uses the bare basename in both URL parts.
        if image_name.startswith("Image/"):
            image_name = image_name[len("Image/"):]
        if not force_refresh:
            bundled = os.path.join(self.cache.game_dir, "gui", "cutin", f"{image_name}.png")
            if os.path.exists(bundled):
                return f"gui/cutin/{image_name}.png"
        url = f"{self.STATIC_BASE_URL}/{self.region}/Image/{image_name}/{image_name}.png"
        return self.get_cached_asset(url, force_refresh=force_refresh)

    def get_character_path(self, chara_id: str, force_refresh: bool = False):
        if not chara_id:
            return None
        url = f"{self.STATIC_BASE_URL}/{self.region}/CharaFigure/{chara_id}/{chara_id}_merged.png"
        return self.get_cached_asset(url, force_refresh=force_refresh)

    def get_chara_script_offsets(self, chara_id: str, force_refresh: bool = False):
        if not chara_id:
            return None
        url = self._build_url("raw/JP/svtScript", {"charaId": str(chara_id)})
        data = self.fetch_json(url, force_refresh)
        if not data or not isinstance(data, list):
            return None
        entry = next((e for e in data if e.get("id") == 0), data[0])
        extend_data = entry.get("extendData") or {}
        try:
            face_size = int(extend_data.get("faceSize") or 256)
        except (TypeError, ValueError):
            face_size = 256
        return {
            "face_x": entry.get("faceX", 0),
            "face_y": entry.get("faceY", 0),
            # Most figures use 256px expression cells, but this is data-driven.
            # Notably, Limbo uses 336px cells and Caenis 3041001 uses 320px cells.
            "face_size": max(1, face_size),
            "offset_x": entry.get("offsetX", 0),
            "offset_y": entry.get("offsetY", 0),
            "scale": entry.get("scale", 1)
        }

    def get_bgm_path(self, bgm_name: str, force_refresh: bool = False):
        if not bgm_name:
            return None
        bgm_url = self.get_bgm_index(force_refresh=force_refresh).get(bgm_name)
        if not bgm_url:
            bgm_url = f"{self.STATIC_BASE_URL}/{self.region}/Audio/Bgm/{bgm_name}/{bgm_name}.mp3"
        return self.get_cached_asset(bgm_url, force_refresh=force_refresh)

    def get_se_path(self, se_name: str, sheet: str | None = None, force_refresh: bool = False):
        """Download a sound effect from Atlas and cache it in assets/se/.

        Plain SE (``[se ad15]``): probes SE, Battle, SE2, ResidentSE folders.
        CRI cue (``[cueSe SE_21 21_ade580]``): the cue's numeric prefix gives the
        real folder (SE_21), the sheet argument is a fallback. NA is tried first,
        then JP.
        """
        if not se_name:
            return None
        se_dir = os.path.join(self.cache.game_dir, "assets", "se")
        dest = os.path.join(se_dir, f"{se_name}.mp3")
        rel_path = f"assets/se/{se_name}.mp3"
        if os.path.exists(dest) and not force_refresh:
            return rel_path
        # Android: a pre-seeded SE lives inside the APK, not on disk.
        if not force_refresh:
            try:
                from renpy.exports import loadable as _rp_loadable
                if _rp_loadable(rel_path):
                    return rel_path
            except Exception:
                pass

        folders = []
        if sheet:
            prefix = se_name.split("_")[0]
            if prefix.isdigit():
                folders.append(f"SE_{prefix}")
            if sheet not in folders:
                folders.append(sheet)
        else:
            folders = list(self.SE_FOLDERS)

        regions = [self.region] + (["JP"] if self.region != "JP" else [])
        for reg in regions:
            for folder in folders:
                url = f"{self.STATIC_BASE_URL}/{reg}/Audio/{folder}/{se_name}.mp3"
                content = self._request_bytes(url)
                if content is not None:
                    os.makedirs(se_dir, exist_ok=True)
                    with open(dest, "wb") as fp:
                        fp.write(content)
                    return rel_path
        return None

    @staticmethod
    def voice_cue(voice_name: str):
        """(sheet, cue) for a script voice name, or None. Port of SoundManager's voice-name mapping:
        the name splits on '_' and needs at least 3 parts. ``NP_<id>_<n>`` -> NoblePhantasm_<id>, cue is the
        whole name. ``<id>_<limit>_<cue>`` -> cue is everything after the first '_'; a 4-char B05/B06/B07/
        B80/B81/B82 cue is a NoblePhantasm_<id> voice, any other B cue Servants_<id>, the rest ChrVoice_<id>."""
        name = (voice_name or "").strip().strip('"')
        parts = name.split("_")
        if len(parts) < 3:
            return None
        if parts[0] == "NP":
            return f"NoblePhantasm_{parts[1]}", name
        svt_id = parts[0]
        cue = name.split("_", 1)[1]
        head = parts[2]
        if len(head) == 4 and head[:3] in ("B05", "B06", "B07", "B80", "B81", "B82"):
            sheet = f"NoblePhantasm_{svt_id}"
        elif head.startswith("B"):
            sheet = f"Servants_{svt_id}"
        else:
            sheet = f"ChrVoice_{svt_id}"
        return sheet, cue

    def get_voice_path(self, voice_name: str, force_refresh: bool = False):
        """Download a script [voice] cue from Atlas (Audio/<sheet>/<cue>.mp3) into assets/voice/<sheet>/.
        NA is tried first, then JP (many event voices are JP-only)."""
        mapped = self.voice_cue(voice_name)
        if not mapped:
            return None
        sheet, cue = mapped
        voice_dir = os.path.join(self.cache.game_dir, "assets", "voice", sheet)
        dest = os.path.join(voice_dir, f"{cue}.mp3")
        rel_path = f"assets/voice/{sheet}/{cue}.mp3"
        if os.path.exists(dest) and not force_refresh:
            return rel_path
        regions = [self.region] + (["JP"] if self.region != "JP" else [])
        for reg in regions:
            content = self._request_bytes(f"{self.STATIC_BASE_URL}/{reg}/Audio/{sheet}/{cue}.mp3")
            if content is not None:
                os.makedirs(voice_dir, exist_ok=True)
                with open(dest, "wb") as fp:
                    fp.write(content)
                return rel_path
        return None

    def load_script_nodes(self, script_url: str, force_refresh: bool = False):
        raw_script_text = self.get_raw_script(script_url, force_refresh=force_refresh)
        if raw_script_text is None:
            return None
        return parse_script_text(raw_script_text)

    # Event wars (the 8xxx / 9xxx event containers) carry their story as "main" quests; the
    # older 8xxx containers have none and keep it in "event" quests. Everything else: "main" only.
    EVENT_WAR_MIN_ID = 8000

    @classmethod
    def is_event_war(cls, war_data: dict) -> bool:
        return bool(war_data.get("eventId")) and (war_data.get("id") or 0) >= cls.EVENT_WAR_MIN_ID

    @classmethod
    def story_quest_types(cls, war_data: dict):
        if not cls.is_event_war(war_data):
            return ("main",)
        has_main = any(quest.get("type") == "main" and any(cls._quest_scripts(quest))
                       for spot in war_data.get("spots", []) for quest in spot.get("quests", []))
        return ("main",) if has_main else ("main", "event")

    @staticmethod
    def _quest_scripts(quest: dict):
        for phase_group in quest.get("phaseScripts", []):
            for script in phase_group.get("scripts", []):
                url = script.get("script")
                if url and not url.endswith("/NONE.txt"):
                    yield url

    @classmethod
    def event_story_signature(cls, war_data: dict):
        """The ordered readable script urls of an event war (war intro first), or () if it has none.
        Revival events replay another event's scripts, so equal signatures mean the same story."""
        urls = []
        opening = war_data.get("script")
        if opening and war_data.get("scriptId") != "NONE" and not opening.endswith("/NONE.txt"):
            urls.append(opening)
        types = cls.story_quest_types(war_data)
        quests = [quest for spot in war_data.get("spots", []) for quest in spot.get("quests", [])
                  if quest.get("type") in types]
        quests.sort(key=lambda quest: quest.get("id") or 0)
        for quest in quests:
            urls.extend(cls._quest_scripts(quest))
        return tuple(urls)

    # A later event war is a rerun of an earlier story when at least this share of its readable
    # scripts already belongs to that story. Revivals copy the story but add or drop a few scenes
    # (SE.RA.PH 65 of 66, Garden of Order 16 of 17, Lady Reines adds a Plus Episode), so exact
    # equality misses them; sequels that reuse a scene (Nero Fest 2019 1 of 4, Battle in New York
    # 2021 3 of 11) stay separate events.
    EVENT_RERUN_SHARE = 0.5

    @classmethod
    def group_event_reruns(cls, wars):
        """Readable event wars grouped by story: a list of runs lists, each in (eventId, war id) order
        so the first run comes first, and the groups themselves in first-run order."""
        groups = []  # [runs, union of the runs' scripts]
        for war in sorted((w for w in wars if cls.is_event_war(w)),
                          key=lambda w: (w.get("eventId") or 0, w.get("id") or 0)):
            scripts = set(cls.event_story_signature(war))
            if not scripts:
                continue
            best, best_shared = None, 0
            for group in groups:
                shared = len(scripts & group[1])
                if shared > best_shared:
                    best, best_shared = group, shared
            if best is not None and best_shared >= cls.EVENT_RERUN_SHARE * len(scripts):
                best[0].append(war)
                best[1].update(scripts)
            else:
                groups.append([[war], scripts])
        return [runs for runs, _ in groups]

    def get_event_reruns(self, war_id: int):
        """The later runs of the event story that war `war_id` is the first run of, or []."""
        if self._rerun_cache is None:
            wars = self.get_war_list()
            if not wars:
                return []
            self._rerun_cache = {runs[0].get("id"): runs[1:] for runs in self.group_event_reruns(wars)}
        return self._rerun_cache.get(war_id, [])

    def get_reader_quests(self, war_data: dict):
        """get_story_quests, plus the chapters only a rerun has, appended in rerun order.

        Only the first run of an event is listed, so a revival's extra chapters (Lady Reines's
        "A Fictitious Return", the GUDAGUDA Imperial Capital revival's ten) live on here. A rerun
        quest is skipped when its scripts are all already listed or the first run already has a
        chapter of that name: revivals re-issue some chapters under new script ids (Chaldea Summer
        Adventure's "Section 10", Garden of Order's "Ogawa-heim"). Appending keeps the first run's
        own chapter indices, which resume markers and play_war use positionally.
        """
        quests = self.get_story_quests(war_data)
        reruns = self.get_event_reruns(war_data.get("id")) if self.is_event_war(war_data) else []
        if not reruns:
            return quests
        quests = list(quests)
        names = {quest["name"] for quest in quests}
        scripts = {ps["script"] for quest in quests for ps in quest["phase_scripts"]}
        war_long_name = war_data.get("longName") or war_data.get("name") or ""
        for rerun in reruns:
            for quest in self.get_story_quests(rerun):
                own = [ps["script"] for ps in quest["phase_scripts"]]
                if quest["name"] in names or all(url in scripts for url in own):
                    continue
                names.add(quest["name"])
                scripts.update(own)
                quests.append(dict(quest, warLongName=war_long_name))
        return quests

    def get_story_quests(self, war_data: dict):
        story_quests = []
        quest_types = self.story_quest_types(war_data)
        
        # Add the intro Script. It is pinned to the front below rather than sorted
        # with the rest: its synthetic id is not drawn from the same numbering as
        # the real quest ids, so it cannot be ordered against them.
        opening_script = war_data.get("script")
        opening_script_id = war_data.get("scriptId")
        intro_quest = None
        if opening_script is not None and opening_script_id != "NONE":
            # targetId can be short or absent; str()[:-2] then raises ValueError.
            try:
                intro_id = int(str(war_data.get("targetId"))[:-2])
            except (TypeError, ValueError):
                intro_id = war_data.get("id") or 0
            intro_quest = (
                {
                    "id": intro_id,
                    "name": war_data.get("name") or "Unnamed Quest",
                    "warLongName": war_data.get("longName") or war_data.get("name") or "",
                    "spotName": war_data.get("longName") or war_data.get("name") or "",
                    "chapterId": 1,
                    "chapterSubId": 1,
                    "priority": 0,
                    "phase_scripts": [{
                                "phase": 1,
                                "scriptId": opening_script_id,
                                "script": opening_script,
                            }],
                }
            )

        for spot in war_data.get("spots", []):
            for quest in spot.get("quests", []):
                if quest.get("type") not in quest_types:
                    continue
                phase_scripts = []
                for phase_group in quest.get("phaseScripts", []):
                    phase = phase_group.get("phase")
                    for script in phase_group.get("scripts", []):
                        script_url = script.get("script")
                        if not script_url or script_url.endswith("/NONE.txt"):
                            continue
                        phase_scripts.append(
                            {
                                "phase": phase,
                                "scriptId": script.get("scriptId"),
                                "script": script_url,
                            }
                        )
                if not phase_scripts:
                    continue

                story_quests.append(
                    {
                        "id": quest.get("id"),
                        "name": quest.get("name") or "Unnamed Quest",
                        "warLongName": quest.get("warLongName") or war_data.get("longName") or war_data.get("name") or "",
                        "spotName": quest.get("spotName") or spot.get("name") or "",
                        "chapterId": quest.get("chapterId", 0),
                        "chapterSubId": quest.get("chapterSubId", 0),
                        "priority": quest.get("priority", 0),
                        "phase_scripts": phase_scripts,
                    }
                )

        # Order by quest id.
        #
        # The two fields that look like they should order this both lie, and they
        # lie in different wars, so neither can be used even as a tiebreak:
        #   * chapterSubId -- the "Fragment/N" side quests are numbered in their own
        #     sequence that collides with the real sub-ids (war 308 has two quests at
        #     sub 12 and two at sub 14, and Fragments at 98/99).
        #   * priority -- usually a clean descending run, but three wars (201, 301,
        #     9029) use small NEGATIVE sentinels for some quests, which a descending
        #     sort flings to the end of the list.
        # Quest id is unique in all 132 wars that have a main story, is what the Atlas
        # DB itself orders by, and is correct in every war where the other two break.
        story_quests.sort(key=lambda item: item.get("id") or 0)

        # Drop quests that replay a script sequence already listed. These are the
        # `branch` variants -- an alternate-route or scripted-loss copy of a battle
        # pointing at the same script (war 308's 3000991 duplicates 3000907). They are
        # separate quests to play, but the same thing to *read*, so a reader that
        # listed both would just show the chapter twice.
        def signature(quest):
            return tuple(ps.get("script") for ps in quest["phase_scripts"])

        deduped = []
        seen_scripts = set()
        for quest in story_quests:
            sig = signature(quest)
            if sig in seen_scripts:
                continue
            seen_scripts.add(sig)
            deduped.append(quest)

        # Three wars (203, 301, 9010) list their war-level opening script again as a
        # real quest. Prefer the real quest -- it carries the proper chapter name and
        # spot, where the synthetic row can only repeat the war's own name.
        if intro_quest is not None and signature(intro_quest) not in seen_scripts:
            deduped.insert(0, intro_quest)

        return deduped

    def get_cached_asset(self, url: str, force_refresh: bool = False):
        local_path = self.cache.get_asset_path(url)
        if local_path and not force_refresh:
            return local_path
        content = self._request_bytes(url)
        if content is None:
            return None
        return self.cache.save_asset(url, content)

    def get_war_chapters(self, war_id: int, force_refresh: bool = False):
        """The story-quest list for one war, for the chapter-select UI.

        Costs no extra bandwidth over what load_war already fetches: both resolve the war
        from the export first and use the detail endpoint only as a fallback.

        Going through that same path matters for correctness, not just tidiness --
        play_war indexes active_war["story_quests"] *positionally*, so the list the screen
        numbers its rows from has to be the identical list load_war will later build.
        """
        if not force_refresh and war_id in self._chapter_cache:
            return self._chapter_cache[war_id]

        war_data = self._resolve_war(war_id, force_refresh=force_refresh)
        if war_data is None:
            return None

        chapters = self.get_reader_quests(war_data)
        self._chapter_cache[war_id] = chapters
        return chapters

    def _resolve_war(self, war_id: int, force_refresh: bool = False):
        """The war record, from the export if it has one, else the detail endpoint.

        Export first on purpose. `nice/<region>/war/<id>` returns byte-for-byte what the
        export entry already holds -- verified identical for every war whose detail is
        cached here -- so calling it costs 90-470 KB per war to learn nothing. Skipping
        it is what lets the chapter column fill instantly instead of stalling on a
        request. The endpoint stays as the fallback for a war the export omits.

        `load_war` and `get_war_chapters` must keep resolving the war the *same* way:
        `play_war` indexes `story_quests` positionally, so the list the chapter screen
        numbered its rows from has to be the list `load_war` later rebuilds.
        """
        war_data = self.get_export_war(war_id, force_refresh=force_refresh)
        if war_data is None:
            war_data = self.get_war_detail(war_id, force_refresh=force_refresh)
        return war_data

    def load_war(self, war_id: int, force_refresh: bool = False):
        war_data = self._resolve_war(war_id, force_refresh=force_refresh)
        if war_data is None:
            return None

        script_nodes = []
        raw_script_text = None
        script_id = war_data.get("scriptId")
        script_url = war_data.get("script")
        story_quests = self.get_reader_quests(war_data)

        if story_quests:
            self.last_error = ""
        elif script_id == "NONE" or (script_url and script_url.endswith("/NONE.txt")):
            self.last_error = "The selected war does not have a readable story script."
        elif script_url:
            raw_script_text = self.get_raw_script(script_url, force_refresh=force_refresh)
            if raw_script_text is not None:
                script_nodes = parse_script_text(raw_script_text)

        if not script_nodes and script_id and script_id != "NONE":
            script_info = self.get_script_info(script_id, force_refresh=force_refresh)
            if script_info and script_info.get("script"):
                raw_script_text = self.get_raw_script(script_info.get("script"), force_refresh=force_refresh)
                script_nodes = parse_script_text(raw_script_text or "")

        self.active_war = {
            "war": war_data,
            "script_id": script_id,
            "script_url": script_url,
            "story_quests": story_quests,
            "script_nodes": script_nodes,
            "raw_script": raw_script_text,
        }
        return self.active_war
