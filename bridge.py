"""JSON messages between the local desktop window and the launcher services."""

import base64
import codecs
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from launcher import AUTHOR, __version__
from launcher.paths import Paths, read_json, track_config_edits, update_json
from launcher.settings import Settings, rollback_config_edits
from launcher.runtime import Runtime, game_running, _operation
from launcher.lan import Lan, SUPPORTED as LAN_ENGINES
from launcher import career, club_addons, extension_keys, lan_rooms, play_plans, world_map
from launcher.library import Library
from launcher.mods import Mods
from launcher import optional_assets, crash_reports, florinida, protagonist_swap, radio_tools, vise, nvidia_heap
from launcher.character_pack import legacy_record
from launcher.worldsmith import Worldsmith
from launcher.online_updates import OnlineUpdates, release_base, sole_cnb
from launcher.health import Health, identity, open_system_panel, preset, scan_games
from launcher.gpu import graphics_filename, preferred_card
from launcher.performance import Performance
from launcher.component_updates import ComponentUpdates
from launcher import button_icons, component_store, dlss5, menyoo, mod_archives, work_input, xess_cuda
from launcher.larp_controls import NativeLarpControls, author_nvidia
from launcher.assistant_tools import LocalAssistant
from launcher.cachetools import CacheTools
from launcher.cache_report import last_cache_usage
from launcher.input_tools import InputTools
from launcher.transfer import SaveTransfer
from launcher.offline_pack import OfflinePacks
from launcher.graphics_sdk import GraphicsSDK
from launcher.fidelityfx import FidelityFX
from launcher.first_run import FirstRun
from launcher.play_sessions import PlaySessions
from launcher.compile_progress import sample_progress


_PLAYER_WRITES = {
    "openSwapper",
    "restoreSession",
    "applyPlan", "savePlan", "tuneApply", "repairEnvironment", "selectKernel", "saveGraphics", "saveKeys", "selectProfile", "setInputOptions", "manageProfile",
    "backup", "editBackup", "setAutoBackup", "importSave", "exportSave", "restore", "setTrainer", "setMod", "installMod", "updateMenyoo", "restoreLucia",
    "importMod", "cleanDriverCache", "cleanShaderCache", "restoreDriverCache", "purgeDriverCache", "moveCache",
    "previewCompiledCache", "clearCompiledCache", "applyVram8", "applyGpuRecovery", "setShaderHeap",
    "applyWorldsmithKeys", "restoreWorldsmithKeys",
    "disableLooseD3d", "restoreLooseD3d", "setXeSSCudaMultiplier", "setDlss5Profile", "removeVisualMod",
}


@contextmanager
def _settings_change():
    edits = []
    try:
        with track_config_edits(edits):
            yield
    except Exception as failure:
        errors = rollback_config_edits(edits)
        if errors:
            raise ValueError("设置保存中断，请核对 " + "、".join(errors)) from failure
        raise


from launcher import player_center, insights, delivery, continuity
from launcher import mod_scope, story_packs, frame_capture, player_tools, addon_checks, play_review, room_setup


class Desktop:
    def __init__(self, paths):
        self.paths = self.player_root = paths
        self.settings = Settings(paths)
        self.runtime = Runtime(paths)
        self.runtime.recover_crash()
        self.lan = Lan(paths)
        self.world_map = world_map.WorldMap(paths)
        self.plans = play_plans.Plans(self)
        self.library = Library(paths)
        self.mods = Mods(paths)
        self.worldsmith = Worldsmith(paths)
        self.updates = OnlineUpdates(paths)
        self.health = Health(paths)
        self.performance = Performance(paths)
        self.assistant = LocalAssistant(paths)
        self.cache_tools = CacheTools(paths)
        self.inputs = InputTools(paths)
        self.transfer = SaveTransfer(paths)
        self.graphics_sdk = GraphicsSDK(paths)
        self.fidelity = FidelityFX(paths)
        self.first_run = FirstRun(paths)
        self.lock = threading.RLock()
        self._download_lock = threading.RLock()
        self._downloads = set()
        self._switch_when_ready = None
        self._kernel_error = None
        self._auto_amd_checked = False
        self.components = ComponentUpdates(paths, guard=self._component_guard)
        self.offline_packs = OfflinePacks(self.components)
        self._dashboard_seed = None
        self.sessions = PlaySessions(self)
        self.runtime.room_finished = self.finish_room
        self.room_recovery = ""
        if (paths.local / "room-restore.json").exists() and not game_running():
            self.finish_room()

    def finish_room(self):
        with self.lock:
            try:
                room_setup.restore(self)
                self.room_recovery = ""
            except (OSError,ValueError,KeyError,TypeError):
                self.room_recovery = "未能恢复单机内核，请在游戏面板检查内核选择。"

    def component_folder(self, directory):
        self._component_guard()
        if self.components.busy() or self.components.checking or component_store.choices(self.paths).get("items"):
            raise ValueError("仅在首次安装前可更换组件盘，请等检查结束后再试。")
        target = Path(directory)
        if not target.is_absolute() or not target.is_dir():
            raise ValueError("请选择有效的文件夹。")
        import uuid
        folder = component_store.safe_location(target / ("GTA6Club-Components-"+uuid.uuid4().hex[:12]))
        folder.mkdir()
        player_tools.write(self.paths.local / "component-disk.json",{"folder":str(folder)})
        self.components = ComponentUpdates(self.paths,guard=self._component_guard)
        self.offline_packs = OfflinePacks(self.components)
        return str(folder)

    def export_pack(self,args):
        result=self.offline_packs.export(args["path"],args.get("ids"))
        size=args.get("partSize")
        if size in (16,64,100,500,1024,1900):
            result["volumes"]=delivery.split_pack(args["path"],size<<20)
        return result

    def install_offline_pack(self, args):
        ids = args.get("ids")
        if isinstance(ids, list) and any(i in ("dlss", "streamline", "fsr") for i in ids) and not self.terms()["accepted"]:
            raise ValueError("请先在图形增强中阅读并接受组件使用许可。")
        return self.offline_packs.install(args.get("ticket"), ids)

    def prepare_visual_extension(self, ident, expected, parent=None):
        from launcher.fidelityfx import _install_lock
        scope = self._scope(expected)
        if scope[0] == "kelvaroq":
            raise ValueError("此扩展暂不支持 Kelvaroq。")
        story = (protagonist_swap.ID, florinida.ID, *story_packs.DETAILS, *vise.IDS, *club_addons.PACKAGES)
        dual = {protagonist_swap.ID, menyoo.ID, florinida.ID, radio_tools.RADIO, club_addons.UNDEAD, *story_packs.DETAILS, *vise.IDS}
        if scope==("vodka","nvidia"):dual.add(club_addons.SWAPPER)
        if scope in mod_scope.SUPPORTED and ident in dual:
            pass
        elif ident == "button-icons" and scope[0] in ("larp", "vodka"):
            pass
        elif ident == "vicetrack":
            self._editable_mods(ident, expected)
        elif ident != radio_tools.FISH and (scope != menyoo.SCOPE or ident not in (menyoo.ID, dlss5.ID, radio_tools.RADIO, *story)):
            raise ValueError("请在 NVIDIA 版 LARP 中准备此扩展。")
        manager = self.components
        manager.base.mkdir(parents=True, exist_ok=True)
        with _install_lock(manager.base, "已有组件正在准备，请稍后重试。"):
            with manager.lock:
                if manager.busy():
                    raise ValueError("请等待当前组件下载完成。")
                manager._idle()
                manager.begin_job(ident, "visual")
            def report(state, received, size, source):
                manager._progress(state=state, received=received, size=size, source=source)
            try:
                if ident == "button-icons":
                    button_icons.files(self.paths)
                elif ident in club_addons.PACKAGES:
                    club_addons.install(self.paths, ident, scope, report=report)
                elif ident in story_packs.DETAILS:
                    story_packs.download(self.paths,ident,report)
                elif ident in vise.IDS:
                    vise.download(self.paths, ident, report)
                elif ident in (protagonist_swap.ID, florinida.ID, "vicetrack"):
                    optional_assets.folder(self.paths, ident, install=True, report=report)
                elif ident in radio_tools.ARCHIVES:
                    radio_tools.install(self.paths, ident, scope, parent=parent, report=report)
                elif ident == menyoo.ID:
                    menyoo._archive(self.paths, menyoo.item(self.paths)["version"], report=report)
                elif dlss5.item(self.paths, scope)["available"]:
                    dlss5.install(self.paths, report=report)
                else:
                    raise ValueError("当前电脑不支持此版 DLSS 5 扩展。")
                manager._progress(state="done", message="扩展已就绪")
            except Exception as exc:
                manager._progress(state="error", message=str(exc))
                raise
        return True

    def _scope(self, expected=None):
        engine = self.runtime.selected_engine
        if expected is not None and expected != engine:
            raise ValueError("内核已切换，请重新打开此页面后再保存。")
        return engine, "windows" if engine in ("darner", "kelvaroq") else self.paths.selected_larp_variant

    def component_action(self, args, local=False):
        ident = args.get("id")
        action = "import" if local else args.get("action")
        if ident in ("dlss", "fsr", "streamline") and action in ("install", "import") and not self.terms()["accepted"]:
            raise ValueError("请先阅读并接受图形组件的使用许可。")
        if isinstance(ident, str) and ident.startswith("local-"):
            if self.components.busy() or self._scope() != ("larp", "nvidia"):
                raise ValueError("请在 NVIDIA 版 LARP 空闲时管理本地扩展。")
            self._component_guard()
            if action == "import":
                self.mods.import_file(args["path"], expected=ident)
            elif action == "rollback":
                self.mods.rollback_local(ident)
            else:
                raise ValueError("请选择导入或回退。")
            return self.components.status()
        return self.components.start(ident, action, args.get("token"), args.get("path") if local else None,
                                     allow_official=args.get("allowOfficial") is True)

    def _component_guard(self):
        reason = self._other_update_blocker()
        if reason:
            raise ValueError(reason)

    def update_prompt_blocker(self):
        room = self.lan.blocker()
        if room:
            return room
        if self.components.busy():
            return "组件正在更新，完成后可更新启动器。"
        return self._other_update_blocker()

    def _other_update_blocker(self):
        if game_running() or (self.runtime.player_activity()["session"] or {}).get("status") == "running":
            return "请退出游戏，等当前任务完成后再试。"
        with self._download_lock:
            if self._downloads:
                return "内核正在准备，完成后可更新。"
        if self.graphics_sdk.status()["transfer"]["state"] == "downloading":
            return "图形组件正在准备，完成后可更新。"
        if self.mods.trainer_preview_status()["state"] == "preparing":
            return "修改器预览图正在准备，完成后可更新。"
        if self.cache_tools._busy():
            return "缓存操作完成后可更新。"
        return ""

    def install_update(self, token):
        reason = self.update_prompt_blocker()
        if reason:
            raise ValueError(reason)
        return self.updates.install(token)

    def _settings_for(self, engine, variant):
        if engine == "kelvaroq":
            from launcher.kelvaroq import KelvaroqSettings
            return KelvaroqSettings(self.paths)
        if engine == "vodka":
            from launcher.vodka import VodkaSettings
            return VodkaSettings(self.paths)
        if engine == "darner":
            from launcher.darner import DarnerSettings
            return DarnerSettings(self.paths)
        if variant == "amd":
            from launcher.amd_settings import AmdSettings
            return AmdSettings(self.paths)
        return self.settings

    def _download_engine(self, engine, package):
        error = None
        try:
            self.runtime.packages.install(package)
        except (OSError, ValueError, RuntimeError) as exc:
            error = str(exc)
        # Serialize the commit with other settings writes. A newer selection wins.
        with self.lock, self._download_lock:
            try:
                if not error and self._switch_when_ready == engine:
                    self.runtime.select_engine(engine)
            except (OSError, ValueError, RuntimeError) as exc:
                error = str(exc)
            finally:
                if error:
                    self._kernel_error = {"engine": engine, "state": "error", "message": error}
                if self._switch_when_ready == engine:
                    self._switch_when_ready = None
                self._downloads.discard(engine)

    def kernel_status(self):
        with self._download_lock:
            downloads = set(self._downloads)
            target = self._switch_when_ready
            error = self._kernel_error
        result = self.runtime.engines()
        result["onDemand"] = component_store.on_demand(self.paths) or self.paths.offers_vodka
        tasks = {}
        for row in result["items"]:
            engine = row["id"]
            if engine not in downloads:
                continue
            received, total = row["receivedBytes"], row["downloadBytes"]
            phase = row["state"]
            if phase in {"available", "waiting"}:
                phase = "queued"
            elif phase == "ready" and engine == target and result["selected"] != target:
                phase = "switching"
            message = {"queued": "正在准备下载", "downloading": "正在下载内核",
                       "installing": "正在校验并安装", "switching": "正在切换内核"}.get(phase, "")
            task = {"engine": engine, "state": phase, "progress": round(100 * received / total) if total else None,
                    "message": row["error"] or message, "receivedBytes": received, "downloadBytes": total}
            tasks[engine] = task
            row.update({key: val for key, val in task.items() if key != "engine"})
        result["task"] = tasks.get(target) or next(iter(tasks.values()), error)
        result["capabilities"] = next((row.get("capabilities", {}) for row in result["items"]
                                       if row["id"] == result["selected"]), {})
        return result

    def _prepare_kernel(self, engine, *, select):
        if engine not in self.paths.available_engines:
            raise ValueError("请选择支持的运行内核。")
        package = self.runtime.package_id(engine)
        if (component_store.on_demand(self.paths) or engine == "vodka") and not self.runtime._engine(engine)["ready"]:
            raise ValueError("请先确认并安装这个内核。")
        if select:
            # Validate the request before changing the pending selection.
            availability = self.runtime.engines()
            if availability["busy"] and availability["selected"] != engine:
                raise ValueError("请等待本次游戏或缓存任务结束后再切换内核。")
        with self._download_lock:
            if select:
                self._switch_when_ready = None
            self._kernel_error = None
            if package is None or self.runtime._engine(engine)["ready"]:
                if select and self.runtime.selected_engine != engine:
                    self.runtime.select_engine(engine)
            else:
                if select and self.runtime.selected_engine != engine:
                    self._switch_when_ready = engine
                if engine not in self._downloads:
                    self._downloads.add(engine)
                    worker = threading.Thread(target=self._download_engine, args=(engine, package),
                                              name="club-download-" + package, daemon=True)
                    try:
                        worker.start()
                    except RuntimeError:
                        self._downloads.discard(engine)
                        self._switch_when_ready = None
                        raise
        return self.kernel_status()

    def _prepare_detected_gpu_runtime(self):
        if component_store.on_demand(self.paths):
            return
        with self._download_lock:
            if self._auto_amd_checked or self.runtime.selected_engine != "larp":
                return
            self._auto_amd_checked = True
        if self.runtime.package_id("larp") == "larp-amd":
            self._prepare_kernel("larp", select=False)

    def about(self):
        kernels = self.kernel_status()
        chosen = next(item for item in kernels["items"] if item["id"] == kernels["selected"])
        runtime_graphics = {}
        if chosen.get("variant") == "amd":
            upscaler, generation = self.runtime._fsr_libraries()
            runtime_graphics = dict(fsrAvailable=bool(upscaler), fsrFrameGenerationAvailable=bool(generation))
        manifest = read_json(component_store.trainer_root(self.paths) / "manifest.json", {})
        source = read_json(self.paths.bundle / "licenses" / "source-access.json", {})
        return {"version": "v" + __version__, "author": AUTHOR, "kernelVersion": chosen["version"],
                "worldsmithBundled": self.worldsmith.bundled.is_file(),
                "kernelReady": chosen["ready"], "kernelPlatform": chosen.get("variant"), "kernels": kernels,
                "trainerVersion": ((component_store.active(self.paths, "ghst") or {}).get("version", manifest.get("trainerVersion"))
                                   if self.mods.trainer_ready() else None), "updates": self.updates.status(),
                "components": self.components.status(), "runtimeGraphics": runtime_graphics,
                "sourceAvailable": bool(source or (self.paths.bundle/"licenses/sources/LARP-GHST-source.zip").is_file())}

    def source_access(self):
        local_source = self.paths.bundle / "licenses" / "sources" / "LARP-GHST-source.zip"
        if local_source.is_file():
            os.startfile(str(local_source.parent))
            return True
        meta=read_json(self.paths.bundle/"licenses"/"source-access.json",{})
        entry=os.environ.get("GTA6CLUB_ENTRY_EXE")
        filename=meta.get("filename")
        if entry and isinstance(filename,str) and Path(filename).name==filename and filename.lower().endswith(".zip"):
            for folder in (Path(entry).parent/"sources",Path(entry).parent):
                item=folder/filename
                if item.is_file() and item.stat().st_size==meta.get("size"):
                    digest=hashlib.sha256()
                    with item.open("rb") as stream:
                        for block in iter(lambda: stream.read(1024*1024),b""):
                            digest.update(block)
                    if digest.hexdigest()==meta.get("sha256"):
                        os.startfile(str(folder))
                        return True
        url=meta.get("url","")
        cnb = sole_cnb(self.paths.bundle)
        if cnb:
            base = release_base("cnb", *cnb.project[1])
            expected = f"{base}/download/v{__version__}/GTA6Club-v{__version__}-source.zip"
            if url != expected:
                raise ValueError("组件源码链接无效，请稍后再试。")
            os.startfile(expected)
            return True
        if isinstance(url,str):
            parsed=urlsplit(url)
            if (parsed.scheme=="https" and parsed.hostname=="github.com" and not parsed.username and
                    not parsed.password and parsed.path.startswith("/dh666i/gta6-club/releases/download/") and
                    parsed.path.endswith("-source.zip")):
                os.startfile(url)
                return True
        raise ValueError("当前发行版尚未提供组件源码下载地址。")

    def terms(self):
        folder = self.paths.bundle / "licenses"
        manifest = read_json(folder / "terms.json", {})
        files = manifest.get("files")
        key = manifest.get("revision")
        if not isinstance(files,dict) or not files or not isinstance(key,str) or len(key)!=64:
            return {"revision":None,"available":False,"accepted":False}
        for name, expected in files.items():
            path = folder / name
            if Path(name).name!=name or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
                return {"revision":None,"available":False,"accepted":False}
        stored = read_json(self.paths.local / "usage.json", {})
        return {"revision":key,"available":True,"accepted":stored.get("revision")==key}

    def accept_terms(self, rev):
        terms = self.terms()
        if not terms["available"] or terms["revision"] != rev:
            raise ValueError("组件许可文件已发生变化，请重新查看。")
        update_json(self.paths.local / "usage.json", {"revision":rev})
        return True

    def lan_status(self):
        result = self.lan.status()
        active = self.runtime.selected_engine
        if self.room_recovery:
            result["issue"] = self.room_recovery
        kernel = self.runtime._engine(active)
        result.update(coreVersion=kernel.get("version") if kernel.get("ready") else None, packageId=kernel.get("packageId"),
                      engine=active, supported=active in LAN_ENGINES,
                      interfaces=[str(adapter.ip) for adapter in lan_rooms.interfaces()],
                      **self.runtime.player_activity())
        return result

    def start_player(self, prepare=False, native=False, expected=None, lan_args=None, safe=False, compatibility=False):
        self.runtime.launch_phase = "正在检查启动环境"
        engine, _ = self._scope(expected)
        with self._download_lock:
            if self._switch_when_ready is not None:
                raise ValueError("正在准备所选内核，请等切换完成后再开始。")
        if not self.terms()["accepted"]:
            raise ValueError("请先阅读并接受游戏运行组件的使用许可。")
        self.first_run.assert_ready()
        if lan_args is not None:
            if engine not in LAN_ENGINES:
                raise ValueError("请在游戏面板选择 LARP 或 VODKA 后加入房间。")
            runtime = self.runtime.info(multiplayer=True)
            if runtime["running"]:
                raise ValueError("请先退出当前游戏。")
            if runtime["problems"]:
                raise ValueError(" ".join(runtime["problems"]))
            play = self.lan.prepare_join(lan_args.get("address"), lan_args.get("player"), lan_args.get("password", ""),
                                         direct=lan_args.get("direct") is True,
                                         invite=lan_args.get("invite"), own=lan_args.get("own"))
            try:
                return self.runtime.launch_lan(play)
            except BaseException:
                self.lan.leave_guest()
                raise
        if prepare:
            return self.runtime.precompile()
        if safe:
            return self.runtime.launch_safe()
        if compatibility:
            session = self.runtime.launch_compatible()
        else:
            session = self.runtime.launch_native() if native else self.sessions.launch()
        try:
            notice = radio_tools.follow_game(self.paths) if engine != "kelvaroq" else None
        except (ValueError, OSError) as exc:
            notice = "FishSub 未能启动：" + str(exc)
        if notice:
            session["extensionNotice"] = notice
        if session.get("log"):
            try:
                scope = self._scope()
                keys = self.keyboard_view(scope)
                session = dict(session, hotkeys=self.home_hotkeys(scope[0], keys, {"trainerReady": self.mods.trainer_ready()}))
            except (OSError, ValueError, KeyError):
                pass
        return session

    def launch_progress(self, pid):
        if not pid:
            return {"phase": self.runtime.launch_phase}
        record = read_json(self.runtime.session_file, {})
        if record.get("pid") != pid or record.get("status") != "running":
            return {"ended": True}
        if not record.get("log"):
            return {"phase": "正在等待游戏窗口"}
        log = self.paths.local / "logs" / Path(record["log"]).name
        result=sample_progress(record["engine"], log, "game") or {"phase": "正在等待游戏窗口"}
        try:
            if time.monotonic()-getattr(self,"_progress_hint_at",0)>3:
                self._progress_hint_at=time.monotonic()
                self._progress_hint=insights.delay(log)
            result.update(getattr(self,"_progress_hint",{}))
        except OSError:
            pass
        return result

    def configure_graphics_sdk(self, *, source=None, complete=False, expected=None):
        engine, _ = self._scope(expected)
        if not self.terms()["accepted"]:
            raise ValueError("请先阅读并接受图形组件的使用许可。")
        return self.graphics_sdk.start(complete=(engine in ("darner", "vodka") or complete), source=source)

    def import_graphics_sdk(self, args, expected):
        source = args.get("path", args.get("directory"))
        if not isinstance(source, str) or not Path(source).is_absolute():
            raise ValueError("请选择图形组件的离线包或文件夹。")
        return self.configure_graphics_sdk(source=source, complete=args.get("complete") is True, expected=expected)

    def configure_fidelity(self, expected=None):
        self._scope(expected)
        if not self.terms()["accepted"]:
            raise ValueError("请先阅读并接受图形组件的使用许可。")
        return self.fidelity.install()

    def system_info(self, refresh=False):
        return {"hardware": self.health.hardware(refresh), "diagnosis": self.health.diagnose()}

    def _picture_preference(self, engine, variant):
        prefix = "" if (engine, variant) == ("larp", "nvidia") else "-" + engine + "-" + variant
        return self.paths.local / ("picture-preference" + prefix + ".json")

    def picture_view(self, scope=None):
        engine, variant = scope or self._scope()
        result = self._settings_for(engine, variant).graphics()
        result.update(engine=engine, variant=variant, presetsAvailable=True, onDemand=component_store.on_demand(self.paths))
        if (engine, variant) == ("larp", "nvidia"):
            preferences = read_json(xess_cuda.prefs(self.paths), {})
            result["externalGeneration"] = bool(preferences.get("enabled"))
            if result["externalGeneration"]:
                result["externalMultiplier"] = xess_cuda.saved_multiplier(self.paths, preferences)
        if engine == "darner":
            from launcher.darner import graphics_runtime
            result["runtimeGraphics"] = graphics_runtime(self.paths)
        saved = read_json(self._picture_preference(engine, variant), {})
        expected = saved.get("settings", {})
        if expected and all(result["values"].get(k) == v for k, v in expected.items()):
            result["preference"] = saved.get("name")
        return result

    def graphics_page(self):
        return self._with_frame_status(self.picture_view())

    def _with_frame_status(self, result):
        if (result["engine"], result["variant"]) == ("larp", "nvidia"):
            try:
                result["framePause"] = self.runtime.info().get("framePause")
            except (OSError, ValueError):
                # The preference may already be committed. A missing runtime
                # must not report a failed save or make graphics inaccessible.
                result["frameStatusUnknown"] = True
        return result

    def save_picture(self, changes, preference=None, expected_engine=None):
        engine, variant = self._scope(expected_engine)
        self._settings_for(engine, variant).save_graphics(changes)
        if not preference and set(changes) == {"map_compat"}:
            # This launcher-only switch saves independently of the picture preset.
            return self.picture_view((engine, variant))
        name = preference if preference in ("performance", "balanced", "quality", "stable", "vram8", "gpuSafe") else None
        update_json(self._picture_preference(engine, variant),
                    {"name": name, "settings": dict(changes) if name else {}})
        return self.picture_view((engine, variant))

    def picture_preset(self, name, expected_engine=None, *, hardware=None):
        scope = self._scope(expected_engine)
        adapter = self._settings_for(*scope)
        if name == "gpuSafe":
            if scope != ("larp", "nvidia"):
                raise ValueError("显卡兼容预设适用于 NVIDIA 版 LARP。")
            changes = dict(frame_rate="60", frame_generation="off", reflex="off")
            if adapter.graphics().get("native14"):
                changes.update(fg_backend="ngx", mfg_unlocker=False)
            return changes
        if name == "vram8" and scope[0] != "larp":
            raise ValueError("8 GB 显存优化适用于 LARP。")
        if name == "stable":
            # Use only controls exposed by this kernel and avoid optional rendering dependencies.
            stable = dict(console="series-s", resolution="1920x1080", frame_rate="60",
                          frame_generation="off", upscaler="off", reflex="off", texture_detail="1 level down")
            if scope[0] == "darner":
                stable.update(upscaler_mode="off", frame_generator="auto")
            values = {}
            for field in adapter.graphics()["fields"]:
                key = field["key"]
                if key in stable and any(o["value"] == stable[key] for o in field.get("options", [])):
                    values[key] = stable[key]
            return values
        if hardware is None:
            hardware = {} if name == "vram8" else self.health.hardware(graphics_only=True)
        if adapter is not self.settings:
            return adapter.preset(name, hardware)
        prefs = preset(name, hardware)
        if name == "vram8":
            sample = self.performance.latest("larp", seconds=60) or {}
            metrics = sample.get("metrics", {})
            if metrics.get("budgetMiB") and metrics.get("usedMiB", 0) >= metrics["budgetMiB"]:
                prefs["texture_detail"] = "2 levels down"
        nvidia=self.graphics_sdk.status()["ready"]
        amd=self.fidelity.status()
        if not nvidia:
            if prefs.get("upscaler")=="dlss":
                prefs.update(upscaler="fsr" if amd["upscalerReady"] else "off",reflex="off")
            if prefs.get("frame_generator")=="dlss":
                can_generate=amd["frameGenerationReady"] and prefs.get("upscaler")!="off"
                prefs.update(frame_generator="fsr" if can_generate else "",frame_generation="2x" if can_generate and prefs.get("frame_generation")!="off" else "off")
        if prefs.get("upscaler")=="fsr" and not amd["upscalerReady"]:
            prefs.update(upscaler="off",frame_generation="off",frame_generator="")
        if prefs.get("frame_generator")=="fsr" and not amd["frameGenerationReady"]:
            prefs.update(frame_generation="off",frame_generator="")
        return prefs

    def save_graphics_page(self, args, expected_engine):
        engine, variant = self._scope(expected_engine)
        if args.get("variant") not in (None, variant):
            raise ValueError("显卡版本已变化，请重新打开画质与性能。")
        disable_xess = args.get("disableXess") is True
        if disable_xess and ((engine, variant) != ("larp", "nvidia") or args.get("preference") not in ("vram8", "gpuSafe")):
            raise ValueError("当前画质方案不支持关闭 XeSS-CUDA。")
        with _settings_change():
            if disable_xess:
                self.set_mod(xess_cuda.ID, False, engine, refresh=False)
            result = self.save_picture(args["changes"], args.get("preference"), engine)
        return self._with_frame_status(result)

    def shader_heap(self, args, change=False):
        if self._scope(args.get("engine")) != nvidia_heap.SCOPE or args.get("variant") != "nvidia":
            raise ValueError("请先切换到 NVIDIA 版 LARP。")
        if self.components.busy():
            raise ValueError("请等组件更新完成后再调整着色器堆。")
        if game_running():
            raise ValueError("请先退出游戏，再调整着色器堆。")
        if not change:
            return nvidia_heap.settings(self.paths)
        with _operation(self.paths.local), self.library.launch_guard():
            return nvidia_heap.settings(self.paths, args)

    def apply_gpu_recovery(self, args, expected_engine):
        engine, variant = self._scope(expected_engine)
        issue = self.sessions.state.get("failure", {})
        failure = issue.get("failure") or {}
        if (not issue.get("id") or args.get("id") != issue["id"] or
                failure.get("kind") not in ("显卡队列等待超时", "游戏窗口无响应", "显卡设备异常")):
            raise ValueError("游玩记录已变化，请重新打开闪退排查。")
        if (engine, variant) != ("larp", "nvidia") or (issue.get("engine"), issue.get("variant")) != (engine, variant):
            raise ValueError("请切回出现问题的 NVIDIA 版 LARP。")
        if self.sessions.state.get("pending") or self.runtime.info()["running"]:
            raise ValueError("请先退出游戏并等待编译结束。")
        current = self.picture_view((engine, variant))
        if current.get("externalGeneration") and args.get("disableXess") is not True:
            raise ValueError("XeSS-CUDA 设置已变化，请重新确认。")
        changes = self.picture_preset("gpuSafe", engine)
        return self.save_graphics_page(dict(changes=changes, preference="gpuSafe", variant=variant,
                                            disableXess=bool(current.get("externalGeneration"))), engine)

    def apply_vram8_recovery(self, args, expected_engine):
        engine, variant = self._scope(expected_engine)
        issue = self.sessions.state.get("failure", {})
        if not issue.get("id") or args.get("id") != issue["id"]:
            raise ValueError("游玩记录已变化，请重新打开闪退排查。")
        if (engine != "larp" or issue.get("engine") != engine
                or issue.get("variant") != variant):
            raise ValueError("请切回出现问题的 LARP 内核后再应用。")
        pressure = issue.get("videoMemory") or {}
        if not pressure.get("overBudgetCount", pressure.get("overBudget")):
            raise ValueError("这份记录未显示显存超出预算，请在画质页选择预设。")
        if self.sessions.state.get("pending") or self.runtime.info()["running"]:
            raise ValueError("请先退出游戏并等待编译结束。")
        changes = self.picture_preset("vram8", engine)
        if "texture_detail" in changes:
            changes["texture_detail"] = "2 levels down"
        disable = variant == "nvidia" and bool(read_json(xess_cuda.prefs(self.paths), {}).get("enabled"))
        if disable and args.get("disableXess") is not True:
            raise ValueError("XeSS-CUDA 设置已变化，请重新打开闪退排查后确认。")
        graphics = self.save_graphics_page(dict(changes=changes, preference="vram8", variant=variant,
                                                disableXess=disable), engine)
        return dict(graphics=graphics, disabled=[xess_cuda.ID] if disable else [])

    def game(self):
        path = self.paths.game_dir
        return {"directory": str(path or ""), "found": bool(path and (path / "game_scarlett_master.exe").is_file())}

    def dashboard_details(self, expected):
        engine, variant = self._scope(expected)
        seed = self._dashboard_seed
        if seed and seed[0] == (engine, variant) and time.monotonic() - seed[1] < 1:
            runtime, bindings = seed[2:]
        else:
            runtime = self.runtime.info()
            bindings = self.keyboard_view((engine, variant), include_shortcuts=False)
        mods = self.mods_view(info=runtime)
        check = self.health.dashboard_check()
        cache = self.library.cache()
        shortcuts = {key.split("+")[-1].casefold() for m in mods["items"] if m.get("enabled")
                     for key in m["shortcuts"] if "+" not in key}
        overlaps = set()
        for scene in bindings["scenes"]:
            movement = {}
            for binding in scene["bindings"]:
                key_name = binding["key"].lower().replace("_", "")
                if key_name in ("moveup", "movedown", "moveleft", "moveright"):
                    movement[key_name] = {s.strip().upper() for s in binding["value"].split(",")} - {"NONE", "", "OFF"}
                for part in binding["value"].split(","):
                    key = part.partition(":")[0].strip()
                    if key.casefold() in shortcuts:
                        overlaps.add(key)
            for a, b in (("moveup", "movedown"), ("moveleft", "moveright")):
                overlaps.update(movement.get(a, set()) & movement.get(b, set()))
        core = runtime.get("packageId") or "larp"
        return {"engine": engine, "checkedAt": check["checkedAt"], "passed": check["passed"],
                "total": check["total"], "cacheSize": cache["compiledBytes"], "cacheCount": cache["compiledCount"],
                "incomplete": cache["incomplete"], "active": mods["enabledCount"], "updates": mods["updateCount"],
                "conflicts": sorted(overlaps), "rollback": core if core in mods["rollbackIds"] else None}

    def repair_environment(self, expected):
        engine, variant = self._scope(expected)
        self._component_guard()
        self.components.recover()
        runtime = self.runtime.info()
        if runtime["running"] or self.components.busy():
            raise ValueError("请先退出游戏并等待组件任务结束。")
        repaired, pending = [], []
        self.library.recover_pending()
        if engine in ("larp", "vodka") and runtime["coreReady"]:
            keys = self._keyboard_settings_for(engine, variant)
            controls = getattr(keys, "controls_path", self.paths.controls)
            if not controls.exists():
                if keys is self.settings:
                    keys.ensure_controls()
                else:
                    keys.prepare_controls()
                repaired.append("已从现有方案补齐键位配置")
        for folder in dict.fromkeys((self.paths.cache_dir, self.paths.pipeline_for_engine(engine, variant))):
            try:
                existed = folder.is_dir()
                folder.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryFile(dir=folder):
                    pass
                if not existed:
                    repaired.append("已补齐缓存目录 " + folder.name)
            except OSError:
                pending.append("缓存路径不可写，请在编译缓存页更换位置。")
        if not self.game()["found"]:
            pending.append("请在首页选择游戏目录。")
        else:
            check = self.health.game()
            if check["passed"] < check["total"]:
                pending.append("有游戏文件缺失或异常，请查看文件校验。")
        values = self.picture_view()["values"]
        if engine != "kelvaroq" and values.get("upscaler") == "off" and values.get("frame_generation", "off") != "off":
            self.save_picture({"frame_generation": "off"}, expected_engine=engine)
            repaired.append("已关闭与原画冲突的帧生成")
        runtime = self.runtime.info()
        needed = []
        if runtime["needDownload"]:
            needed.append(runtime.get("packageId") or "larp")
        if runtime["trainerEnabled"] and not runtime["trainerReady"]:
            needed.append("ghst")
        missing = runtime["missingGraphics"]
        for ident in missing:
            if ident == "dlss" and engine == "darner":
                ident = "streamline"
            if ident == "dlss" and "streamline" in missing:
                continue
            if ident in ("fsr", "dlss", "streamline", "xess-cuda"):
                needed.append(ident)
            else:
                pending.append("请在游戏扩展中修复 " + ident)
        return {"repaired": repaired, "pending": pending, "needed": list(dict.fromkeys(needed))}

    def home(self):
        self.sessions.recover()
        import_status = self.first_run.start()
        self._prepare_detected_gpu_runtime()
        route, done, active = [], set(), {}
        try:
            active = read_json(self.plans.active, {})
            route = self.world_map.route()
            if route:
                done = set(self.world_map.status()["done"])
        except (ValueError, OSError, TypeError, KeyError):
            pass
        with self._download_lock:
            scope = self._scope()
            runtime = self.runtime.info()
            if runtime.get("trainerEnabled") and runtime.get("trainerReady"):
                self.mods.start_trainer_previews()
            keys = self.keyboard_view(scope)
            self._dashboard_seed = (scope, time.monotonic(), runtime, keys)
            profile = next((p["name"] for p in keys.get("profiles", []) if p["id"] == keys.get("active")), "")
            shortcuts = self.home_hotkeys(scope[0], keys, runtime)
            try:
                saves = self.library.saves(summary=True)
            except (OSError, ValueError, OverflowError) as exc:
                saves = {"slots": [], "readError": str(exc)}
            result = {"version": __version__, "game": self.game(), "runtime": runtime, "appearance": self.appearance(),
                      "sessions": self.sessions.overview(), "route": route, "routeDone": len(done.intersection(route)),
                      "activePlan": active,
                      "graphics": self.picture_view(scope), "kernels": self.kernel_status(),
                      "playtime": self.runtime.playtime(runtime.get("session") or {}),
                      "saves": saves, "profile": profile, "updates": self.updates.status(),
                      "legacyImport": import_status, "hotkeys": shortcuts, "xessCuda": xess_cuda.item(self.paths, scope)}
        self.updates.acknowledge()
        return result

    @staticmethod
    def home_hotkeys(engine, keys, runtime):
        pairs = [("F9", "性能面板"), ("F10", "内核设置")]
        if engine == "darner":
            pairs = [("F1", "内核设置"), ("F3", "性能统计")]
        elif engine == "kelvaroq":
            pairs.append(("F11", "切换全屏"))
        elif engine == "vodka":
            if "F6" not in keys.get("extensionHotkeys",{}):pairs.append(("F6", "释放鼠标"))
        for key, label in keys.get("extensionHotkeys", {}).items():
            if key == "F4" and label == "GHST 菜单" and not runtime.get("trainerReady"):
                continue
            pairs.append((key, label))
        return [dict(key=key, label=label) for key, label in pairs]

    def keyboard_view(self, scope=None, *, include_shortcuts=True):
        engine, variant = scope or self._scope()
        keys = self._keyboard_settings_for(engine, variant).keyboard()
        builtin = (engine, variant) == ("larp", "nvidia")
        profiles = builtin and keys.get("supportsProfiles", True)
        keys.update(engine=engine, variant=variant, profileToolsAvailable=profiles, controllerToolsAvailable=builtin,
                    supportsProfiles=profiles, supportsController=builtin)
        keys.setdefault("available", True)
        keys["autoWorkVehicle"] = engine == "vodka" or engine == "larp" and work_input.supports_larp(self.paths, variant)
        if engine == "larp" and keys["autoWorkVehicle"]:
            work_input.scene_views(keys)
        if engine == "kelvaroq":
            keys["extensionHotkeys"] = {}
            return keys
        if not include_shortcuts:
            return keys
        shortcuts = {}
        if self.mods.trainer_enabled():
            shortcuts["F4"] = "GHST 菜单"
        if builtin or engine == "vodka":
            if self.mods.tracker_enabled():
                shortcuts[self.mods.tracker_key()] = "成就记录"
            if (builtin or engine=="vodka") and florinida.enabled(self.paths):
                shortcuts["T"] = "巡警电台"
        mod = self.worldsmith.item(engine, variant)
        if mod["enabled"]:
            for field, label in (("hotkey", "Worldsmith 菜单"), ("actionHotkey", "Worldsmith 快捷操作"),
                                 ("firstPersonHotkey", "Worldsmith 第一人称")):
                key = mod.get(field)
                if key and key != "关闭":
                    shortcuts[key] = label
        if builtin and read_json(dlss5.prefs(self.paths), {}).get("enabled"):
            shortcuts.update(dlss5.hotkeys(self.paths))
        if builtin or engine=="vodka":
            playing=story_packs.active_bindings(self.paths)
            for key in sorted(playing):
                binds=playing[key]
                if key=="vice-jobs":binds=[extension_keys.jobs_key(self.paths)]
                if binds:
                    name=story_packs.DETAILS[key][0].split(" · ")[-1]
                    if engine=="vodka" and binds[0]=="F6":name+=" / 释放鼠标"
                    shortcuts[binds[0]]="、".join(filter(None,(shortcuts.get(binds[0]),name)))
            if club_addons.enabled(self.paths):
                shortcuts[extension_keys.undead_key(self.paths)] = "丧尸生存菜单"
            active = vise.selected(self.paths)
            if active:
                shortcuts["Home"] = "VISE 扩展菜单"
                if vise.VICENET in active:
                    shortcuts.update(extension_keys.vicenet_keys(self.paths))
                if vise.PATROL in active:
                    shortcuts["Alt+U"] = "巡警上下班"
            menu = menyoo.item(self.paths)
            if menu["enabled"]:
                key = menu["hotkey"]
                shortcuts[key] = "、".join(filter(None, (shortcuts.get(key), "Menyoo 菜单")))
        for key, label in radio_tools.hotkeys(self.paths).items():
            shortcuts[key] = "、".join(filter(None, (shortcuts.get(key), label)))
        keys["extensionHotkeys"] = shortcuts
        if builtin or engine=="vodka":
            keys["auxiliaryHotkeys"] = extension_keys.ghst_shortcuts(self.paths)
        return keys

    def _keyboard_settings_for(self, engine, variant):
        if engine == "vodka":
            from launcher.vodka_controls import VodkaControls
            return VodkaControls(self.paths)
        if (engine, variant) == ("larp", "nvidia") and author_nvidia(self.paths):
            return NativeLarpControls(self.paths, variant)
        return self._settings_for(engine, variant)

    def save_keyboard(self, changes, expected_engine=None, expected_variant=None, expected_layout=None):
        scope = self._scope(expected_engine)
        adapter = self._keyboard_settings_for(*scope)
        if expected_variant not in (None, scope[1]) or expected_layout not in (None, adapter.stick_layout):
            raise ValueError("当前内核使用的键位方案已改变，请重新打开键鼠映射再保存。")
        adapter.save_keys(changes)
        if scope in mod_scope.SUPPORTED and not game_running():
            with _operation(self.paths.local):
                extension_keys.resolve(self.paths)
        return self.keyboard_view(scope)

    def save_input_page(self, args, expected_engine):
        if args.get("options"):
            scope = self._scope(expected_engine)
            if (args.get("variant") not in (None, scope[1])
                    or args.get("stickLayout") not in (None, self._keyboard_settings_for(*scope).stick_layout)):
                raise ValueError("当前内核使用的键位方案已改变，请重新打开键鼠映射再保存。")
        with _settings_change():
            if args.get("options"):
                self.input_tools(expected_engine).save_options(args["options"])
            if not args.get("changes") and args.get("options"):
                return self.keyboard_view(self._scope(expected_engine))
            return self.save_keyboard(args["changes"], expected_engine, args.get("variant"), args.get("stickLayout"))

    def input_tools(self, expected=None, profiles=False):
        if self._scope(expected) != ("larp", "nvidia"):
            raise ValueError("该操作适用于 LARP 的 NVIDIA 键位方案。")
        if profiles and author_nvidia(self.paths):
            raise ValueError("键位方案切换适用于 LARP 增强版。作者版请在键鼠映射中直接更改按键。")
        return self.inputs

    def select_profile(self, ident, expected=None):
        self.input_tools(expected, profiles=True)
        self.settings.select_profile(ident)
        return self.keyboard_view(("larp", "nvidia"))

    def input_tools_view(self):
        scope = self._scope()
        if scope != ("larp", "nvidia"):
            return {"fields": [], "slots": [], "profiles": [], "engine": scope[0], "variant": scope[1],
                    "available": False}
        return self.inputs.status()

    def _story_rows(self):
        return list(story_packs.items(self.paths))

    def _character_rows(self, scope):
        role = protagonist_swap.item(self.paths, scope)
        return role, [*vise.items(self.paths), florinida.item(self.paths)]

    def mods_view(self, *, catalog=True, info=None):
        info = info or self.runtime.info()
        if not info["running"] and (legacy_record(self.paths).is_file() or protagonist_swap.old_menu(self.paths).is_file()):
            self.components.recover()
        capabilities = dict(info["capabilities"])
        if info["engine"] == "kelvaroq":
            return dict(engine="kelvaroq", engineName="Kelvaroq", variant="windows", capabilities=capabilities,
                        folder=None, items=[], unavailableItems=[], tenEight=None, rollbackIds=[],
                        running=info["running"], enabledCount=0, updateCount=0, onDemand=True)
        generic, trainer = capabilities.get("mods"), capabilities.get("trainer")
        if generic or trainer:
            if catalog and trainer and info.get("trainerEnabled") and info.get("trainerReady"):
                self.mods.start_trainer_previews()
            view = self.mods.list()
            if not generic:
                view["items"] = [item for item in view["items"] if item["id"] == "ghst"]
            elif not trainer:
                view["items"] = [item for item in view["items"] if item["id"] != "ghst"]
            if info["engine"] == "darner":
                view["folder"] = str(self.paths.player_for_engine("darner") / "mods")
        else:
            view = {"items": [], "running": info["running"], "folder": None}
        engine = info["engine"]
        variant = info.get("variant") or (self.paths.selected_larp_variant if engine == "larp" else "windows")
        worldsmith = self.worldsmith.item(engine, variant)
        items = [item for item in view["items"]
                 if not (worldsmith["installed"] and worldsmith["enabled"]
                         and item["id"].startswith("manual-") and item["name"].lower() == "worldsmith.dll")]
        unavailable = []
        if engine in ("larp", "vodka"):
            items.append(button_icons.item(self.paths, (engine, variant)))
        scope = (engine, variant)
        if scope in mod_scope.SUPPORTED:
            # These independent status checks only read local files. Merge in catalog order.
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="extension-list") as readers:
                stories = readers.submit(self._story_rows)
                characters = readers.submit(self._character_rows, scope)
                menu = menyoo.item(self.paths)
                undead = club_addons.item(self.paths, club_addons.UNDEAD)
                items.extend(stories.result())
                items.extend((menu, undead))
                role, extra = characters.result()
            position = 1 if items and items[0]["id"] == "ghst" else 0
            items[position:position] = ([role] if role["available"] else []) + extra
        else:
            role = protagonist_swap.item(self.paths, scope)
            for ident,name in ((menyoo.ID,"Menyoo"),(club_addons.UNDEAD,club_addons.NAMES[club_addons.UNDEAD])):
                unavailable.append(dict(id=ident,name=name,enabled=False,available=False,canToggle=False,
                                        description="适用于 VODKA 或 NVIDIA 版 LARP。"))
        if scope == club_addons.SCOPE:
            items.append(dict(xess_cuda.item(self.paths,scope),framePause=info.get("framePause")))
        else:
            unavailable.append(dict(id=xess_cuda.ID,name="XeSS-CUDA",enabled=False,available=False,canToggle=False,
                                    description="当前内核不支持此版外部帧生成，请在画质与性能中选择内核自带的帧生成。" if engine=="vodka" else "需要支持外部帧生成的 NVIDIA 版 LARP 和 RTX 显卡。"))
        if scope in (club_addons.SCOPE,("vodka","nvidia")):
            items.append(club_addons.item(self.paths,club_addons.SWAPPER))
        else:
            unavailable.append(dict(id=club_addons.SWAPPER,name=club_addons.NAMES[club_addons.SWAPPER],
                                    enabled=False,available=False,canToggle=False,description="需要使用支持 DLSS 的显卡。"))
        for ident in radio_tools.ARCHIVES:
            tool = radio_tools.item(self.paths, ident, (engine, variant))
            (items if tool["available"] else unavailable).append(tool)
        if not role["available"]:
            unavailable.append(role)
        view.update(engine=engine, engineName=info["engineName"], capabilities=capabilities, onDemand=component_store.on_demand(self.paths),
                    items=items + [worldsmith], unavailableItems=unavailable,
                    tenEight=None)
        view["variant"] = variant
        view["larpVariant"] = self.paths.selected_larp_variant
        all_mods = view["items"] + unavailable
        components, records = {}, []
        if catalog:
            components, records = self.components.extension_catalog(m["id"] for m in all_mods)
            if not worldsmith["installed"] and not worldsmith["bundled"]:
                worldsmith["downloadIssue"] = self.components.download_issue("worldsmith", records)
        view["rollbackIds"] = ([k for k, c in components.items() if c.get("rollback")] +
                               view.get("rollbackIds", [])) if catalog else []
        active = [m for m in all_mods if m.get("enabled")]
        view["enabledCount"] = len(active)
        shortcuts = {"ghst": ["F4"]}
        if (engine, variant) in mod_scope.SUPPORTED:
            view["auxiliaryHotkeys"] = extension_keys.ghst_shortcuts(self.paths)
        locked=set(continuity.settings(self.paths).get("pins",[]))
        for mod in all_mods:
            ident = mod["id"]
            package = components.get(ident, {})
            if not (mod.get("installed") or mod.get("enabled") or mod.get("bundled")) and package.get("candidate"):
                mod["version"] = package["candidate"]["version"]
            if ident in (protagonist_swap.ID, florinida.ID, "vicetrack", "button-icons", *vise.IDS):
                mod["pinnedDownload"] = True
            if mod.get("downloadBytes") is None:
                mod["downloadBytes"] = (package.get("candidate") or {}).get("size")
            mod["pinned"]=ident in locked
            if mod["pinned"]:mod["update"]=False
            mod["hasUpdate"] = bool(mod.get("installed") or mod.get("bundled") or mod.get("enabled") or mod.get("pinnedDownload") and mod.get("update")) and ident not in locked and bool(mod.get("update") or package.get("versionState") == "update")
            mod["shortcuts"] = mod.get("shortcuts") or shortcuts.get(ident, [mod[k] for k in ("hotkey", "actionHotkey", "firstPersonHotkey")
                                                     if mod.get(k) and mod[k] != "关闭"])
        if catalog:
            rules=delivery.content(self.paths)
            for mod in all_mods:
                note=rules.get("notes",{}).get(mod["id"])
                if note:mod["description"]=note
            addon_checks.annotate(self, view, info, components, records)
        view["updateCount"] = sum(m["hasUpdate"] for m in all_mods if m.get("available") is not False)
        return view

    def _editable_mods(self, ident=None, expected=None):
        self._scope(expected)
        info = self.runtime.info()
        caps = info["capabilities"]
        supported = caps.get("trainer") if ident == "ghst" else caps.get("mods")
        if not supported:
            raise ValueError("该扩展与当前内核不兼容。请先切换到支持它的 LARP 版本。")
        return self.mods

    def set_mod(self, ident, enabled, expected=None, *, refresh=True):
        scope = self._scope(expected)
        changes = []
        if enabled is False and scope in mod_scope.SUPPORTED:
            for row in self.mods_view()["items"]:
                if row.get("enabled") and ident in row.get("requires",[]):
                    raise ValueError("请先关闭依赖此组件的 "+row["name"])
        if enabled is True and scope in mod_scope.SUPPORTED:
            addon_checks.before_toggle(self,ident,scope[0])
        if enabled is True and scope in mod_scope.SUPPORTED and ident in (
                club_addons.UNDEAD, menyoo.ID, "worldsmith", *vise.IDS, *radio_tools.ARCHIVES, *story_packs.DETAILS):
            extension_keys.resolve(self.paths, ident, preview=True)
        if enabled and scope in mod_scope.SUPPORTED:
            playing=story_packs.selected(self.paths)
            if ident in vise.IDS and story_packs.uses_vise(playing):raise ValueError("请先关闭使用新版 VISE 的玩法。")
            if ident==club_addons.UNDEAD and "that-rv-life" in playing:raise ValueError("请先关闭房车生活，两者使用不同版本的运行库。")
            if ident==club_addons.UNDEAD and "vice-jobs" in playing:raise ValueError("请先关闭多职业兼职。")
            if ident==florinida.ID and "patrol-next" in playing:raise ValueError("请先关闭新版巡警。")
        if ident in story_packs.DETAILS:
            with _settings_change():
                story_packs.change(self.paths,ident,enabled)
                if enabled and (ident in ("vice-jobs", "patrol-next", "pool-plus") or ident in story_packs.EXTRA or ident in story_packs.ESTATES):
                    changes = extension_keys.resolve(self.paths, ident)
        elif ident == club_addons.UNDEAD:
            if scope not in mod_scope.SUPPORTED or type(enabled) is not bool:
                raise ValueError("请在 VODKA 或 NVIDIA 版 LARP 中管理丧尸生存。")
            with _operation(self.paths.local):
                if game_running():
                    raise ValueError("请先退出游戏。")
                if enabled:
                    with _settings_change():
                        club_addons.configure(self.paths, True)
                        changes = extension_keys.resolve(self.paths, ident)
                else:
                    club_addons.configure(self.paths, False)
        else:
            self._toggle_mod(ident, enabled, expected)
            if scope in mod_scope.SUPPORTED and enabled:
                with _operation(self.paths.local):
                    if not game_running():
                        changes = extension_keys.resolve(self.paths, ident)
        if refresh:
            return dict(self.mods_view(), keyChanges=changes)

    def _toggle_mod(self, ident, enabled, expected):
        if self._scope(expected)[0] == "kelvaroq":
            raise ValueError("此扩展暂不支持 Kelvaroq。")
        if ident in radio_tools.ARCHIVES:
            radio_tools.configure(self.paths, ident, enabled, self._scope(expected))
        elif ident in ("button-icons", xess_cuda.ID, dlss5.ID, menyoo.ID):
            self._scope(expected)
            self.runtime.edit_visual_mod(ident, enabled)
        elif ident in vise.IDS:
            vise.set_enabled(self.paths, ident, enabled)
        elif ident in (protagonist_swap.ID, florinida.ID):
            self._scope(expected)
            plugin = protagonist_swap if ident == protagonist_swap.ID else florinida
            plugin.set_enabled(self.paths, enabled)
        elif ident == "teneight":
            raise ValueError("当前内核不支持 TenEight。")
        elif ident == "worldsmith":
            self.worldsmith.set_enabled(enabled, *self._scope(expected))
        else:
            self._editable_mods(ident, expected).set_enabled(ident, enabled)

    def open_swapper(self, expected, replace):
        with _operation(self.paths.local):
            return club_addons.open_swapper(self.paths, self._scope(expected), replace=replace)

    def restore_lucia(self, active, expected):
        self._scope(expected)
        if type(active) is not bool:
            raise ValueError("请指定是否修复露西亚的外观。")
        protagonist_swap.set_enabled(self.paths, False, restore=active)
        return self.mods_view()

    def update_menyoo(self, expected):
        if menyoo.ID in continuity.settings(self.paths).get("pins",[]):raise ValueError("请先解除版本锁定。")
        if self._scope(expected) not in mod_scope.SUPPORTED:
            raise ValueError("请在 VODKA 或 NVIDIA 版 LARP 中更新 Menyoo。")
        with _operation(self.paths.local), self.library.launch_guard():
            if game_running():
                raise ValueError("请先退出游戏。")
            menyoo.update_installed(self.paths)
            if menyoo.item(self.paths)["enabled"]:
                extension_keys.resolve(self.paths, menyoo.ID)
        return True

    def _story_rollback(self,args):
        self._scope(args.get("engine"))
        return story_packs.change(self.paths,args.get("id"),True,rollback=True)

    def install_mod(self, ident, expected=None):
        if ident in continuity.settings(self.paths).get("pins",[]):raise ValueError("请先解除版本锁定。")
        if self._scope(expected)[0] == "kelvaroq":
            raise ValueError("此扩展暂不支持 Kelvaroq。")
        if ident in story_packs.DETAILS:
            if self._scope(expected) not in mod_scope.SUPPORTED:raise ValueError("请切换到支持该玩法的内核。")
            story_packs.update(self.paths,ident)
            return self.mods_view()
        if ident == menyoo.ID:
            self._scope(expected)
            self.runtime.edit_visual_mod(ident, True, latest=True)
            with _operation(self.paths.local):
                extension_keys.resolve(self.paths, ident)
            return self.mods_view()
        if ident in ("button-icons", xess_cuda.ID, club_addons.UNDEAD, protagonist_swap.ID, florinida.ID, *vise.IDS):
            return self.set_mod(ident, True, expected)
        if ident == "worldsmith":
            self.worldsmith.install(*self._scope(expected))
        else:
            self._editable_mods(ident, expected).install(ident)
        return self.mods_view()

    def _import_extension_component(self, ident, path, expected):
        engine, variant = self._scope(expected)
        if ident == "teneight":
            raise ValueError("当前内核不支持 TenEight。")
        if ident == "xess-cuda" and (engine, variant) != ("larp", "nvidia"):
            raise ValueError("识别到" + component_store.NAMES[ident] + "，请先切换到 NVIDIA 版 LARP。")
        if ident == "ghst":
            self._editable_mods("ghst", expected)
        self.components.start(ident, "import", path=str(path), wait=True)
        return {"importedId": ident, "message": component_store.NAMES[ident] + "已导入。"}

    def import_mod(self, path, ident, expected=None, parent=None):
        path = component_store.safe_location(Path(path))
        if not path.is_absolute() or not component_store.ordinary(path) or not 0 < path.stat().st_size <= mod_archives.MAX_ARCHIVE:
            raise ValueError("请选择不超过 512 MiB 的本地扩展文件。")
        scope = self._scope(expected)
        if scope[0] == "kelvaroq":
            raise ValueError("Kelvaroq 暂不支持导入扩展。")
        ident = ident or club_addons.identify(path) or radio_tools.identify(path)
        if ident in club_addons.PACKAGES:
            club_addons.install(self.paths, ident, scope, source=path)
            return {"importedId": ident, "message": club_addons.NAMES[ident] + " 已就绪。"}
        if ident in radio_tools.ARCHIVES:
            radio_tools.install(self.paths, ident, scope, source=path, parent=parent)
            return {"importedId": ident, "message": radio_tools.NAMES[ident] + " 已校验并安装，可在扩展页开启。"}
        if not ident and path.suffix.casefold() in mod_archives.FORMATS:
            with mod_archives.open_package(path) as (package, archive, entries):
                packaged = self.components.identify_local_extension(package)
                mod_archives.check_character_plugins(entries)
                if not packaged and "ten_eight/VERSION.txt" in entries:
                    packaged = "teneight"
                if packaged:
                    return self._import_extension_component(packaged, package, expected)
                visual = mod_archives.visual_package(package, entries)
                if visual:
                    return self.import_mod(package, visual, expected)
                # Worldsmith's upstream ZIP also contains a different loader. Only its
                # signed-catalog DLL belongs in the engine's own mods directory.
                smith = [info for name, info in entries.items() if Path(name).name.casefold() == "worldsmith.dll"]
                if len(smith) == 1 and smith[0].file_size <= mod_archives.MAX_LOCAL:
                    with tempfile.TemporaryDirectory() as tmp:
                        dll = Path(tmp) / "worldsmith.dll"
                        dll.write_bytes(archive.read(smith[0]))
                        if self.components.identify_local_extension(dll) == "worldsmith":
                            return self._import_extension_component("worldsmith", dll, expected)
                main, files = mod_archives.local_payload(archive, entries)
                if len(files) == 1 and main.casefold() in ("worldsmith.dll", "ghst-trainer.dll"):
                    with tempfile.TemporaryDirectory() as tmp:
                        plugin = Path(tmp) / main
                        plugin.write_bytes(files[main])
                        return self.import_mod(plugin, None, expected)
                result = self._editable_mods(expected=expected).import_files(main, files)
                return {"importedId": result["importedId"], "message": Path(main).stem + " 已导入。"}
        if not ident:
            if path.suffix.casefold() == ".exe":
                ident = mod_archives.visual_package(path, [])
                if not ident:
                    raise ValueError("这是安装程序。请选择插件压缩包、DLL 或 ASI。")
            else:
                managed = self.components.identify_local_extension(path)
                if managed:
                    return self._import_extension_component(managed, path, expected)
                if path.name.casefold() == "ghst-trainer.dll":
                    return self._import_extension_component("ghst", path, expected)
        if ident == dlss5.ID:
            raise ValueError("旧版已由 DLSS5 Swapper 取代，请导入 v2.2.7-zh 简体中文版原包。")
        if ident in ("button-icons", xess_cuda.ID, menyoo.ID):
            self.runtime.edit_visual_mod(ident, True, source=path)
            if ident == menyoo.ID:
                with _operation(self.paths.local):
                    extension_keys.resolve(self.paths, ident)
            return dict(self.mods_view(), importedId=ident, message={"button-icons":"键鼠图标", "xess-cuda":"XeSS-CUDA",
                        "dlss5":"DLSS 5", "menyoo":"Menyoo"}[ident] + " 已校验并启用。")
        if ident == "worldsmith" or Path(path).name.casefold() == "worldsmith.dll":
            if self.components.identify_local_extension(path) == "worldsmith":
                return self._import_extension_component("worldsmith", path, expected)
            self.worldsmith.install(*self._scope(expected), source=path)
            imported = "worldsmith"
        else:
            imported = self._editable_mods(expected=expected).import_file(path)["importedId"]
        return dict(self.mods_view(), importedId=imported, message=path.stem + " 已导入。")

    def set_dlss5_profile(self, profile, expected):
        self._scope(expected)
        self.runtime.dlss5_profile(profile)
        return self.mods_view()

    def cuda_multiplier(self, value, expected, profile=None):
        self._scope(expected)
        if value is None and profile is None:
            raise ValueError("请选择帧生成倍率或负载模式。")
        self.runtime.edit_visual_mod(xess_cuda.ID, True, multiplier=value, profile=profile)
        return self.mods_view()

    def remove_visual_mod(self, ident, expected):
        self._scope(expected)
        if ident in (*club_addons.PACKAGES,menyoo.ID):
            from launcher import visual_packages
            self._component_guard()
            if self.components.busy():
                raise ValueError("请先等下载完成。")
            with _operation(self.paths.local):
                if game_running():
                    raise ValueError("请先退出游戏。")
                if ident==menyoo.ID:
                    item=menyoo.item(self.paths)
                    if item["enabled"]:
                        raise ValueError("请先关闭 Menyoo。")
                    version=item["version"]
                    archive=component_store.safe_location(menyoo._cache(self.paths,version))
                    if not visual_packages.matches(archive,menyoo.ARCHIVES[version]):
                        raise ValueError("安装包已变化，原文件已保留。")
                    archive.unlink()
                else:
                    if club_addons.item(self.paths,ident)["enabled"]:
                        raise ValueError("请先关闭该扩展。")
                    visual_packages.remove(club_addons.root(self.paths,ident),club_addons.PACKAGES[ident].files)
        else:
            self.runtime.remove_visual_mod(ident)
        return self.mods_view()

    def worldsmith_keys(self, expected, *, restore):
        engine, variant = self._scope(expected)
        if engine != "darner":
            raise ValueError("这套共用键位只适用于 Darner。")
        if restore:
            self.worldsmith.restore_shared_keys(engine, variant)
        else:
            self.worldsmith.apply_shared_keys(engine, variant)
        return self.mods_view()

    def appearance(self):
        current = read_json(self.paths.local / "appearance.json", {})
        return {"icon":current.get("icon","club"),"motion":current.get("motion","system")}

    def save_appearance(self, edits):
        options = {"icon": ("club","game"), "motion": ("system","reduced")}
        if not isinstance(edits,dict) or any(k not in options or v not in options[k] for k,v in edits.items()):
            raise ValueError("外观选项无效，请重新选择。")
        if edits.get("icon") == "game" and not self.art("icon"):
            raise ValueError("请先添加含有封面图片的游戏文件夹。")
        update_json(self.paths.local / "appearance.json", edits)
        return self.appearance()

    def art(self, kind="cover"):
        folder = self.paths.game_dir
        if not folder:
            return None
        art = folder / ("xbs_logo_480.png" if kind=="icon" else "xbs_splash.png")
        if not art.is_file() or art.stat().st_size > 16 * 1024 * 1024:
            return None
        content = art.read_bytes()
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        return "data:image/png;base64," + base64.b64encode(content).decode("ascii")

    def cache_details(self):
        engine, variant = self._scope()
        result = self.cache_tools.status()
        result.update(activeRoot=str(self.paths.cache_for_engine(engine, variant)),
                      lastUse=last_cache_usage(self.paths, engine, variant))
        return result

    def compiled_cache(self, expected, proof=None):
        self._scope(expected)
        result = self.cache_tools.clear_compiled(proof)
        if proof is not None:
            result["summary"] = self.library.cache(refresh=True)
        return result

    def diagnostics(self):
        info = self.library.diagnostics()
        report = crash_reports.latest(self.paths)
        info["crashReport"] = report.name if report else None
        return info

    def open_crash(self):
        report = crash_reports.latest(self.paths)
        if not report:
            raise ValueError("还没有生成崩溃日志。")
        os.startfile(str(report.parent))
        return report.name

    def folder(self, key):
        folders = {"game": self.paths.game_dir, "saves": self.paths.saves, "cache": self.paths.cache_dir,
                   "backups": self.paths.backups, "config": self.paths.storage,
                   "reports": self.paths.local / "reports",
                   "licenses": self.paths.bundle / "licenses",
                   "mods": (self.paths.player_for_engine("darner") / "mods"
                            if self.runtime.selected_engine == "darner" else self.paths.mods_dir)}
        if key == "logs":
            log = self.library.diagnostics().get("logPath")
            folder = Path(log).parent if log else self.paths.local / "logs"
        elif key in folders:
            folder = folders[key]
        else:
            raise ValueError("未知的目录。")
        if not folder or not folder.is_dir():
            raise ValueError("这个文件夹尚未建立。")
        os.startfile(str(folder))
        return True

    def choose_game(self, folder):
        path = Path(folder)
        facts = identity(path) if path.is_absolute() else {}
        if not path.is_absolute() or not (path / "game_scarlett_master.exe").is_file() or facts.get("titleId")!="7952987a" or not facts.get("exe"):
            raise ValueError("这个文件夹里找不到 GTA VI。请选择游戏的安装文件夹，或使用自动查找。")
        update_json(self.paths.config_json, {"game_dir": str(path)})
        return self.game()

    def tune_apply(self, args):
        engine, variant = self._scope(args.get("engine"))
        if self.runtime.info()["running"] or self.update_prompt_blocker():
            raise ValueError("请先退出游戏并等待下载或编译完成。")
        plan = career.tune(self, args.get("goal"))
        if (variant != args.get("variant") or plan["changes"] != args.get("changes")
                or plan["disableXess"] != (args.get("disableXess") is True)):
            raise ValueError("设置或实测数据有变化，请重新查看优化建议。")
        with _settings_change():
            if plan["disableXess"]:
                self.set_mod(xess_cuda.ID, False, engine, refresh=False)
            if plan["changes"]:
                self.save_picture(plan["changes"], expected_engine=engine)
            update_json(self.paths.local / "performance-target.json", {engine: plan["target"]})
        return True

    def run(self, method, args):
        expected = args.get("expectedEngine", args.get("engine"))
        if method=="playerCenter":
            if args.get("op") in ("room","daily","rules"):
                return player_center.run(self,args)
            with self.lock:
                return player_center.run(self,args)
        readers = {"roomPlan":lambda:room_setup.plan(self,args),
                   "restorePreview":lambda:self.library.restore_preview(args.get("id")),
                   "auditKeys":lambda:play_review.key_audit(self),
                   "frameCapture":lambda:frame_capture.capture(self),
                   "review":lambda:play_review.report(self),
                   "finishedScore":lambda:play_review.finished_score(self,args.get("pid")),
                   "playHint":lambda:play_review.watch(self,args.get("pid"),args.get("mark") is True,args.get("details") is True),
                   "switchPreview":lambda:addon_checks.switch_preview(self, expected),
                   "installPlan": lambda:player_tools.installation(self, expected),
                   "players": lambda:player_tools.players(self.player_root),
                   "dashboardDetails": lambda:self.dashboard_details(expected), "home": self.home, "about": self.about, "mods": self.mods_view,
                   "launchProgress": lambda:self.launch_progress(args.get("pid")),
                   "sessionStatus": self.sessions.status,
                   "mapCatalog": lambda:self.world_map.catalog(args.get("refresh") is True),
                   "career": lambda:career.overview(self),
                   "tune": lambda:career.tune(self, args.get("goal")),
                   "plans": self.plans.list, "refreshPlans": self.plans.refresh,
                   "graphicsAdapter": preferred_card,
                   "graphicsFilename": lambda:graphics_filename(self.health.hardware),
                   "mapGPS":lambda:self.world_map.navigate(args.get("id")),
                   "mapPosition": lambda:world_map.position(self.paths),
                   "mapProgress": self.world_map.status,
                   "mapPhone": lambda:world_map.phone(args.get("id")),
                   "mapMark": lambda:self.world_map.status(mark=args["id"], value=args.get("done")),
                   "mapLink": lambda:self.world_map.status(link=args["path"]),
                   "lanStatus": self.lan_status, "lanScan": lambda:lan_rooms.discover(lan_rooms.interfaces()),
                   "lanLookup": lambda:lan_rooms.direct_room(args.get("address"))
                               if args.get("direct") is True else lan_rooms.lookup(args.get("address")),
                   "offlineComponents": self.offline_packs.available,
                   "componentProgress": lambda:self.components.transfer_status()["current"],
                   "downloadStatus": lambda:dict(self.components.transfer_status(), sdk=self.graphics_sdk.transfer_status(),
                                                 engines=self.runtime.packages.transfer_status()),
                   # A foreground install can hold the desktop writer lock while paused.
                   "controlDownload": lambda:self.components.pause(args.get("attempt"), args.get("paused")),
                   "trainerPreviewStatus": self.mods.trainer_preview_status,
                   "kernelStatus": self.kernel_status,
                   "componentStatus": self.components.status, "componentOffer":lambda:self.components.offer(args.get("id")),
                   "componentCheck": lambda:self.components.check(args.get("manual") is True),
                   "legacyImportStatus": self.first_run.status,
                   "waitForSaves": self.first_run.wait_for_saves,
                   "verifyGame": self.health.game, "scanGames": lambda: scan_games(self.paths),
                   "systemInfo":self.system_info,"rescanDevice":lambda: self.system_info(True),
                   "graphicsPreset":lambda: self.picture_preset(args.get("preset"), expected),
                   "performance": lambda:self.performance.overview(args.get("source"),args.get("seconds",60)),
                   "latestPerformance": lambda:self.performance.latest(self._scope(args.get("engine"))[0]),
                   "previewCacheMove":lambda:self.cache_tools.preview(args.get("path")),
                   "cacheTools":self.cache_details,"inputTools":self.input_tools_view,
                   "assistantInfo":self.assistant.view,
                   "searchFaq":lambda:self.assistant.search(args.get("query","")),
                   "game": self.game, "artwork": self.art, "iconArt": lambda:self.art("icon"), "appearance":self.appearance,
                   "usageTerms": self.terms,"updateStatus":self.updates.status,
                   "startUpdateCheck": self.updates.start_check, "updatePromptBlocker": self.update_prompt_blocker,
                   "graphicsSdk": self.graphics_sdk.status,"fsrSdk":self.fidelity.status,
                   "graphics": self.graphics_page, "keyboard": self.keyboard_view,
                   "saves": self.library.saves, "cache": lambda:self.library.cache(refresh=args.get("refresh") is True),
                   "diagnostics": self.diagnostics,
                   "inspectCrash": lambda: crash_reports.inspect_archive(args.get("path")),
                   "logPage":lambda:self.library.log_page(args.get("file"), args.get("before"), args.get("limit", 10)),
                   "runtime": self.runtime.info,
                   "plan": self.runtime.plan}
        if method in readers:
            return readers[method]()
        # Serialize edits even if the user double-clicks in two parts of the UI.
        with self.lock:
            self._dashboard_seed = None
            if method == "recoverSession":
                self.sessions.recover()
                return self.sessions.overview()
            if method in _PLAYER_WRITES or method in ("launch", "launchSafe", "launchNative", "launchCompatible", "lanJoin", "precompile"):
                self.sessions.check_idle()
            if method in ("backup", "restore", "importSave"):
                self.first_run.assert_ready()
            writers = {"componentFolder":lambda:self.component_folder(args.get("directory","")),
                       "installJournal": lambda:player_tools.journal(self, args),
                       "repairEnvironment": lambda:self.repair_environment(expected),
                       "restoreSession": lambda:self.sessions.restore(args),
                       "mapRoute": lambda:self.world_map.set_route(args.get("points"), args.get("previous")),
                       "tuneApply": lambda:self.tune_apply(args),
                       "savePlan": lambda:self.plans.save(args),
                       "importPlan": lambda:self.plans.import_file(args["path"]),
                       "exportPlan": lambda:self.plans.export_graphics(args) if args.get("graphicsOnly")
                                      else self.plans.export(args["id"], args["path"]),
                       "removePlan": lambda:self.plans.remove(args.get("id")),
                       "applyPlan": lambda:self.plans.apply(args),
                       "chooseGame": lambda: self.choose_game(args["directory"]),
                       "lanCreate": lambda:self.lan.create(args.get("name"), args.get("player"), args.get("interface"),
                                                          args.get("publicAddress"), args.get("route")),
                       "storyRollback":lambda:self._story_rollback(args),
                       "coopRoom":lambda:self.lan.cooperative_room(args.get("mode"),args.get("code")),
                       "lanDisband": lambda:self.lan.disband(args.get("id")),
                       "lanJoin": lambda:room_setup.join(self,args),
                       "inspectOfflinePack": lambda:self.offline_packs.inspect(args["path"]),
                       "exportOfflinePack": lambda:self.export_pack(args),
                       "installOfflinePack": lambda:self.install_offline_pack(args),
                       "updateMenyoo": lambda:self.update_menyoo(expected),
                       "prepareVisualExtension": lambda:self.prepare_visual_extension(args.get("id"), expected, args.get("parent")),
                   "openSwapper": lambda:self.open_swapper(expected, args.get("replace")),
                   "openRadioTool": lambda:radio_tools.open_tool(self.paths, args.get("id"), self._scope(expected)),
                   "openViceNet": lambda:vise.open_dashboard(self.paths),
                       "selectKernel": lambda: self._prepare_kernel(args["engine"], select=True),
                       "prepareKernel": lambda: self._prepare_kernel(args["engine"], select=False),
                       "retryLegacyImport": self.first_run.retry,
                       "skipLegacyImport": self.first_run.skip,
                       "setAppearance":lambda:self.save_appearance(args["changes"]),
                       "acceptUsage":lambda:self.accept_terms(args.get("revision")),
                       "installGraphicsSdk":lambda:self.configure_graphics_sdk(complete=args.get("complete") is True,
                                                                                expected=expected),
                       "installStreamline":lambda:self.configure_graphics_sdk(complete=True, expected=expected),
                       "installFsrSdk":lambda:self.configure_fidelity(expected),
                       "sourceAccess":self.source_access,
                       "importGraphicsSdk":lambda:self.import_graphics_sdk(args, expected),
                       "capturePerformance":lambda:self.performance.capture(args.get("source"),args.get("seconds",60)),
                       "createReport":self.health.report, "checkComponents":lambda:self.components.check(True),
                       "componentMode":lambda:self.components.set_mode(args.get("mode")),
                       "componentAction":lambda:self.component_action(args),
                       "componentImport":lambda:self.component_action(args, local=True),
                       "disableLooseD3d":lambda:self.health.graphics_dll(False),
                       "restoreLooseD3d":lambda:self.health.graphics_dll(True),
                       "systemPanel":lambda:open_system_panel(args.get("name")),
                       "setInputOptions":lambda:self.input_tools(expected).save_options(args["changes"]),
                       "manageProfile":lambda:self.input_tools(expected, profiles=True).profiles_action(args),
                       "cleanDriverCache":self.cache_tools.clean_driver,
                       "cleanShaderCache":lambda:self.cache_tools.clean_shaders(),
                       "previewCompiledCache":lambda:self.compiled_cache(expected),
                       "clearCompiledCache":lambda:self.compiled_cache(expected, args.get("proof") or ""),
                       "openCrash":self.open_crash,
                       "applyVram8":lambda:self.apply_vram8_recovery(args, expected),
                       "applyGpuRecovery":lambda:self.apply_gpu_recovery(args, expected),
                       "previewPurgeCache":lambda:self.cache_tools.preview_purge(args["id"]),
                       "purgeDriverCache":lambda:self.cache_tools.purge_driver(args["id"],args["proof"]),
                       "restoreDriverCache":lambda:self.cache_tools.restore_driver(args["id"]),
                       "moveCache":lambda:self.cache_tools.migrate(args["path"], release=args.get("release"),
                                                                     expected=args.get("source")),
                       "cancelCacheMove":self.cache_tools.cancel,
                       "openFolder": lambda: self.folder(args["kind"]),
                       "saveGraphics": lambda: self.save_graphics_page(args, expected),
                       "shaderHeap": lambda: self.shader_heap(args),
                       "setShaderHeap": lambda: self.shader_heap(args, change=True),
                       "saveKeys": lambda: self.save_input_page(args, expected),
                       "selectProfile": lambda: self.select_profile(args["id"],expected),
                       "backup": lambda:self.library.create_backup(args.get("name", ""), args.get("note", "")),
                       "editBackup": lambda:self.library.edit_backup(args["id"], name=args.get("name"), pinned=args.get("pinned"), note=args.get("note")),
                       "setAutoBackup": lambda:self.library.set_auto_backup(args["enabled"]),
                       "importSave":lambda:self.transfer.import_zip(args["path"]),
                       "exportSave":lambda:self.transfer.export(args["id"],args["directory"]),
                       "restore": lambda: self.library.restore_backup(args["id"]),
                       "setTrainer": lambda: self.set_mod("ghst", args["enabled"], expected),
                       "setMod": lambda: self.set_mod(args["id"], args["enabled"], expected),
                       "restoreLucia": lambda: self.restore_lucia(args["active"], expected),
                       "retryTrainerPreviews": lambda: self._editable_mods("ghst", expected).start_trainer_previews(retry=True),
                       "applyWorldsmithKeys": lambda: self.worldsmith_keys(expected, restore=False),
                       "restoreWorldsmithKeys": lambda: self.worldsmith_keys(expected, restore=True),
                       "openMenyooRelease": menyoo.open_release,
                       "installMod": lambda: self.install_mod(args["id"], expected),
                       "setXeSSCudaMultiplier": lambda:self.cuda_multiplier(args.get("multiplier"), expected, args.get("profile")),
                       "setDlss5Profile": lambda:self.set_dlss5_profile(args.get("profile"), expected),
                       "removeVisualMod": lambda:self.remove_visual_mod(args["id"], expected),
                       "importMod": lambda: self.import_mod(args["path"], args.get("id"), expected, args.get("parent")),
                       "checkUpdate": self.updates.check,
                       "installUpdate": lambda: self.install_update(args["token"]),
                       "launch": lambda:self.start_player(expected=expected),
                       "launchSafe": lambda:self.start_player(safe=True, expected=expected),
                       "launchCompatible": lambda:self.start_player(compatibility=True, expected=expected),
                       "launchNative":lambda:self.start_player(native=True, expected=expected),
                       "precompile": lambda:self.start_player(prepare=True, expected=expected)}
            if method not in writers:
                raise ValueError("未知操作。")
            return writers[method]()


def _response_line(msg):
    """An encoding failure must still complete the matching WebView request."""
    try:
        return json.dumps(msg, ensure_ascii=False, default=str, allow_nan=False).encode("utf-8") + b"\n"
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        # The operation may already have succeeded. Do not repeat a write automatically.
        print("Club response encoding failed: " + type(error).__name__, file=sys.stderr)
        fallback = dict(id=msg["id"], ok=False, error="部分数据格式异常，请刷新页面核对当前状态。")
        return json.dumps(fallback).encode("ascii") + b"\n"


def main():
    # The host uses the project directory as the working directory even in the packaged build.
    # Resolve the HTTPS hostname codec before the first parallel release checks.
    codecs.lookup("idna")
    bundle = Path.cwd()
    local_app = Path(os.environ["LOCALAPPDATA"])
    root = Paths.for_user(bundle, local_app)

    def load_player():
        active = Desktop(player_tools.for_player(root))
        if not continuity.settings(active.paths).get("offline"):
            threading.Thread(target=delivery.refresh,args=(active.paths,),daemon=True).start()
        active.player_root = root
        if active.paths != root:
            active.updates = OnlineUpdates(root)
        return active

    while True:
        try:
            app=load_player()
            break
        except continuity.UnavailableStorage as issue:
            import ctypes
            if os.name!="nt" or ctypes.windll.user32.MessageBoxW(None,str(issue),"GTA 6 Club",0x00010035)!=4:
                return
    paths = app.paths
    app.first_run.start()
    output_lock = threading.Lock()

    def answer(data):
        nonlocal app, paths
        req_id = data.get("id")
        try:
            if data.get("method")=="playerCenter" and data["params"].get("op")=="move":
                result=app.run("playerCenter",data["params"])
                app.lan.close()
                app=load_player()
                paths=app.paths
                app.first_run.start()
            elif data.get("method") == "switchPlayer":
                args = data.get("params", {})
                reason = app.update_prompt_blocker()
                if reason:
                    raise ValueError(reason)
                app.sessions.check_idle()
                app.first_run.assert_ready()
                old = player_tools.players(root)
                try:
                    result = player_tools.select_player(root, paths, args.get("id"), args.get("label"))
                    fresh = load_player()
                    fresh.first_run.start()
                except Exception:
                    player_tools.write(root.local / "players.json", old)
                    raise
                app.lan.close()
                app = fresh
                paths = fresh.paths
            else:
                result = app.run(data.get("method"), data.get("params", {}))
            msg = {"id": req_id, "ok": True, "result": result}
        except (ValueError, OSError, RuntimeError, KeyError) as exc:
            msg = {"id": req_id, "ok": False, "error": str(exc)}
        except Exception:
            errors = paths.local / "logs" / "launcher-errors.txt"
            try:
                errors.parent.mkdir(parents=True, exist_ok=True)
                with errors.open("a", encoding="utf-8") as f:
                    f.write("\n" + datetime.now().isoformat() + "\n" + traceback.format_exc())
            except OSError:
                pass
            msg = {"id": req_id, "ok": False, "error": "操作未能完成，请查看启动器错误日志。"}
        line = _response_line(msg)
        with output_lock:
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()

    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = []
        try:
            for line in sys.stdin.buffer:
                if len(line) > 1024 * 1024:
                    continue
                try:
                    msg = json.loads(line)
                    if isinstance(msg, dict) and isinstance(msg.get("id"), int) and isinstance(msg.get("params", {}), dict):
                        pending = [f for f in pending if not f.done()]
                        if msg.get("method") == "switchPlayer" or (msg.get("method")=="playerCenter" and msg.get("params",{}).get("op")=="move"):
                            for f in pending:
                                f.result()
                            answer(msg)
                        else:
                            pending.append(pool.submit(answer, msg))
                except (UnicodeError, ValueError):
                    continue
        finally:
            app.lan.close()


def entry():
    if sys.argv[1:2] == ["--apply-exe-update"]:
        from launcher.online_updates import helper_main
        sys.exit(helper_main(sys.argv[2:]))
    if sys.argv[1:] == ["--mcp"]:
        from launcher.assistant_tools import mcp_main
        sys.exit(mcp_main())
    if sys.argv[1:] == ["--apply-club-update"]:
        from launcher.updates import helper_main
        sys.exit(helper_main())
    main()


if __name__ == "__main__":
    entry()

