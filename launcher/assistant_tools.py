"""Offline help and the local MCP stdio endpoint for GTA 6 Club."""

import json
import os
from pathlib import Path
import re
import sys

from . import __version__
from .health import Health, identity
from .library import Library
from .paths import Paths
from .runtime import Runtime, game_running
from .settings import Settings


_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
_GUIDES = (
    ("第一次使用，怎样开始游戏？", "在「游戏面板」选择游戏所在的文件夹，再点「开始游戏」。请选择解压或安装后的游戏目录，里面应当有 .rpf 文件和 game_scarlett_master.exe。",
     "home", "回到首页", "安装 添加 开始 选择目录 game folder install"),
    ("怎样切换运行内核？", "Club 默认使用 LARP。VODKA 需要 NVIDIA RTX 或 Radeon RX 6000 系列及更新显卡，显存至少 8 GB。AMD 支持仍在测试。在「游戏面板」点击内核名称即可下载并校验。各内核共用本地存档，分别保存画质、键位和缓存。",
     "home", "选择内核", "内核 切换 下载 VODKA LARP"),
    ("游戏打不开，怎样检查文件？", "先检查游戏文件。如果列表中有缺失或大小异常的项目，请从你自己的安装来源恢复对应文件，再检查一次。",
     "verify", "检查游戏文件", "打不开 损坏 崩溃 闪退 缺少 exe missing verify crash"),
    ("画面卡顿，先调哪一项？", "到「画质与性能」降低一级分辨率，再试同一场景。想看帧生成的效果，可在「检测与诊断」查看实测帧率。内核记录了显示帧率时，Club 会一并列出。",
     "graphics", "打开画面设置", "卡 慢 掉帧 性能 帧数 帧率 分辨率 DLSS FSR FPS stutter"),
    ("怎样备份进度，或把进度带到另一台电脑？", "退出游戏，在「存档」中备份当前进度。要换电脑，导出这份备份，在另一台电脑导入并选择还原。还原前会另存一份当前进度。",
     "saves", "打开存档", "找回 存档 进度 还原 备份 保存 拷贝 save backup"),
    ("怎样改键，或设置鼠标灵敏度？", "打开「键鼠映射」，点图上要改的键，再按下新键并保存。能分别设置步行和驾驶的内核还会显示场景选择。在鼠标页可调整转身速度。",
     "keys", "打开操作设置", "操作 键盘 鼠标 键位 灵敏度 按键 keyboard mouse"),
    ("连上手柄后怎样切换？", "在 NVIDIA 版 LARP 的「键鼠映射」选择「手柄」，将输入方式改为手柄或自动识别。也可以选择 Xbox 或 PlayStation 提示图标。",
     "keys", "打开操作设置", "手柄 控制器 蓝牙 USB Xbox PlayStation DualSense controller"),
    ("怎样开启修改器？", "退出游戏，在「游戏扩展」启用当前内核支持的 GHST。下次进游戏可用 F4 打开或收起菜单。",
     "trainer", "打开扩展", "扩展 模组 修改器 mod trainer GHST F4"),
    ("游戏占用的缓存能换个位置吗？", "退出游戏，在侧栏的「编译缓存」选择新的存放位置。Club 会先复制并核对文件，再切换位置。升级内核后，首次游玩可能需要重新预热。",
     "cache", "管理缓存", "磁盘 空间 迁移 缓存 着色器 编译 cache disk"),
    ("怎样查看游戏是否变得更流畅？", "从 Club 打开游戏，进入你想比较的场景，游玩一段时间并正常退出。在性能记录里保存这次成绩。更改画面设置后，在同一场景再记录一次，便可比较。",
     "performance", "查看性能记录", "结果 性能记录 帧率 成绩 快照 对比 FPS benchmark"),
)


def _words(text):
    found = set(re.findall(r"[a-z0-9]+", text.casefold()))
    for chunk in re.findall(r"[\u3400-\u9fff]+", text):
        if len(chunk) == 1:
            found.add(chunk)
        else:
            found.update(chunk[i:i+2] for i in range(len(chunk)-1))
    return found


def _fields(obj, keys):
    return {k: obj[k] for k in keys if isinstance(obj, dict) and k in obj}


class LocalAssistant:
    def __init__(self, paths):
        self.paths = paths
        self.health = Health(paths)
        self.library = Library(paths)
        self.settings = Settings(paths)
        self.runtime = Runtime(paths)

    def _items(self):
        return [{"question":q, "answer":a, "page":page, "linkLabel":label}
                for q, a, page, label, _ in _GUIDES]

    def search(self, query="", limit=8):
        if not isinstance(query, str) or len(query) > 160 or type(limit) is not int or not 1 <= limit <= 25:
            raise ValueError("搜索词最多 160 字，结果数量应为 1 至 25。")
        query = query.strip().casefold()
        items = self._items()
        if not query:
            return {"items":items[:limit],"query":query}
        terms = _words(query)
        def score(item, keywords):
            q, a, keys = item["question"].casefold(), item["answer"].casefold(), keywords.casefold()
            return (24 * int(query in q) + 16 * int(query in keys) + 10 * int(query in a)
                    + 4 * len(terms & _words(q)) + 3 * len(terms & _words(keys)) + len(terms & _words(a)))
        ranked = [(score(item, guide[-1]), idx, item) for idx,(item,guide) in enumerate(zip(items,_GUIDES))]
        ranked.sort(key=lambda hit: (-hit[0],hit[1]))
        return {"items":[item for sc,_,item in ranked if sc > 0][:limit], "query":query}

    def view(self):
        command = str((self.paths.bundle / "desktop" / "backend.exe").resolve())
        config = {"mcpServers":{"gta6club":{"command":command,"args":["--mcp"]}}}
        names = [name for name,_ in _TOOLS]
        return {"items":self._items(), "tools":names,
                "connection":{"name":"gta6club","transport":"stdio","command":command,
                              "args":["--mcp"],"config":config,
                              "text":json.dumps(config,ensure_ascii=False,indent=2)}}

    def game_status(self):
        root = self.paths.game_dir
        ident = identity(root)
        engines = self.runtime.engines()
        core = next(item for item in engines["items"] if item["id"] == engines["selected"])
        return {"launcherVersion":"v"+__version__,"gameDirectorySelected":bool(root), "gameRunning":game_running(),
                "gameExecutablePresent":bool(root and (root/"game_scarlett_master.exe").is_file()),
                "gameVersion":ident.get("version"),"gameTitleId":ident.get("titleId"),
                "engine":core["id"],"kernelVersion":core["version"],"kernelPresent":core["ready"]}

    def hardware_status(self):
        result = self.health.hardware()
        view = _fields(result, ("os","cpu","cores","threads","vcpp","hags","power","media"))
        for key, fields in [("memory",("total","available","commitLimit")),("display",("width","height","hz")),
                            ("gameDisk",("total","free")),("cacheDisk",("total","free"))]:
            view[key] = _fields(result.get(key),fields)
        view["gpus"] = [_fields(g,("name","driver","vram")) for g in result.get("gpus",[]) if isinstance(g,dict)]
        return view

    def cache_status(self):
        result = self.library.cache()
        view = _fields(result,("bytes","count","incomplete"))
        view["categories"] = [_fields(c,("id","name","bytes","count")) for c in result["categories"]]
        return view

    def diagnostics_status(self):
        diagnostics = _fields(self.library.diagnostics(),("gameFps","presentFps","generatedFps","updated","backend"))
        report = self.health.diagnose()
        diagnostics["findings"] = [_fields(f,("title","detail")) for f in report.get("findings",[])]
        return diagnostics

    def call(self, name, arguments):
        if not isinstance(arguments, dict):
            raise ValueError("工具参数应为 JSON 对象。")
        if name == "search_faq":
            if set(arguments) - {"query","limit"}:
                raise ValueError("FAQ 搜索参数无效。")
            return self.search(arguments.get("query",""),arguments.get("limit",8))
        if arguments:
            raise ValueError("此工具无需参数。")
        if name == "game_status":
            return self.game_status()
        if name == "graphics_settings":
            # Expose only the settings editor's documented fields.
            if self.paths.selected_engine == "vodka":
                from .vodka import VodkaSettings
                return VodkaSettings(self.paths).graphics()["values"]
            if self.paths.selected_engine == "kelvaroq":
                from .kelvaroq import KelvaroqSettings
                return KelvaroqSettings(self.paths).graphics()["values"]
            if self.paths.selected_engine == "darner":
                from .darner import DarnerSettings
                return DarnerSettings(self.paths).graphics()["values"]
            if self.paths.selected_larp_variant == "amd":
                from .amd_settings import AmdSettings
                return AmdSettings(self.paths).graphics()["values"]
            return self.settings.graphics()["values"]
        if name == "system_status":
            return self.hardware_status()
        if name == "cache_status":
            return self.cache_status()
        if name == "diagnostics":
            return self.diagnostics_status()
        raise ValueError("未知的本地工具。")


_TOOLS = (
    ("game_status","读取本机游戏、标题清单和内核的版本与就绪状态。"),
    ("graphics_settings","读取游戏当前使用的分辨率、帧率和画面选项。"),
    ("system_status","读取操作系统、CPU、显卡、内存和磁盘余量。"),
    ("cache_status","读取着色器与管线缓存的分类计数及空间用量。"),
    ("diagnostics","读取已记录的帧率指标和本地错误分类。"),
    ("search_faq","搜索 GTA 6 Club 随附的玩家指南。"),
)


def tool_list():
    out=[]
    for name,description in _TOOLS:
        schema={"type":"object","properties":{},"additionalProperties":False}
        if name=="search_faq":
            schema["properties"]={"query":{"type":"string","maxLength":160},
                                  "limit":{"type":"integer","minimum":1,"maximum":25}}
        out.append({"name":name,"description":description,"inputSchema":schema,
                    "annotations":{"readOnlyHint":True,"destructiveHint":False,"openWorldHint":False}})
    return out


def _error(request_id, code, message):
    return {"jsonrpc":"2.0","id":request_id,"error":{"code":code,"message":message}}


class MCP:
    def __init__(self, assistant):
        self.assistant = assistant
        self.initialized = False

    def handle(self,msg):
        if (not isinstance(msg,dict) or msg.get("jsonrpc")!="2.0"
                or not isinstance(msg.get("method"),str)):
            return _error(None,-32600,"Invalid Request")
        has_id = "id" in msg
        req_id = msg.get("id")
        if has_id and type(req_id) not in (str,int):
            return _error(None,-32600,"Invalid request ID")
        if not has_id:
            return None
        method=msg["method"]
        params=msg.get("params",{})
        if not isinstance(params,dict):
            return _error(req_id,-32602,"Invalid params")
        if method=="initialize":
            if not isinstance(params.get("protocolVersion"),str) or not isinstance(params.get("clientInfo"),dict):
                return _error(req_id,-32602,"Invalid initialize parameters")
            version=params["protocolVersion"]
            result={"protocolVersion":version if version in _PROTOCOLS else _PROTOCOLS[0],
                    "capabilities":{"tools":{"listChanged":False}},
                    "serverInfo":{"name":"gta6club","title":"GTA 6 Club","version":__version__}}
            self.initialized=True
        elif method=="ping":
            result={}
        elif not self.initialized:
            return _error(req_id,-32002,"Server not initialized")
        elif method=="tools/list":
            result={"tools":tool_list()}
        elif method=="tools/call":
            name=params.get("name")
            if not isinstance(name,str) or name not in dict(_TOOLS):
                return _error(req_id,-32602,"Unknown or invalid tool")
            try:
                value=self.assistant.call(name,params.get("arguments",{}))
            except (KeyError, ValueError, OSError, RuntimeError):
                # Never reflect filesystem paths, provider tokens or exception text to an MCP client.
                result={"isError":True,"content":[{"type":"text","text":"本地读取失败，请检查输入或启动器配置。"}]}
            else:
                result={"content":[{"type":"text","text":json.dumps(value,ensure_ascii=False,allow_nan=False)}]}
        else:
            return _error(req_id,-32601,"Method not found")
        return {"jsonrpc":"2.0","id":req_id,"result":result}


def serve(assistant, reader, writer):
    server=MCP(assistant)
    limit=512*1024
    while True:
        line=reader.readline(limit+1)
        if not line:
            break
        if len(line)>limit:
            while not line.endswith(b"\n"):
                line=reader.readline(limit+1)
                if not line:
                    break
            response=_error(None,-32600,"Message too large")
        else:
            try:
                message=json.loads(line)
            except (UnicodeError,ValueError):
                response=_error(None,-32700,"Parse error")
            else:
                response=server.handle(message)
        if response is not None:
            writer.write(json.dumps(response,ensure_ascii=False).encode("utf-8")+b"\n")
            writer.flush()


def mcp_main():
    bundle = (Path(sys.executable).resolve().parent.parent if getattr(sys,"frozen",False)
              else Path(__file__).resolve().parent.parent)
    local = Path(os.environ["LOCALAPPDATA"])
    paths=Paths.for_user(bundle,local)
    serve(LocalAssistant(paths),sys.stdin.buffer,sys.stdout.buffer)
    return 0

