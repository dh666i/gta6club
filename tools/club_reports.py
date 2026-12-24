"""Standalone, offline report deduplication. Output only redacted diagnostic aggregates."""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import html
from pathlib import Path
import sys
import webbrowser

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from launcher.crash_reports import inspect_archive


def analyze(files):
    counts=Counter()
    seen=set()
    skipped=duplicates=0
    for path in files:
        try:
            report=inspect_archive(path.resolve())
            sha=hashlib.sha256(path.read_bytes()).digest()
            if sha in seen:
                duplicates+=1
                continue
            seen.add(sha)
            failure=report.get("failure") or {}
            mem=report.get("vramMiB")
            issue=failure.get("kind") or "证据不足"
            if failure.get("menuStallSeconds"):
                issue="地图或菜单停滞后显卡停止响应"
            elif failure.get("fgPresentFailed"):
                issue="帧生成切换后画面提交失败、显卡停止响应"
            if issue in ("未知","未分类","证据不足") and (report.get("videoMemory") or {}).get("overBudgetCount"):
                issue="有超预算记录，原因未定"
            counts[issue,report["club"],report["engine"],report.get("version") or "未知",
                   report.get("gpu") or "未记录",str(round(mem/1024))+" GB" if mem else "未记录"]+=1
        except (ValueError,KeyError,OSError,TypeError,AttributeError):
            skipped+=1
    return counts,duplicates,skipped


def build(files,out):
    counts,duplicates,skipped=analyze(files)
    total=sum(counts.values())
    def table(headers,rows):
        return "<table><thead><tr>"+"".join("<th>"+x+"</th>" for x in headers)+"</tr></thead><tbody>"+"".join(
          "<tr>"+"".join("<td>"+html.escape(str(item))+"</td>" for item in row)+"</tr>" for row in rows)+"</tbody></table>"
    groups=Counter()
    for k,v in counts.items():groups[k[0]]+=v
    text="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Club · 反馈分析</title>
<style>body{font:16px 'Microsoft YaHei';color:#f9eefb;background:#171729;margin:5vw}h1{color:#ffb795}
table{width:100%;border-spacing:0;background:#23233b;border-radius:14px;margin:20px 0}
th,td{text-align:left;padding:12px;border-bottom:1px solid #ffffff14}th{color:#a5e9df}
p{line-height:1.8;color:#cccde0}</style><h1>GTA 6 Club · 崩溃反馈分析</h1>"""
    text+=f"<p>{total} 份有效报告　·　{duplicates} 份重复　·　{skipped} 份无法识别</p>"
    text+=table(["主要线索","份数"],groups.most_common())
    text+="<p>按相同线索、版本和显卡汇总。重复 ZIP 按文件内容去重。报告数量不代表故障发生率。</p>"
    text+=table(["主要线索","Club","内核","内核版本","显卡","显存","份数"],[(*k,v) for k,v in counts.most_common()])
    out.write_text(text+"</html>",encoding="utf-8")
    return total


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("paths",nargs="*",type=Path)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    if not args.paths:
        from tkinter import Tk,filedialog
        root=Tk()
        root.withdraw()
        args.paths=[Path(f) for f in filedialog.askopenfilenames(title="选择一个或多个 Club 崩溃包",filetypes=[("Club 崩溃包","*.zip")])]
        root.destroy()
    if not args.paths:return
    files=[file for path in args.paths for file in (list(path.glob("*.zip")) if path.is_dir() else [path])]
    out=args.output or Path.home() / ("Club反馈分析-"+datetime.now().strftime("%Y%m%d-%H%M%S")+".html")
    build(files,out)
    if not args.output:webbrowser.open(out.resolve().as_uri())
    else:print(out)

if __name__=="__main__":main()

