"""EDA CLI 封装测试。

重点验证 2026-12-07 实测发现的真实行为：
    1. `lceda-pro --version` 是非法 flag（返回 UNKNOWN_FLAG）→ 版本必须从 doctor/--help 取
    2. doctor 返回 value.bridgeVersion 才是权威版本号
    3. 版本门槛判定（v4.1.118+ 才有画布一致性等待屏障）
    4. 工程路径安全校验（官方 FAQ：中文/空格路径会写入失败）

所有测试均为离线可跑（不依赖真实客户端），用 monkeypatch 注入假输出。
"""

from __future__ import annotations

import json

import pytest

from wish2board.config import Config
from wish2board.tools.eda import EDAClient, EDAError


class FakeProc:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


@pytest.fixture
def cfg(tmp_path):
    c = Config()
    c.eda_executable = str(tmp_path / "lceda-pro.exe")
    (tmp_path / "lceda-pro.exe").write_bytes(b"")   # 让 Path.is_file() 成立
    return c


# ---------- 版本探测：绝不能用 --version ----------

def test_version_comes_from_doctor(cfg, monkeypatch):
    """doctor 的 bridgeVersion 是权威版本来源。"""
    doctor_out = json.dumps({
        "ok": True,
        "value": {
            "endpoint": "JLCEDAPro55fdc452",
            "connected": True,
            "bridgeVersion": "4.1.126.e878aa07",
            "versionMatch": True,
        },
    })

    def fake_run(cmd, **kw):
        if "doctor" in cmd:
            return FakeProc(stdout=doctor_out)
        return FakeProc(stdout="")

    monkeypatch.setattr("subprocess.run", fake_run)
    eda = EDAClient(cfg)
    detect = eda.detect(force=True)

    assert detect.found is True
    assert detect.version == "4.1.126.e878aa07"
    # 关键：探测过程绝不能调用 --version（那是非法 flag）
    assert "--version" not in json.dumps(detect.as_dict())


def test_version_fallback_to_help(cfg, monkeypatch):
    """doctor 不可用时，回退到 --help 首行解析。"""
    help_out = (
        "JLCEDA Pro 4.1.126.e878aa07\n\n"
        "Usage:\n  lceda-pro <command> [options]\n"
    )

    def fake_run(cmd, **kw):
        if "doctor" in cmd:
            return FakeProc(stdout='{"ok":false,"error":{"code":"ECONNREFUSED"}}')
        if "--help" in cmd:
            return FakeProc(stdout=help_out)
        return FakeProc(stdout="")

    monkeypatch.setattr("subprocess.run", fake_run)
    detect = EDAClient(cfg).detect(force=True)
    assert detect.version == "JLCEDA Pro 4.1.126.e878aa07"


def test_never_uses_illegal_version_flag(cfg, monkeypatch):
    """回归防护：--version 会返回 UNKNOWN_FLAG，不得再被使用。"""
    calls: list[list[str]] = []

    def fake_run(cmd, **kw):
        calls.append(list(cmd))
        if "doctor" in cmd:
            return FakeProc(stdout=json.dumps({
                "ok": True, "value": {"connected": True, "bridgeVersion": "4.1.126"},
            }))
        return FakeProc(stdout="")

    monkeypatch.setattr("subprocess.run", fake_run)
    EDAClient(cfg).detect(force=True)
    assert not any("--version" in c for c in calls), f"误用了非法 flag：{calls}"


# ---------- 版本门槛判定 ----------

@pytest.mark.parametrize(
    "version,minimum,expected",
    [
        ("4.1.126.e878aa07", "4.1.118", True),    # 实测本机版本
        ("4.1.118", "4.1.118", True),             # 恰好达标
        ("4.1.117", "4.1.118", False),            # 差一个 build
        ("4.1.83", "4.1.118", False),             # 只有 Source API，缺画布屏障
        ("4.1.70", "4.1.118", False),             # 仅够 CLI
        ("JLCEDA Pro 4.1.126.e878aa07", "4.1.118", True),   # 带前缀也要能解析
        ("4.2.0", "4.1.118", True),               # 次版本号更大
        (None, "4.1.118", False),                 # 探测不到版本
        ("unknown", "4.1.118", False),
    ],
)
def test_version_tuple_and_gate(version, minimum, expected):
    assert (EDAClient.version_tuple(version) >= EDAClient.version_tuple(minimum)) is expected \
        if EDAClient.version_tuple(version) else expected is False


def test_version_ok_message(cfg, monkeypatch):
    monkeypatch.setattr("subprocess.run", lambda cmd, **kw: FakeProc(stdout=json.dumps({
        "ok": True, "value": {"connected": True, "bridgeVersion": "4.1.126.e878aa07"},
    })))
    eda = EDAClient(cfg)
    ok, note = eda.version_ok("4.1.118")
    assert ok is True
    assert "4.1.126" in note


def test_version_ok_rejects_old(cfg, monkeypatch):
    monkeypatch.setattr("subprocess.run", lambda cmd, **kw: FakeProc(stdout=json.dumps({
        "ok": True, "value": {"connected": True, "bridgeVersion": "4.1.70"},
    })))
    ok, note = EDAClient(cfg).version_ok("4.1.118")
    assert ok is False
    assert "过低" in note


# ---------- 路径安全（官方 FAQ 明确要求）----------

@pytest.mark.parametrize(
    "path,should_pass",
    [
        ("D:/w2b/case-a", True),
        ("C:/Users/tan_k/proj", True),
        ("D:/我的工程", False),            # 含中文 → 写入失败
        ("D:/my project", False),          # 含空格
        ("D:/" + "x" * 200, False),        # 过长
    ],
)
def test_path_safety(cfg, path, should_pass):
    eda = EDAClient(cfg)
    if should_pass:
        eda.check_path_safety(path)        # 不抛异常即通过
    else:
        with pytest.raises(EDAError):
            eda.check_path_safety(path)


def test_path_safety_message_mentions_chinese(cfg):
    with pytest.raises(EDAError) as exc:
        EDAClient(cfg).check_path_safety("D:/嘉立创工程")
    assert "非 ASCII" in str(exc.value) or "中文" in str(exc.value)


# ---------- JSON 解析容错 ----------

def test_parse_json_with_log_noise():
    """CLI 输出常夹杂 Electron 日志行，解析器必须能提取出 JSON。"""
    from wish2board.tools.eda import _try_parse_json

    noisy = (
        '\n[1207/170614.033:ERROR:electron\\shell\\common\\node_bindings.cc:485] '
        'Most NODE_OPTIONs are not supported in packaged apps.\n'
        '{"ok":true,"value":{"connected":true},"logs":[],"durationMs":33}\n'
    )
    parsed = _try_parse_json(noisy)
    assert parsed is not None
    assert parsed["ok"] is True
    assert parsed["value"]["connected"] is True


def test_parse_json_returns_none_for_garbage():
    from wish2board.tools.eda import _try_parse_json
    assert _try_parse_json("not json at all") is None
    assert _try_parse_json("") is None


def test_raw_raises_on_ok_false(cfg, monkeypatch):
    """ok=false 必须抛错，不能静默当成成功（官方：ok:true 只代表代码跑了，不代表操作成功）。"""
    monkeypatch.setattr("subprocess.run", lambda cmd, **kw: FakeProc(
        stdout='{"ok":false,"error":{"code":"UNKNOWN_FLAG","message":"Unknown global flag"}}'
    ))
    eda = EDAClient(cfg)
    eda._detect_cache = None
    monkeypatch.setattr(eda, "detect", lambda force=False: type(
        "D", (), {"found": True, "executable": cfg.eda_executable, "note": ""})())
    with pytest.raises(EDAError) as exc:
        eda.raw(["--version"])
    assert "ok=false" in str(exc.value)
