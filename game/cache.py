import hashlib
import json
import os
import urllib.parse
from pathlib import Path

try:
    import renpy
except ImportError:
    renpy = None


class CacheManager:
    """Simple file cache for Atlas Academy downloads."""

    def __init__(self, region: str | None = None):
        # config.json: on Android __file__ is a Ren'Py virtual path
        # ('$game/cache.py'), so a plain open() of the __file__-derived
        # path fails; read through Ren'Py's loader instead (it opens files
        # inside the APK). NOTE: plain `renpy.open_file` is not an
        # attribute of the `renpy` module from a .py file at import time;
        # the real function lives in renpy.exports.
        config = {}
        try:
            from renpy.exports import open_file as _rp_open
            with _rp_open("config.json") as _cf:
                config = json.load(_cf)
        except Exception:
            if renpy is None:
                _base_dir = os.path.dirname(__file__)
                _config_path = os.path.join(_base_dir, "config.json")
                try:
                    with open(_config_path, "r", encoding="utf-8") as file:
                        config = json.load(file)
                except Exception:
                    config = {}

        # Callers that switch language at runtime pass the active region explicitly.
        # Reading config.json remains as a backwards-compatible fallback for standalone
        # uses of CacheManager.
        lang = str(region or config.get("language", "NA")).upper()
        if lang not in ("NA", "JP"):
            lang = "NA"

        if renpy is not None:
            game_dir = renpy.config.gamedir
        else:
            game_dir = os.path.dirname(__file__)
        self.game_dir = game_dir
        self.base_dir = os.path.join(game_dir, "cache", lang)
        self.atlas_dir = os.path.join(self.base_dir, "atlas_academy")
        self.json_dir = os.path.join(self.atlas_dir, "json")
        self.text_dir = os.path.join(self.atlas_dir, "text")
        self.asset_dir = os.path.join(self.atlas_dir, "asset")

        for directory in (self.base_dir, self.json_dir, self.text_dir, self.asset_dir):
            os.makedirs(directory, exist_ok=True)

    def _hashed_name(self, url: str, ext: str) -> str:
        # Atlas URLs can contain slashes and query strings, so cache by stable hash.
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return f"{digest}{ext}"

    def _file_path(self, url: str, directory: str, ext: str) -> str:
        return os.path.join(directory, self._hashed_name(url, ext))

    def _rel_path(self, path: str):
        try:
            return str(Path(path).relative_to(self.game_dir))
        except Exception:
            return None

    def _load_via_renpy(self, path: str):
        # On Android the pre-seeded cache lives inside the APK, so the
        # filesystem path does not exist; read it through Ren'Py's loader
        # instead (it opens files inside the APK). Returns bytes or None.
        # NOTE: the function lives in renpy.exports; plain `renpy.open_file`
        # is not an attribute of the `renpy` module from a .py file.
        rel = self._rel_path(path)
        if not rel:
            return None
        try:
            from renpy.exports import open_file as _rp_open
            with _rp_open(rel) as fp:
                return fp.read()
        except Exception:
            return None

    def load_json(self, url: str):
        path = self._file_path(url, self.json_dir, ".json")
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as fp:
                    return json.load(fp)
            except Exception:
                return None
        # Android: pre-seeded file is inside the APK, not on disk.
        data = self._load_via_renpy(path)
        if data is None:
            return None
        try:
            return json.loads(data.decode("utf-8"))
        except Exception:
            return None
            return None

    def save_json(self, url: str, data) -> None:
        path = self._file_path(url, self.json_dir, ".json")
        with open(path, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)

    def load_text(self, url: str):
        path = self._file_path(url, self.text_dir, ".txt")
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as fp:
                    return fp.read()
            except Exception:
                return None
        # Android: pre-seeded file is inside the APK, not on disk.
        data = self._load_via_renpy(path)
        if data is None:
            return None
        try:
            return data.decode("utf-8")
        except Exception:
            return None

    def save_text(self, url: str, text: str) -> None:
        path = self._file_path(url, self.text_dir, ".txt")
        with open(path, "w", encoding="utf-8") as fp:
            fp.write(text)

    def get_asset_path(self, url: str):
        parsed = urllib.parse.urlparse(url)
        ext = os.path.splitext(parsed.path)[1] or ".bin"
        path = self._file_path(url, self.asset_dir, ext)
        if os.path.exists(path):
            return str(Path(path).relative_to(self.game_dir))
        # Android: pre-seeded asset is inside the APK, not on disk.
        # Ren'Py's image loader resolves a game-relative path through the
        # APK, so return it when the file is loadable that way.
        rel = self._rel_path(path)
        if rel:
            try:
                from renpy.exports import loadable as _rp_loadable
                if _rp_loadable(rel):
                    return rel
            except Exception:
                pass
        return None

    def save_asset(self, url: str, content: bytes):
        parsed = urllib.parse.urlparse(url)
        ext = os.path.splitext(parsed.path)[1] or ".bin"
        path = self._file_path(url, self.asset_dir, ext)
        with open(path, "wb") as fp:
            fp.write(content)
        return str(Path(path).relative_to(self.game_dir))
