"""One-time import of missing, playable local saves. No cache or settings work."""

from contextlib import contextmanager
import json
import threading
import time

from . import component_store
from .cachetools import _job_lock
from .library import Library
from .migration import merge_active_saves
from .paths import atomic_bytes, read_json
from .runtime import game_running


def _discover(paths):
    from .previous_install import discover
    return discover(paths, saves_only=True)["saves"]


def _status(state, *, count=0, message="", skipped=False):
    return dict(state=state, playerReady=state in ("completed", "none"),
                importedFiles=count, skippedByUser=skipped, message=message,
                canRetry=state in ("paused", "failed"))


class _Skipped(Exception):
    pass


class FirstRun:
    def __init__(self, paths):
        self.paths = paths
        self.record = paths.local / "first-run-v1.json"
        self.lockfile = paths.local / "first-run-v1.lock"
        self._lock = threading.RLock()
        self._finished = threading.Event()
        self._thread = None
        self._other_owner = False
        self._owns_job = False
        self._snapshot = _status("idle")

    def _read(self):
        try:
            data = read_json(self.record, {})
        except (ValueError, OSError, RecursionError):
            # The marker is disposable. Existing slots are protected by the merger.
            return _status("idle")
        state = data.get("state")
        # Through 0.6.5, cache work began only after save import. Retire that
        # phase even if it was interrupted, paused, or failed for lack of space.
        if (state in ("completed", "none", "cache") or
                any(data.get(k) is True for k in ("cacheOnly", "playerReady", "playerImported", "skippedByUser"))):
            count = data.get("importedFiles", 0)
            if data.get("savesOnly") is not True or type(count) is not int:
                count = 0
            return _status("none" if state == "none" else "completed", count=count,
                           skipped=data.get("skippedByUser") is True)
        if state in ("checking", "importing", "paused", "failed"):
            return _status(state, message=data.get("message", "") if data.get("savesOnly") else "")
        return _status("idle")

    def _set(self, snapshot, *, save=False):
        with self._lock:
            if save:
                raw = json.dumps(dict(snapshot, savesOnly=True), ensure_ascii=False).encode("utf8")
                atomic_bytes(self.record, raw)
            self._snapshot = snapshot
            if snapshot["playerReady"] or snapshot["canRetry"]:
                self._finished.set()
            else:
                self._finished.clear()
            return snapshot.copy()

    def status(self):
        with self._lock:
            if self._other_owner:
                # Another instance can finish, skip, or exit during discovery.
                try:
                    with _job_lock(self.lockfile, False):
                        self._other_owner = False
                        saved = self._read()
                        if not saved["playerReady"] and not saved["canRetry"]:
                            saved = _status("paused", message="上次导入中断，可以重试。")
                        self._set(saved)
                except BlockingIOError:
                    saved = self._read()
                    if saved["state"] != "idle":
                        self._set(saved)
            return self._snapshot.copy()

    def start(self):
        with self._lock:
            if self._snapshot["state"] != "idle":
                return self.status()
            return self._schedule()

    def retry(self):
        with self._lock:
            state = self.status()
            if not state["canRetry"] or self._other_owner:
                return state
            return self._schedule()

    def _schedule(self):
        saved = self._read()
        if saved["playerReady"]:
            return self._set(saved)
        if saved["state"] == "idle" and self._existing_install():
            return self._set(_status("completed"))
        self._set(_status("checking"))
        self._thread = threading.Thread(target=self._work, name="Club save import", daemon=True)
        self._thread.start()
        return self.status()

    def _existing_install(self):
        if self.paths.local.parent.name == "players" and self.paths.local.parent.parent.name == "GTA6Club":
            return True
        # A run marker may be missing on older installations. Use only local
        # Club receipts here. Runtime still validates the engine before launch.
        if (self.paths.local / "runtime-session.json").is_file():
            return True
        if any((self.paths.player_for_engine(engine, variant) / "bin" / (engine + ".exe")).is_file()
               for engine, variant in (("larp","nvidia"), ("larp","amd"), ("vodka","nvidia"))):
            return True
        try:
            items = component_store.choices(self.paths).get("items", {})
            for ident in ("larp", "larp-amd", "vodka"):
                token = items.get(ident, {}).get("active")
                if isinstance(token, str) and component_store.HEX.fullmatch(token):
                    exe = "vodka.exe" if ident == "vodka" else "larp.exe"
                    if (component_store.base_dir(self.paths) / ident / token / "bin" / exe).is_file():
                        return True
        except (ValueError, OSError, AttributeError, RecursionError):
            pass
        return False

    def wait_for_saves(self, timeout=2.0):
        state = self.start()
        deadline = time.monotonic() + timeout
        while not state["playerReady"] and not state["canRetry"]:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            self._finished.wait(min(left, .1))
            state = self.status()
        return state

    def assert_ready(self):
        state = self.wait_for_saves()
        if not state["playerReady"]:
            raise ValueError("请在游戏面板重试导入存档或跳过。" if state["canRetry"] else "正在导入存档，请稍后再试。")

    def skip(self):
        with self._lock:
            state = self.status()
            if state["playerReady"]:
                return state
            if self._other_owner:
                raise ValueError("另一个窗口正在导入存档，请在该窗口选择跳过。")
            skipped = _status("completed", skipped=True)
            # The worker owns the process lock while reading. It must take our
            # in-process lock again before publishing any staged container.
            if self._owns_job:
                return self._set(skipped, save=True)
            try:
                with _job_lock(self.lockfile, True):
                    saved = self._read()
                    return self._set(saved) if saved["playerReady"] else self._set(skipped, save=True)
            except BlockingIOError:
                raise ValueError("另一个窗口正在导入存档，请在该窗口选择跳过。") from None

    def _check_active(self):
        if self._snapshot["skippedByUser"]:
            raise _Skipped()

    @contextmanager
    def _publish_slot(self):
        with self._lock:
            self._check_active()
            with Library(self.paths).launch_guard():
                yield

    def _import(self):
        sources = _discover(self.paths)
        with self._lock:
            self._check_active()
            if not sources:
                return self._set(_status("none"), save=True)
            if game_running():
                return self._set(_status("paused", message="退出游戏后可以重试导入。"), save=True)
            self._set(_status("importing"), save=True)
        count = 0
        for source in dict.fromkeys(row["path"] for row in sources):
            with self._lock:
                self._check_active()
            count += merge_active_saves(self.paths, source, publish_guard=self._publish_slot)
        with self._lock:
            self._check_active()
            self._set(_status("completed", count=count), save=True)

    def _work(self):
        try:
            with _job_lock(self.lockfile, True):
                with self._lock:
                    self._check_active()
                    saved = self._read()
                    if saved["playerReady"]:
                        self._set(saved)
                        return
                    self._owns_job = True
                    self._set(_status("checking"), save=True)
                try:
                    self._import()
                except (ValueError, OSError, RuntimeError, OverflowError) as exc:
                    with self._lock:
                        self._check_active()
                        self._set(_status("failed", message=str(exc)), save=True)
        except _Skipped:
            pass
        except BlockingIOError:
            with self._lock:
                self._other_owner = True
                self.status()
        except (ValueError, OSError, RuntimeError) as exc:
            with self._lock:
                if not self._snapshot["playerReady"]:
                    self._set(_status("failed", message=str(exc)))
        finally:
            with self._lock:
                self._owns_job = False
