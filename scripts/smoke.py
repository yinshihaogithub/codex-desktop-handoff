"""用真实本机 app-server 和隔离的 CODEX_HOME 演练升级、卸载，不启动模型。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp).resolve()/"temporary home"
    home.mkdir(mode=0o700)
    target = home/"desktop-handoff"
    conf, hooks = home/"config.toml", home/"hooks.json"
    raw = b'[features]\nhooks = true\n'
    other = {"hooks":{"Stop":[{"hooks":[{"type":"command","command":"true"}]}]}}
    conf.write_bytes(raw)
    hooks.write_text(json.dumps(other))
    def run(*args, fails=False):
        proc = subprocess.run([sys.executable,"-IS",str(ROOT/"install.py"),*args],cwd=ROOT,
                              env=dict(os.environ,CODEX_HOME=str(home)),text=True,capture_output=True,timeout=40)
        if fails:
            assert proc.returncode != 0
        elif proc.returncode:
            raise RuntimeError(proc.stderr[:300])
        else:
            return json.loads(proc.stdout)
    args = ("install","--config","examples/config.toml","--accept-hooks")
    run("install","--config","examples/config.toml", fails=True)
    assert run("doctor")["ok"]
    assert len(run(*args)["verified"]) == 3
    run(*args)
    run("uninstall")
    assert conf.read_bytes() == raw and json.loads(hooks.read_bytes()) == other
    run(*args)
    conf.write_bytes(conf.read_bytes()+b'\n# added later\n[local_preferences]\nkeep = true\n')
    grouping = run("upgrade","--config","examples/group.zh-CN.toml","--accept-hooks")
    assert grouping["settings"]["handoff"]["history_mode"] == "group"
    assert run("doctor")["options"]["history_mode"] == "group"
    (target/"PAUSED").touch(mode=0o600)
    project = run("upgrade","--config","examples/project.zh-CN.toml","--accept-hooks")
    assert project["settings"]["handoff"]["history_mode"] == "project"
    assert run("verify")["paused"] and (target/"PAUSED").exists()
    enabled = home/"reviewed.toml"
    enabled.write_text((ROOT/"examples/auto.zh-CN.toml").read_text().replace("pre_tool_guard = false","pre_tool_guard = true"))
    upgrade = ("upgrade","--config",str(enabled),"--accept-hooks")
    assert len(run(*upgrade)["verified"]) == 4
    assert run("doctor")["ok"]
    baseline = (target/"config.toml").read_bytes()
    assert "snapshot" not in run("upgrade","--accept-hooks")
    assert baseline == (target/"config.toml").read_bytes()
    assert len(run("upgrade","--accept-hooks","--config","examples/config.toml")["verified"]) == 3
    run("uninstall")
    actual = tomllib.loads(conf.read_text())
    assert actual == {"features":{"hooks":True},"local_preferences":{"keep":True}}, actual
    assert "# added later" in conf.read_text()
    assert json.loads(hooks.read_bytes()) == other
    print("PASS: isolated install, repeat, verify, add/remove PreToolUse, upgrade, doctor, incremental uninstall")
