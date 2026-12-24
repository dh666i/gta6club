"""Compare failed launches to the last clean run and restore settings on request."""
import base64
import hashlib
import json
from pathlib import Path
import uuid

from . import component_store, play_plans, play_review, xess_cuda
from .larp_controls import NativeLarpControls
from .paths import atomic_bytes, read_json, track_config_edits
from .runtime import _processes, game_running
from .settings import _bytes, _commit, _Ini, _json_bytes, _object


def _fingerprint(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _config_paths(app):
    """Resolve backup IDs from known adapters, never from a path supplied by a journal."""
    paths = app.paths
    files = {paths.engine_config, paths.settings_json, paths.shared_settings, paths.controls,
             paths.profiles, app.plans.active, app.world_map.route_file, xess_cuda.prefs(paths)}
    for engine, variants in play_plans.ENGINES.items():
        for variant in variants:
            files.add(app._picture_preference(engine, variant))
            adapters = [app._settings_for(engine, variant)]
            if engine == "larp":
                adapters.append(NativeLarpControls(paths, variant))
            elif engine == "vodka":
                adapters.append(app._keyboard_settings_for(engine, variant))
            for obj in adapters:
                files.update(v for k, v in vars(obj).items() if isinstance(v, Path) and k in {
                    "controls_path", "work_vehicle_path", "flight_path", "picture_path", "menu_path", "file", "bindings",
                    "picture", "native_picture", "mouse_file"})
    return {path: hashlib.sha256(str(path).encode()).hexdigest() for path in files}


def _merge_config(path, original, applied, current):
    """Undo only our own writes when rolling back an interrupted restore."""
    if current is None or applied is None or path.suffix not in (".json", ".ini", ".toml"):
        return current, True
    is_ini = path.suffix in (".ini", ".toml")
    def values(raw):
        return _Ini(raw).values() if is_ini else _object(raw, {}, path.name)
    try:
        before, written, now = map(values, (original, applied, current))
    except ValueError:
        return current, True
    document = _Ini(current) if is_ini else None
    missing = object()
    conflict = False
    changed = False
    for key in before.keys() | written.keys():
        old, applied_value, live = (v.get(key, missing) for v in (before, written, now))
        if old == applied_value or old == live:
            continue
        if live != applied_value:
            conflict = True
            continue
        if is_ini:
            document.set(*key, None if old is missing else old, exact_section=True)
        elif old is missing:
            now.pop(key, None)
        else:
            now[key] = old
        changed = True
    if not changed:
        return current, conflict
    return (document.encode() if is_ini else _json_bytes(current, now)), conflict


class _ConfigUndo(list):
    """Flush the old bytes and allowed new fingerprints before each config replace."""
    def __init__(self, owner, pending):
        super().__init__()
        self.owner = owner
        self.files = pending["files"]
        self.ids = _config_paths(owner.app)

    def before_write(self, path, before, after):
        if path not in self.ids:
            raise ValueError("此设置暂时无法安全还原：" + path.name)
        key = self.ids[path]
        if key not in self.files:
            raw = base64.b64encode(before).decode("ascii") if before is not None else None
            self.files[key] = {"original": raw, "written": []}
        self.files[key]["written"].append(_fingerprint(after))
        if path.suffix in (".ini", ".json"):
            self.files[key]["applied"] = base64.b64encode(after).decode("ascii")
        self.owner.save()

    def restore(self, engine_only=False):
        errors = []
        paths = {value: key for key, value in self.ids.items()}
        for key, backup in reversed(list(self.files.items())):
            path = paths.get(key)
            if path is None:
                raise ValueError("资料目录发生变化，请恢复原目录后重试。")
            if (path == self.owner.app.paths.engine_config) != engine_only:
                continue
            before = backup["original"]
            original = base64.b64decode(before, validate=True) if before is not None else None
            current = _bytes(path)
            if current == original:
                continue
            if _fingerprint(current) not in backup["written"]:
                applied = backup.get("applied")
                desired = base64.b64decode(applied, validate=True) if applied else None
                original, conflict = _merge_config(path, original, desired, current)
                if conflict:
                    errors.append(path.name)
            _commit([(path, current, original)])
        return errors


def _groups(old, new):
    """A row is a reversible change. Never attribute a crash solely to a difference."""
    if not old or not new:
        return []
    rows = []
    if (old["engine"], old["variant"]) != (new["engine"], new["variant"]):
        return [dict(key="engine", label="运行内核", before=old["engine"].upper(), after=new["engine"].upper())]
    if old["core"] != new["core"]:
        rows.append(dict(key="core", label="内核版本", before=old["version"], after=new["version"]))
    for key in sorted(set(old["mods"]) | set(new["mods"])):
        before, after = bool(old["mods"].get(key)), bool(new["mods"].get(key))
        if before != after:
            rows.append(dict(key="mod/" + key, label=key, before=before, after=after))
    if old.get("xess") and new.get("xess") and old["xess"] != new["xess"]:
        def option(cfg):
            mode = {"stable": "低负载", "quality": "画质优先", "auto": "自动"}
            return cfg["multiplier"] + " · " + mode.get(cfg["profile"], cfg["profile"])
        rows.append(dict(key="xess", label="XeSS-CUDA", before=option(old["xess"]), after=option(new["xess"])))
    fields = play_plans._graphics_fields(new["engine"], new["variant"])
    for field in fields:
        key = field["key"]
        before, after = old["graphics"].get(key), new["graphics"].get(key)
        if key not in old["graphics"] or key not in new["graphics"]:
            continue
        if key == "perf_overlay" and new["engine"] == "larp":
            before, after = (("1" if v else "0") if type(v) is bool else v for v in (before, after))
        if before != after:
            options = {o["value"]: o["label"] for o in field.get("options", [])}
            rows.append(dict(key="graphics/" + key, label=field["label"],
                             before=options.get(before, before), after=options.get(after, after)))
    def keys(plan):
        return {(row["scene"], row["key"]): (row.get("inherit"), row.get("value")) for row in plan.get("keyboard", [])}
    a, b = keys(old), keys(new)
    count = sum(a.get(key) != b.get(key) for key in set(a) | set(b))
    if count:
        rows.append(dict(key="keyboard", label="键鼠映射", before="上次键位", after=f"{count} 项改动"))
    return rows


class PlaySessions:
    def __init__(self, app):
        self.app = app
        self.runtime = app.runtime
        self.path = app.paths.local / "play-sessions.json"
        self.state = {}
        self.loaded = False
        self.error = ""
        self.active_here = None
        self.runtime.session_finished = self.finish
        self.recover()

    def save(self, state=None):
        updated = self.state if state is None else state
        with track_config_edits(None):
            atomic_bytes(self.path, json.dumps(updated, ensure_ascii=False, separators=(",", ":")).encode())
        self.state = updated

    def _core(self, engine):
        ident = self.runtime.package_id(engine) or "larp"
        row = component_store.choices(self.app.paths).get("items", {}).get(ident, {})
        return row.get("active", component_store.BASE)

    def capture(self):
        plan = self.app.plans.capture("上次正常设置", ("graphics", "keyboard", "mods"), local=True)
        plan["core"] = self._core(plan["engine"])
        plan["version"] = self.runtime._engine(plan["engine"]).get("version") or "内置版本"
        active = read_json(self.app.plans.active, {})
        plan["activePlan"] = active if active.get("engine") == plan["engine"] else {}
        return plan

    def overview(self):
        state = self.state
        issue = state.get("failure", {})
        stable = state.get("stable") or {}
        supported = stable.get("engine") in self.app.paths.available_engines
        pending = state.get("pending", {})
        return dict(recoveryError=self.error, externalChanges=state.get("externalChanges"), pending=bool(pending),
                    changes=issue.get("rows", []) if supported else [], restored=issue.get("restored", []), crash=issue.get("id"),
                    crashDetail={k: issue.get(k) for k in ("engine", "version", "reason", "report",
                                                           "failure", "videoMemory", "variant", "watchdog",
                                                           "stallSeconds", "gpu", "vramMiB", "mapMode", "mapRecovery")
                                 if issue.get(k) is not None},
                    canRestore=bool(issue and supported), last=state.get("last"))

    def status(self):
        self.recover()
        return self.overview()

    def check_idle(self):
        if self.state.get("pending"):
            self.recover()
            if self.state.get("pending", {}).get("patch"):
                raise ValueError(self.error or "请等待设置还原完成。")

    def _replacement(self, key):
        stable = self.state.get("stable")
        failure = self.state.get("failure", {})
        if not stable or not failure or stable.get("engine") not in self.app.paths.available_engines:
            raise ValueError("还没有对应的正常游玩记录。")
        if key == "all":
            restore = dict(stable)
            restore["mods"] = dict(stable["mods"])
            for row in failure["rows"]:
                if row["key"].startswith("mod/"):
                    restore["mods"].setdefault(row["key"][4:], False)
            return restore
        row = next((item for item in failure["rows"] if item["key"] == key), None)
        if not row:
            raise ValueError("请重新选择排查项。")
        patch = {name: stable[name] for name in ("engine", "variant")}
        if key == "engine":
            return patch
        if self.app._scope() != (stable["engine"], stable["variant"]):
            raise ValueError("请重新查看当前内核的排查项目。")
        if key.startswith("mod/"):
            ident = key[4:]
            patch["mods"] = {ident: stable["mods"].get(ident, False)}
            if ident == xess_cuda.ID and stable.get("xess"):
                patch["xess"] = stable["xess"]
        elif key.startswith("graphics/"):
            patch["graphics"] = {key[9:]: stable["graphics"][key[9:]]}
        elif key == "keyboard":
            patch.update(layout=stable["layout"], keyboard=stable["keyboard"])
        elif key == "xess":
            patch.update(xess=stable["xess"], mods={xess_cuda.ID: True})
        elif key == "core":
            patch["core"] = stable["core"]
        else:
            raise ValueError("请重新选择排查项。")
        return patch

    def _apply(self, pending, patch):
        app = self.app
        engine, variant = patch["engine"], patch["variant"]
        if engine not in app.paths.available_engines or variant != app.paths.selected_larp_variant:
            raise ValueError("该设置与本机显卡版本不匹配。")
        undo = _ConfigUndo(self, pending)
        if "core" in patch and patch["core"] != self._core(engine):
            pending["previousCore"] = self._core(engine)
            self.save()
            app.components.select_installed_engine(self.runtime.package_id(engine) or "larp", patch["core"])
        if self.runtime.selected_engine != engine:
            with track_config_edits(undo):
                self.runtime.select_engine(engine)
        sections = set(patch).intersection(play_plans.SECTIONS)
        changes = app.plans._changes(patch, sections, local=True)
        with track_config_edits(undo):
            if changes["graphics"]:
                app.save_picture(changes["graphics"], expected_engine=engine)
            if changes["keyboard"]:
                app.save_keyboard(changes["keyboard"], engine, variant, patch["layout"])
            if "activePlan" in patch:
                atomic_bytes(app.plans.active, json.dumps(patch["activePlan"], ensure_ascii=False).encode())
        for ident, enabled in sorted(changes["mods"].items(), key=lambda item: item[1]):
            pending["switches"].append([ident, not enabled])
            self.save()
            app.set_mod(ident, enabled, engine, refresh=False)
        if patch.get("xess") and (patch["xess"] != changes.get("oldXess") or xess_cuda.ID in changes["mods"]):
            pending["oldXess"] = changes["oldXess"]
            self.save()
            self.runtime.edit_visual_mod(xess_cuda.ID, True, **patch["xess"])

    def _undo(self, pending):
        patch = pending.get("patch")
        if not patch:
            return
        engine = patch["engine"]
        undo = _ConfigUndo(self, pending)
        if pending["switches"] or pending.get("oldXess"):
            self.app._scope(engine)
            items = play_plans._mods(self.app, True)
            if pending.get("oldXess") and items.get(xess_cuda.ID, {}).get("enabled"):
                self.runtime.edit_visual_mod(xess_cuda.ID, True, **pending["oldXess"])
            for ident, enabled in reversed(pending["switches"]):
                if ident not in items or bool(items[ident].get("enabled")) != enabled:
                    self.app.set_mod(ident, enabled, engine, refresh=False)
            pending["switches"] = []
            pending.pop("oldXess", None)
            self.save()
        conflicts = undo.restore()
        if pending.get("previousCore"):
            self.app.components.select_installed_engine(self.runtime.package_id(engine) or "larp", pending["previousCore"])
        conflicts.extend(undo.restore(engine_only=True))
        if conflicts:
            self.state["externalChanges"] = "保留了被其他程序修改的 " + "、".join(conflicts)

    def _abort(self):
        pending = self.state.get("pending")
        if pending:
            self._undo(pending)
            self.save({key: value for key, value in self.state.items() if key != "pending"})

    def launch(self):
        with self.app.lock:
            if not self.loaded or self.state.get("pending"):
                raise ValueError(self.error or "请等待上一局结束。")
            self.runtime.launch_phase = "正在记录本局设置"
            try:
                snapshot = self.capture()
            except (OSError, ValueError, KeyError, RuntimeError):
                # Optional diagnostic data must not prevent an ordinary launch.
                snapshot = None
            tag = uuid.uuid4().hex
            state = dict(self.state, pending=dict(id=tag, snapshot=snapshot))
            state.pop("externalChanges", None)
            self.save(state)
            self.runtime.session_tag = self.active_here = tag
            try:
                changes = _groups(state.get("stable"), snapshot)
                self.runtime.session_diagnostics = dict(fields=[row["key"] for row in changes])
                record = self.runtime.launch()
                play_review.record_settings(self.app.paths, record, snapshot)
                play_review.key_snapshot(self.app,record)
                return record
            except Exception:
                self.active_here = None
                if not game_running():
                    self._abort()
                raise
            finally:
                self.runtime.session_tag = self.runtime.session_diagnostics = None

    def finish(self, record):
        with self.app.lock:
            pending = self.state.get("pending")
            if not pending or pending["id"] != record.get("sessionTag"):
                return
            self.active_here = None
            try:
                self._finalize(record, pending)
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                self.error = "恢复设置未完成：" + str(exc)

    def _finalize(self, record, pending):
        state = self.state.copy()
        status, setup = record["status"], pending["snapshot"]
        state["last"] = dict(engine=record.get("engine") or (setup or {}).get("engine"), plan=record.get("planName"),
                             status=status, ended=record.get("ended"))
        if status == "failed":
            state["failure"] = dict(id=pending["id"], rows=_groups(state.get("stable"), setup),
                                    reason=record.get("crashMessage"), report=record.get("crashReport"),
                                    engine=record.get("engine"), version=record.get("coreVersion"),
                                    variant=record.get("variant"), watchdog=record.get("watchdog"),
                                    stallSeconds=record.get("stallSeconds"), gpu=record.get("crashGpu"),
                                    vramMiB=record.get("crashVramMiB"),
                                    mapMode=record.get("mapMode"), mapRecovery=record.get("mapRecovery"),
                                    failure=record.get("crashDetail"), videoMemory=record.get("videoMemory"))
        elif status == "completed":
            from .continuity import after_exit
            after_exit(self.app)
            # GPU recovery only tests the launch overrides, not the saved profile.
            if not record.get("gpuRecovery"):
                from .insights import remember
                remember(self.app, record)
                if setup:
                    state["stable"] = setup
            state.pop("failure", None)
        state.pop("pending")
        self.save(state)
        self.error = ""

    def recover(self):
        with self.app.lock:
            try:
                if not self.loaded:
                    self.state = read_json(self.path, {})
                    if self.state.get("failure"):
                        from .crash_reports import previous_hang
                        self.state["failure"] = previous_hang(self.app.paths, self.state["failure"])
                    self.loaded = True
                    self.error = ""
                pending = self.state.get("pending")
                if not pending or self.active_here:
                    return
                processes = _processes()
                if not processes:
                    self.runtime.recover_crash()
                record = self.runtime._session(processes)
                if processes or record.get("status") == "running":
                    return
                if not pending.get("patch") and record.get("sessionTag") == pending["id"]:
                    self.finish(record)
                else:
                    self._abort()
                    self.error = ""
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                self.error = "恢复设置未完成：" + str(exc)

    def restore(self, args):
        failure = self.state.get("failure", {})
        if not args.get("id") or args["id"] != failure.get("id"):
            raise ValueError("上次游戏记录已变化，请重新查看。")
        if self.state.get("pending"):
            raise ValueError("请先等待游戏结束。")
        reason = self.app.update_prompt_blocker()
        if reason:
            raise ValueError(reason)
        key = args.get("key")
        patch = self._replacement(key)
        pending = dict(id=uuid.uuid4().hex, patch=patch, files={}, switches=[])
        self.save(dict(self.state, pending=pending))
        try:
            self._apply(pending, patch)
            updated = self.state.copy()
            updated.pop("pending")
            if key == "all":
                updated.pop("failure")
            else:
                restored = failure.get("restored", [])
                if key not in restored:
                    updated["failure"] = dict(failure, restored=[*restored, key])
            self.save(updated)
        except Exception:
            self._abort()
            raise
        return self.overview()
