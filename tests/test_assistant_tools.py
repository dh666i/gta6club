import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from launcher.assistant_tools import LocalAssistant, MCP, mcp_main, serve, tool_list
from launcher.paths import Paths


class AssistantTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base=Path(temporary.name).resolve()
        self.paths=Paths(base/"config",base/"club",base/"state")
        self.paths.config_json.parent.mkdir(parents=True)
        self.secret="PRIVATE-ACCOUNT-KEY-DO-NOT-EXPORT"
        config={"account":{"access_token":self.secret},"client_key":self.secret,
                "game_dir":str(base/"game"),
                "faqs":[{"question":"<b>帧生成怎么看？</b>","answer":"查看呈现帧率。<br>F9 打开监控。","extra":self.secret},
                        {"question":"如何调整引擎光照","answer":"查看画质。"},
                        {"question":"bad","answer":{"token":self.secret}},"extra invalid"]}
        self.paths.config_json.write_text(json.dumps(config),encoding="utf8")
        self.ai=LocalAssistant(self.paths)

    def request(self,server,identifier,method,params=None):
        msg={"jsonrpc":"2.0","id":identifier,"method":method}
        if params is not None:
            msg["params"]=params
        return server.handle(msg)

    def initialized(self):
        s=MCP(self.ai)
        self.request(s,0,"initialize",{"protocolVersion":"2025-03-26","clientInfo":{"name":"fixture","version":"1"}})
        return s

    def test_guides_are_bundled_searchable_and_distinct_from_config_content(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            for term,page in [("存档","saves"),("改键","keys"),("F4","trainer"),("安装","home")]:
                self.assertEqual(self.ai.search(term)["items"][0]["page"],page)
            visible=self.ai.view()
            self.assertFalse(any("如何调整引擎光照" == it["question"] for it in visible["items"]))
            self.assertTrue(all(set(it)=={"question","answer","page","linkLabel"} for it in visible["items"]))
            self.assertNotIn(self.secret,json.dumps(visible))
            self.assertEqual(self.ai.search("unfindable_qqq")["items"],[])
            with self.assertRaises(ValueError):
                self.ai.search("FAQ",True)
            with self.assertRaises(ValueError):
                self.ai.search("q"*190)
        self.assertFalse(self.paths.local.exists())

    def test_connection_is_copyable_and_does_not_configure_external_clients(self):
        m=self.ai.view()["connection"]
        cfg=json.loads(m["text"])["mcpServers"]["gta6club"]
        self.assertEqual(cfg,{"command":str(self.paths.bundle/"desktop/backend.exe"),"args":["--mcp"]})
        self.assertFalse(self.paths.local.exists())

    def test_initialize_negotiation_tool_capabilities_and_lifecycle(self):
        s=MCP(self.ai)
        self.assertEqual(self.request(s,4,"tools/list")["error"]["code"],-32002)
        resp=self.request(s,5,"initialize",{"protocolVersion":"2024-11-05","clientInfo":{}})["result"]
        self.assertEqual(resp["protocolVersion"],"2024-11-05")
        self.assertEqual(resp["capabilities"],{"tools":{"listChanged":False}})
        self.assertEqual(self.request(s,"list","tools/list")["result"]["tools"],tool_list())
        self.assertIsNone(s.handle({"jsonrpc":"2.0","method":"notifications/initialized"}))
        self.assertEqual(self.request(s,6,"initialize",{"protocolVersion":"unsupported","clientInfo":{}})["result"]["protocolVersion"],"2025-11-25")

    def test_tools_are_whitelisted_have_readonly_annotations_and_no_game_writes(self):
        before=self.paths.config_json.read_bytes()
        server=self.initialized()
        for tool in tool_list():
            self.assertEqual(tool["annotations"]["readOnlyHint"], True)
            self.assertFalse(tool["inputSchema"]["additionalProperties"])
            self.assertNotIn("path",tool["inputSchema"]["properties"])
        for name in ["graphics_settings","game_status","cache_status","diagnostics","search_faq"]:
            result=self.request(server,name,"tools/call",{"name":name,"arguments":{}})["result"]
            self.assertFalse(result.get("isError"))
            data=json.loads(result["content"][0]["text"])
            self.assertNotIn(self.secret,json.dumps(data))
            self.assertNotIn(str(self.paths.config_json.parent),str(data))
        self.assertEqual(before,self.paths.config_json.read_bytes())
        self.assertFalse(self.paths.local.exists())
        self.assertEqual(self.request(server,9,"tools/call",{"name":"launch","arguments":{}})["error"]["code"],-32602)
        for action in ["resources/read","filesystem/read","game/launch"]:
            self.assertEqual(self.request(server,10,action)["error"]["code"],-32601)

    def test_private_log_fields_and_command_injection_arguments_are_excluded(self):
        with patch.object(self.ai.library,"diagnostics",return_value={
            "tail":[self.secret],"logPath":self.secret,"backend":"Streamline","generatedFps":None,
            "presentFps":None,"gameFps":11.2,"updated":"2026-12-08"}), \
             patch.object(self.ai.health,"diagnose",return_value={"findings":[],"logPath":self.secret}):
            self.assertNotIn(self.secret,json.dumps(self.ai.call("diagnostics",{})))
        s=self.initialized()
        err=self.request(s,11,"tools/call",{"name":"system_status","arguments":{"command":self.secret}})["result"]
        self.assertTrue(err["isError"])
        self.assertNotIn(self.secret,str(err))
        with patch.object(self.ai.health,"hardware",return_value={"serial":self.secret,"gpus":[{"name":"GPU","serial":self.secret}],
                                                                 "gameDisk":{"path":self.secret,"free":100}}):
            result=self.ai.call("system_status",{})
            self.assertNotIn(self.secret,str(result))
            self.assertEqual(result["gpus"],[{"name":"GPU"}])

    def test_malformed_request_id_and_oversized_line_do_not_break_stdio(self):
        items=[b"no JSON",json.dumps([{}]).encode(),b"x"*525000,b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
               b'{"jsonrpc":"2.0","method":"notifications/cancelled"}']
        output=io.BytesIO()
        serve(self.ai,io.BytesIO(b"\n".join(items)+b"\n"),output)
        replies=[json.loads(l) for l in output.getvalue().splitlines()]
        self.assertEqual([msg.get("error",{}).get("code") for msg in replies],[-32700,-32600,-32600,None])
        self.assertEqual(replies[-1]["result"],{})
        self.assertEqual(self.request(self.initialized(),True,"ping")["error"]["code"],-32600)

    def test_packaged_mcp_can_be_started_from_an_unrelated_directory(self):
        import sys
        local=self.paths.local.parent/"isolated-appdata"
        from types import SimpleNamespace
        exe=self.paths.bundle/"desktop/backend.exe"
        output=io.BytesIO()
        source=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"clientInfo":{},"protocolVersion":"2025-03-26"}}\n{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"game_status","arguments":{}}}\n'
        with patch.object(sys,"frozen",True,create=True), patch.object(sys,"executable",str(exe)), \
             patch.dict(os.environ,LOCALAPPDATA=str(local)), patch.object(sys,"stdin",SimpleNamespace(buffer=io.BytesIO(source))), \
             patch.object(sys,"stdout",SimpleNamespace(buffer=output)):
            self.assertEqual(mcp_main(),0)
        replies=[json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(replies),2)
        self.assertFalse(json.loads(replies[-1]["result"]["content"][0]["text"])["gameExecutablePresent"])
        self.assertFalse(local.exists())

