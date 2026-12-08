"""支持 `python -m wish2board`（等价于已安装的 wish2board 命令）。"""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
