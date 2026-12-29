"""离线自检。只扫描交付源文件或已跟踪文件，报告命中位置，不输出匹配正文。"""
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
rules = [
    re.compile(r"/(?:Users|home)/[^/\s]+/|[A-Z]:\\Users\\[^\\]+\\"),
    re.compile(r"(?:sk-|ghp_|github_pat_|xox[baprs]-)[\w-]{18,}|AKIA[0-9A-Z]{16}"),
    re.compile(r"(?m)^-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"(?i)https?://[^/\s:@]+:[^/\s@]+@|bearer\s+[\w.-]{20,}"),
    re.compile(r"(?i)\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b")
]
files = {p for p in ROOT.rglob("*") if p.is_file() and not set(p.relative_to(ROOT).parts)
         & {".git","__pycache__",".venv","node_modules","dist"} and p.name not in ("local.toml",".DS_Store")}
if (ROOT/".git").is_dir():
    tracked = subprocess.check_output(["git","ls-files","-z"],cwd=ROOT).decode().split("\0")
    files.update(ROOT/p for p in tracked if p)
for path in sorted(files):
    relative = path.relative_to(ROOT)
    if (path.is_symlink() or path.resolve() != path or
            path.name in ("installation.json","HANDOFF.md","hooks.json","local.toml","handoff-usage.html","handoff-history.html") or
            path.suffix in (".jsonl",".sqlite",".key",".pem") or
            set(relative.parts) & {".codex","backups","state","checkpoints"} or
            (path.suffix == ".toml" and relative.parent != Path("examples"))):
        raise SystemExit(f"Private or unexpected file: {relative}")
    text = path.read_text(encoding="utf-8")
    for rule in rules:
        for match in rule.finditer(text):
            if relative.as_posix()=="tests/test_open.mjs" and match[0]=="00000000-" + "0000-4000-8000-" + "000000000001":
                continue
            raise SystemExit(f"Review possible private data in {relative} at offset {match.start()}")
    if path.suffix == ".md":
        for link in re.findall(r"\]\(([^)]+)\)",text):
            if not link.startswith(("https://","#")) and not (path.parent / link).is_file():
                raise SystemExit(f"Broken documentation link: {relative}")
print(f"Checked {len(files)} files for common private data patterns and local documentation links",flush=True)
for name in ("config.toml","auto.zh-CN.toml","group.zh-CN.toml","project.zh-CN.toml"):
    subprocess.run([sys.executable,"-IS","install.py","check-config","--config","examples/"+name],
                   cwd=ROOT,check=True)
for path in sorted((ROOT/"tests").glob("test_*.py")):
    subprocess.run([sys.executable,"-IS",str(path)],cwd=ROOT,check=True,timeout=120)
for script in ("test_open.mjs","test_flow.mjs"):
    subprocess.run(["node","tests/"+script],cwd=ROOT,check=True,timeout=120,
                   env=dict(os.environ,HANDOFF_PYTHON=sys.executable))
