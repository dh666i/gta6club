"""Shared locations and atomic writers used by the desktop launcher."""

import codecs
import json
import os
import tempfile
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_write_lock = threading.RLock()
_config_edits = ContextVar("config_edits", default=None)
LAN_ARCHIVE = "runtime/VI-MP/windows-x64.zip"


@lru_cache(maxsize=16)
def _has_vodka_catalog(path, mtime_ns, size):
    return any(row.get("id") == "vodka" for row in read_json(path, []))


def club_data(local_app):
    """Resolving the Club profile never scans or copies another launcher's files."""
    return local_app / "GTA6Club"


def read_json(path, default):
    path = Path(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return default
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"{path.name} 的 JSON 格式无效。请检查原文件。") from exc
    if default is not None and not isinstance(value, type(default)):
        raise ValueError(f"{path.name} 的配置结构无效。")
    return value


@contextmanager
def track_config_edits(edits):
    """Record completed config writes in this operation, including adapter-specific paths."""
    token = _config_edits.set(edits)
    try:
        yield
    finally:
        _config_edits.reset(token)


def atomic_bytes(path, data):
    path = Path(path)
    edits = _config_edits.get()
    if edits is not None:
        try:
            previous = path.read_bytes()
        except FileNotFoundError:
            previous = None
        # A temporary session must survive a power loss between two adapter writes.
        if hasattr(edits, "before_write"):
            edits.before_write(path, previous, data)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix="." + path.name + "-", dir=str(path.parent), delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(str(temp), str(path))
        if edits is not None:
            edits.append((path, previous, data))
    finally:
        temp.unlink(missing_ok=True)


def update_json(path, edits):
    path = Path(path)
    with _write_lock:
        obj = read_json(path, {})
        if all(key in obj and obj[key] == value for key, value in edits.items()):
            return obj
        obj.update(edits)
        raw = (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if path.is_file() and path.read_bytes().startswith(codecs.BOM_UTF8):
            raw = codecs.BOM_UTF8 + raw
        atomic_bytes(path, raw)
        return obj


@dataclass(frozen=True)
class Paths:
    storage: Path
    bundle: Path
    local: Path

    @classmethod
    def for_user(cls, bundle, local_app=None):
        base = Path(local_app if local_app is not None else os.environ["LOCALAPPDATA"])
        local = club_data(base)
        return cls(local / "library", Path(bundle), local)

    @property
    def hub(self):
        # Compatibility with existing Club component clients using a positional library root.
        return self.storage

    @property
    def kernel(self):
        return self.storage / "settings"

    @property
    def settings_json(self):
        return self.kernel / "graphics.json"

    @property
    def hub_json(self):
        return self.config_json

    @property
    def config_json(self):
        return self.storage / "launcher.json"

    @property
    def engine_config(self):
        return self.kernel / "engines.json"

    @property
    def component_defaults(self):
        packed = self.bundle / "component-defaults.json"
        return packed if packed.is_file() else self.bundle / "launcher/component-defaults.json"

    @property
    def offers_vodka(self):
        from .gpu import supports_vodka
        catalog = self.component_defaults
        try:
            info = catalog.stat()
        except FileNotFoundError:
            return False
        return supports_vodka() and _has_vodka_catalog(catalog, info.st_mtime_ns, info.st_size)

    @property
    def available_engines(self):
        return ("larp", "vodka") if self.offers_vodka else ("larp",)

    @property
    def selected_engine(self):
        """Keep the legacy selection readable by previous Club versions."""
        selection = read_json(self.engine_config, {})
        engine = selection.get("selected", "larp")
        if engine in ("darner", "kelvaroq"):
            return "larp"
        if engine == "larp" and selection.get("primary") == "vodka" and self.offers_vodka:
            return "vodka"
        if engine != "larp":
            raise ValueError("保存的内核选项无效，请检查内核配置。")
        return engine

    @property
    def selected_larp_variant(self):
        from .gpu import preferred_larp_variant
        return preferred_larp_variant()

    @property
    def controls(self):
        return self.kernel / "controls.ini"

    @property
    def profiles(self):
        return self.kernel / "profiles.json"

    @property
    def player(self):
        return self.storage / "player"

    @property
    def runtime_profile(self):
        if self.selected_engine == "vodka" or self.selected_larp_variant == "amd":
            return self.runtime_home / "profile"
        return self.player / "profile"

    @property
    def runtime_home(self):
        if self.selected_engine == "vodka":
            return self.player_for_engine("vodka")
        return self.player_for_engine("larp", self.selected_larp_variant)

    def player_for_engine(self, engine, variant=None):
        if engine in ("vodka", "darner", "kelvaroq"):
            return self.player / engine.capitalize()
        if engine != "larp":
            raise ValueError("未知游戏内核。")
        if variant not in {None, "nvidia", "amd"}:
            raise ValueError("未知 LARP 显卡版本。")
        return self.player / ("Larp-AMD" if variant == "amd" else "Larp")

    @property
    def mods_dir(self):
        return self.runtime_home / "mods"

    @property
    def default_controls(self):
        folder = self.bundle / "runtime" / "Larp"
        public = folder / "controls.default.ini"
        # A shell-only upgrade may still be paired with the older runtime package.
        previous = folder / "controls.hub-default.ini"
        return public if public.is_file() or not previous.is_file() else previous

    def _configured(self, name):
        value = read_json(self.config_json, {}).get(name)
        if not isinstance(value, str) or not value.strip():
            return None
        path = Path(os.path.expandvars(value.strip()))
        return path if path.is_absolute() else self.storage / path

    @property
    def game_dir(self):
        return self._configured("game_dir")

    @property
    def data_dir(self):
        configured = self._configured("data_dir")
        return configured if configured else self.storage / "data"

    @property
    def cache_base(self):
        return self._configured("cache_dir") or self.storage / "cache"

    def direct_cache_name(self, base):
        config = read_json(self.config_json, {})
        recorded = config.get("cache_layout")
        if isinstance(recorded, dict) and recorded.get("path") == str(base):
            if recorded.get("engine") in ("larp", "darner", "vodka", "kelvaroq", "larp-amd", "collection"):
                return recorded["engine"]
        if config.get("direct_larp_cache") == str(base):
            return "larp"
        if base.name.lower() in ("larp", "larp-amd", "darner", "vodka", "kelvaroq"):
            return base.name.lower()
        # A namespaced Club root can contain copies of Hub's raw files alongside
        # an active engine directory. Import these through the cache repair flow.
        if (base / "larp").is_dir():
            return None
        if any((base / "pipelines" / console).is_dir() for console in ("series-s", "series-x")):
            return "kelvaroq"
        if (base / "translator.txt").is_file() or (base / "pipelines/known-pipelines.bin").is_file():
            return "darner"
        if any((base / name).is_dir() for name in ("pipelines", "shaders", "dstorage")):
            return "larp"
        return None

    def direct_larp_cache(self, base):
        return self.direct_cache_name(base) == "larp"

    def cache_for_engine(self, engine, variant=None):
        """Keep the original LARP cache at its legacy path if one is configured."""
        base = self.cache_base
        if engine in ("vodka", "darner", "kelvaroq"):
            name = engine
        elif engine == "larp" and variant in (None, "nvidia", "amd"):
            name = "larp-amd" if variant == "amd" else "larp"
        else:
            raise ValueError("未知游戏内核或显卡版本。")
        return base if self.direct_cache_name(base) == name else base / name

    def pipeline_for_engine(self, engine, variant=None):
        root = self.cache_for_engine(engine, variant)
        if engine == "kelvaroq":
            from .kelvaroq import KelvaroqSettings
            return root / "pipelines" / KelvaroqSettings(self).graphics()["values"]["console"]
        if engine != "larp":
            return root / "pipelines"
        home = self.player_for_engine(engine, variant)
        settings = home / "data/7952987A/settings.ini" if variant == "amd" else self.shared_settings
        try:
            raw = settings.read_bytes()
        except FileNotFoundError:
            return root / "pipelines"
        encoding = "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
        # Both Windows LARP builds use the last entry, irrespective of section.
        for line in reversed(raw.decode(encoding, errors="replace").splitlines()):
            key, sep, value = line.partition("=")
            if sep and key.strip() == "pipeline_cache_dir":
                value = value.split(";", 1)[0].split("#", 1)[0].strip().strip('"').strip()
                if value and value.lower() != "default" and "\ufffd" not in value:
                    return Path(os.path.abspath(home / value))
                break
        return root / "pipelines"

    def precompile_file(self, engine, variant, pipeline=None):
        if engine == "kelvaroq":
            console = Path(pipeline or self.pipeline_for_engine(engine)).name
            if console not in ("series-x", "series-s"):
                raise ValueError("无法识别 Kelvaroq 的预编译档位。")
            return self.local / f"last-precompile-kelvaroq-{console}.json"
        if engine in ("darner", "vodka"):
            return self.local / ("last-precompile-" + engine + ".json")
        return self.local / ("last-precompile-larp-amd.json" if variant == "amd" else "last-precompile.json")

    @property
    def cache_dir(self):
        return self.cache_for_engine(self.selected_engine, self.selected_larp_variant)

    @property
    def shared_settings(self):
        return self.data_dir / "7952987A" / "settings.ini"

    @property
    def saves(self):
        return self.shared_settings.parent / "saves"

    @property
    def backups(self):
        return self.local / "backups"

