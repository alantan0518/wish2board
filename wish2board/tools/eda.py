"""eda.* —— 封装嘉立创EDA专业版 CLI（lceda-pro / easyeda-pro）。

设计要点（均来自官方 CLI Skill 的实测经验，必须遵守）：
    1. 运行时从本机 --help 发现命令，绝不靠模型记忆
    2. Source API 写入是【异步生效】的：返回 ok 仅表示已写入 Source 数据，
       网表/DRC/区域查询等接口异步刷新，通常需等约 1 秒 → 必须插屏障
    3. 每次调用都要检查返回值的 ok 字段 + 磁盘产物，不能只看退出码
    4. 浏览器版不支持 CLI；只有专业版桌面客户端（v4.1.70+）才有
    5. 工程路径必须纯英文短路径、不含空格

⚠️ 本模块是"手"，所有决策在 Agent 核心；本模块不做任何智能判断。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import SOURCE_API_BARRIER_SECONDS, Config


class EDAError(RuntimeError):
    pass


@dataclass
class CLIDetect:
    """客户端探测结果（对应官方 detect-easyeda-cli 脚本的输出）。"""

    found: bool
    executable: str | None = None
    edition: str | None = None        # lceda-pro（国内）/ easyeda-pro（国际）
    version: str | None = None
    on_path: bool = False
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.found,
            "executable": self.executable,
            "edition": self.edition,
            "version": self.version,
            "on_path": self.on_path,
            "note": self.note,
        }


# 官方 detector 脚本的候选安装路径（Windows 优先，其次 macOS/Linux）
_WINDOWS_CANDIDATES = [
    r"C:\Program Files\lceda-pro\bin\lceda-pro.exe",
    r"C:\Program Files (x86)\lceda-pro\bin\lceda-pro.exe",
    r"C:\Program Files\easyeda-pro\bin\easyeda-pro.exe",
]
_UNIX_CANDIDATES = [
    "/usr/local/bin/lceda-pro",
    "/usr/bin/lceda-pro",
    "/opt/lceda-pro/bin/lceda-pro",
    "/Applications/lceda-pro.app/Contents/MacOS/lceda-pro",
]


class EDAClient:
    """嘉立创EDA专业版 CLI 的最小可靠封装。"""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._exe: str | None = cfg.eda_executable
        self._detect_cache: CLIDetect | None = None

    # ---------- 探测 ----------
    def detect(self, force: bool = False) -> CLIDetect:
        """探测客户端：安装目录、可执行文件、发行版、版本、是否在 PATH。只读，不启动编辑器。"""
        if self._detect_cache and not force:
            return self._detect_cache

        exe = self._exe
        on_path = False
        if exe:
            if not Path(exe).is_file() and shutil.which(exe):
                exe = shutil.which(exe)
                on_path = True
        else:
            for name in ("lceda-pro", "easyeda-pro"):
                found = shutil.which(name)
                if found:
                    exe, on_path = found, True
                    break
            if not exe:
                candidates = _WINDOWS_CANDIDATES if os.name == "nt" else _UNIX_CANDIDATES
                for cand in candidates:
                    if Path(cand).is_file():
                        exe = cand
                        break

        if not exe or not Path(exe).exists():
            self._detect_cache = CLIDetect(
                found=False,
                note=(
                    "未找到嘉立创EDA专业版 CLI。请安装【专业版桌面客户端】v4.1.118+"
                    "（浏览器版不支持 CLI），或用环境变量 WISH2BOARD_EDA_EXE 指定可执行文件完整路径。"
                ),
            )
            return self._detect_cache

        edition = "lceda-pro" if "lceda" in Path(exe).name.lower() else "easyeda-pro"
        version = self._probe_version(exe)
        self._exe = exe
        self._detect_cache = CLIDetect(
            found=True, executable=exe, edition=edition, version=version, on_path=on_path
        )
        return self._detect_cache

    def _probe_version(self, exe: str) -> str | None:
        """探测客户端版本。

        ⚠️ 实测教训：`lceda-pro --version` 不是合法 flag，会返回
        {"ok":false,"error":{"code":"UNKNOWN_FLAG"}}。
        真实版本号出现在两个地方：
            1. `doctor` 返回的 value.bridgeVersion（权威，如 4.1.126.e878aa07）
            2. `--help` 输出首行（如 "JLCEDA Pro 4.1.126.e878aa07"）
        优先用 doctor（端点未运行时回退 --help）。
        """
        # 途径 1：doctor 的 bridgeVersion
        try:
            proc = subprocess.run(
                [exe, "doctor"], capture_output=True, text=True, timeout=30,
                encoding="utf-8", errors="replace",
            )
            parsed = _try_parse_json(proc.stdout or "")
            if parsed and parsed.get("ok"):
                bridge = (parsed.get("value") or {}).get("bridgeVersion")
                if bridge:
                    return str(bridge)
        except (subprocess.SubprocessError, OSError):
            pass

        # 途径 2：--help 首行
        try:
            proc = subprocess.run(
                [exe, "--help"], capture_output=True, text=True, timeout=30,
                encoding="utf-8", errors="replace",
            )
            for line in (proc.stdout or "").splitlines():
                stripped = line.strip()
                if stripped and ("Pro" in stripped or "EDA" in stripped) and any(ch.isdigit() for ch in stripped):
                    return stripped[:80]
        except (subprocess.SubprocessError, OSError):
            pass
        return None

    @staticmethod
    def version_tuple(version: str | None) -> tuple[int, ...]:
        """把 '4.1.126.e878aa07' / 'JLCEDA Pro 4.1.126' 解析成可比较的版本元组。"""
        if not version:
            return ()
        import re
        match = re.search(r"(\d+)\.(\d+)\.(\d+)", version)
        if not match:
            return ()
        return tuple(int(g) for g in match.groups())

    def version_ok(self, minimum: str = "4.1.118") -> tuple[bool, str]:
        """核对版本门槛，返回 (是否达标, 说明)。"""
        detect = self.detect()
        got = self.version_tuple(detect.version)
        want = self.version_tuple(minimum)
        if not got:
            return False, f"无法解析版本号（探测到：{detect.version}），请人工核对客户端版本"
        if got >= want:
            return True, f"版本 {detect.version} ≥ {minimum}，Source API 全能力可用"
        return False, (
            f"版本过低：{detect.version} < {minimum}。"
            f"画布一致性等待屏障需 v4.1.118+，请升级专业版客户端。"
        )

    # ---------- 原始调用 ----------
    def raw(self, args: list[str], timeout: int | None = None) -> dict[str, Any]:
        """执行 CLI 并解析统一 JSON 返回。失败抛 EDAError（附原始输出便于诊断）。"""
        detect = self.detect()
        if not detect.found:
            raise EDAError(detect.note or "CLI 不可用")
        exe = detect.executable or "lceda-pro"
        cmd = [exe, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout or self.cfg.eda_timeout_seconds,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired as exc:
            raise EDAError(f"CLI 超时（>{timeout or self.cfg.eda_timeout_seconds}s）: {' '.join(args)}") from exc
        except OSError as exc:
            raise EDAError(f"CLI 无法启动: {exc}") from exc

        stdout, stderr = proc.stdout or "", proc.stderr or ""
        parsed = _try_parse_json(stdout)
        if parsed is None:
            if proc.returncode != 0:
                raise EDAError(
                    f"CLI 退出码 {proc.returncode}: {' '.join(args)}\n"
                    f"stdout: {stdout[:500]}\nstderr: {stderr[:500]}"
                )
            return {"ok": proc.returncode == 0, "value": stdout[:2000], "raw": True}

        ok = bool(parsed.get("ok"))
        if not ok:
            # 业务错误前置（翻车 #11）：原实现把长命令行放在最前、完整返回截在 800 字后，
            # LLM 只看到 "CLI 返回 ok=false: invoke ... --args {...}" 而看不到
            # DEVICE_NOT_FOUND 这类根因，于是盲目重试同系列器件 8 次。
            err = parsed.get("error")
            if isinstance(err, dict):
                brief = f"{err.get('code', '')}: {err.get('message', '')}".strip()
            else:
                brief = str(err or "")
            raise EDAError(
                f"CLI 返回 ok=false | 业务错误: {brief or '(未提供)'}\n"
                f"完整返回: {json.dumps(parsed, ensure_ascii=False)[:900]}\n"
                f"命令: {' '.join(args)[:300]}"
            )
        return parsed

    def run_js(
        self,
        session_id: str,
        code_file: str | Path,
        args: dict[str, Any] | None = None,
        timeout_ms: int = 60000,
    ) -> dict[str, Any]:
        """在编辑器命令空间执行一段 async JS（实测机制，2026-12-08）。

        实测要点：
            - 代码体 = async 函数体，经 __CLI__.args 取参（--args 传 JSON）
            - 编辑器 API 入口为 eda.<callPath>.<method>()，callPath = 类名首字母小写驼峰
            - ok:true 只代表代码跑完，不代表业务成功（官方原文）；
              业务成败必须在 JS 内自验并 throw —— 本仓库所有 js 片段遵守该铁律
            - 大代码走 --code-file（绕开 Windows ~32KB 命令行限制）
        写入类调用后必须 barrier() + 回读验证（见 tools/write.py）。
        """
        cli_args = ["invoke", "--session", str(session_id), "--code-file", str(code_file),
                    "--timeout", str(int(timeout_ms))]
        if args:
            cli_args += ["--args", json.dumps(args, ensure_ascii=False)]
        return self.raw(cli_args, timeout=max(90, int(timeout_ms / 1000) + 30))

    def invoke(self, func: str, params: dict[str, Any] | None = None, ext_uuid: str = "eda") -> dict[str, Any]:
        """【已废弃占位】Phase 1 猜测的 --func/--params 机制不存在。

        实测（2026-12-08）：invoke 的真实机制是 --code/--code-file + --args，
        见 run_js()。保留本方法仅为兼容旧调用点，一律抛错防止误用。
        """
        raise EDAError(
            f"invoke(--func) 机制不存在（实测纠正）：请改用 run_js()。被调用的 func={func!r}"
        )

    # ---------- 异步屏障 ----------
    @staticmethod
    def barrier(seconds: float = SOURCE_API_BARRIER_SECONDS) -> None:
        """等待 Source API 异步刷新落盘。

        官方明确：写入返回 ok 仅表示已写入 Source 数据，网表/DRC/区域查询异步刷新，
        通常需等约 1 秒才能读到本次改动。不做屏障会把旧快照当成写入失败 → 误判 → 死循环。
        """
        time.sleep(seconds)

    # ---------- 会话与工程 ----------
    def doctor(self) -> dict[str, Any]:
        """探测端点连通性。connected=false 时需先 open 或手动启动编辑器。"""
        return self.raw(["doctor"])

    def open_project(self, path: str | Path, headless: bool = False) -> dict[str, Any]:
        args = ["open", "--path", str(Path(path).resolve())]
        if headless:
            args += ["--headless", "true"]
        result = self.raw(args)
        self.barrier()
        return result

    def session_list(self) -> dict[str, Any]:
        return self.raw(["session", "list"])

    def session_close(self, session_id: str) -> dict[str, Any]:
        """只关闭本 Agent 创建的会话，不动用户手动打开的窗口。"""
        return self.raw(["session", "close", "--id", session_id])

    def discover_commands(self, keyword: str = "") -> dict[str, Any]:
        """运行时发现命令：一律以本机 --help 为准，不靠记忆。"""
        args = ["--search", keyword] if keyword else ["--help"]
        try:
            detect = self.detect()
            exe = detect.executable or "lceda-pro"
            proc = subprocess.run(
                [exe, *args], capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace"
            )
            return {"ok": True, "value": (proc.stdout or proc.stderr)[:4000]}
        except (subprocess.SubprocessError, OSError) as exc:
            raise EDAError(f"命令发现失败: {exc}") from exc

    # ---------- 文档查询 ----------
    def doc_format(self) -> dict[str, Any]:
        """查询设计文件格式参考（.eprj3）——写规则引擎前必须先看真实格式。"""
        return self.raw(["doc", "format"])

    def doc_api(self, namespace: str = "eda") -> dict[str, Any]:
        return self.raw(["doc", "api", "--namespace", namespace])

    # ---------- 校验 ----------
    def format_validate(self, text: str) -> dict[str, Any]:
        """校验一份完整的 eprj3 源文本（官方 format validate 子命令）。"""
        return self.raw(["format", "validate", "--stdin"], timeout=120) if text == "-" else self.raw(["format", "validate"])

    def check_path_safety(self, path: str | Path) -> None:
        """官方 FAQ：路径乱码或写入失败 → 工程须放到短的纯英文路径，不要有空格。"""
        p = Path(path)
        s = str(p)
        problems = []
        if " " in s:
            problems.append("路径含空格")
        if any(ord(ch) > 127 for ch in s):
            problems.append("路径含非 ASCII 字符（中文）")
        if len(s) > 120:
            problems.append("路径过长")
        if problems:
            raise EDAError(f"工程路径不合规：{'、'.join(problems)}。请改用纯英文短路径，如 D:/w2b/case-a")


def _try_parse_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else {"ok": True, "value": obj}
    except json.JSONDecodeError:
        # CLI 可能在 JSON 前后夹杂日志行，尝试截取第一个 { 到最后一个 }
        start, end = text.find("{"), text.rfind("}")
        if 0 <= start < end:
            try:
                obj = json.loads(text[start : end + 1])
                return obj if isinstance(obj, dict) else {"ok": True, "value": obj}
            except json.JSONDecodeError:
                return None
        return None
