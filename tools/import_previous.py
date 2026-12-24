"""Preview or explicitly migrate an existing local collection. Not a network service."""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from launcher.paths import Paths
from launcher.migration import transfer_previous


def main():
    parser=argparse.ArgumentParser(description="复制旧版 GTA 6 Club 使用的游戏设置和本地存档")
    parser.add_argument("--source", type=Path, required=True, help="旧版玩家设置根目录")
    parser.add_argument("--apply", action="store_true", help="确认复制；默认只预览")
    args=parser.parse_args()
    paths=Paths.for_user(ROOT,Path(os.environ["LOCALAPPDATA"]))
    try:
        result=transfer_previous(paths,args.source,apply=args.apply)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError,ValueError) as exc:
        parser.exit(1,str(exc)+"\n")


if __name__=="__main__":
    main()

