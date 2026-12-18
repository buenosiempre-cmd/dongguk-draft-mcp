"""Run in a permanent extracted directory with Python 3.11 or newer."""

import os, shutil, sys, json, argparse, subprocess, tempfile, datetime
from pathlib import Path

root = Path(__file__).resolve().parent
os.chdir(root)
name = "dongguk-draft"
p = argparse.ArgumentParser(
    description="동국 한글기안 로컬 설치 및 선택한 클라이언트 연결"
)
p.add_argument(
    "--register", nargs="+", choices=["codex", "claude", "cursor"], default=[]
)
p.add_argument("--only-config", action="store_true")
a = p.parse_args()
if sys.version_info < (3, 11):
    sys.exit("Python 3.11 이상이 필요합니다. 권장 버전은 3.12입니다.")
os.umask(0o077)
py = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(*args, **kw):
    subprocess.run([str(v) for v in args], check=True, **kw)


if not a.only_config:
    if shutil.which("uv"):
        if not py.exists():
            run("uv", "venv", "--python", sys.executable, ".venv")
        run("uv", "pip", "install", "--python", py, "-r", "requirements.lock")
    else:
        if not py.exists():
            run(sys.executable, "-m", "venv", ".venv")
        run(py, "-m", "pip", "install", "-r", "requirements.lock")
    run(py, "tests/test_suite.py")
if not py.exists():
    sys.exit("먼저 설치하세요.")
for folder in ["input", "output"]:
    (Path(os.getenv("DGD_HOME", Path.home() / "DonggukDrafts")) / folder).mkdir(
        parents=True, exist_ok=True, mode=0o700
    )
cmd = [str(py), str(root / "server.py"), "stdio"]
cfg = {"command": cmd[0], "args": cmd[1:]}
if os.environ.get("DGD_SOURCES"):
    cfg["env"] = {"DGD_SOURCES": os.path.abspath(os.environ["DGD_SOURCES"])}
out = root / "local-config"
out.mkdir(exist_ok=True)
(out / "mcp.json").write_text(
    json.dumps({"mcpServers": {name: cfg}}, ensure_ascii=False, indent=2),
    encoding="utf-8",
)
(out / "codex.toml").write_text(
    "[mcp_servers.dongguk-draft]\ncommand = "
    + json.dumps(cmd[0], ensure_ascii=False)
    + "\nargs = "
    + json.dumps(cmd[1:], ensure_ascii=False)
    + "\n"
    + (
        (
            "[mcp_servers.dongguk-draft.env]\nDGD_SOURCES = "
            + json.dumps(cfg["env"]["DGD_SOURCES"], ensure_ascii=False)
            + "\n"
        )
        if "env" in cfg
        else ""
    ),
    encoding="utf-8",
)
for app in a.register:
    if app == "cursor":
        path = Path.home() / ".cursor/mcp.json"
        path.parent.mkdir(exist_ok=True)
        if path.is_symlink():
            sys.exit(
                "연결 파일은 자동 변경하지 않습니다. local-config/mcp.json을 참조하세요."
            )
        j = json.loads(path.read_text("utf-8")) if path.exists() else {}
        if name in j.setdefault("mcpServers", {}):
            print("기존 Cursor 등록 유지")
            continue
        j["mcpServers"][name] = cfg
        if path.exists():
            backup = path.with_name(
                "mcp.json.backup-"
                + datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            )
            shutil.copy2(path, backup)
            backup.chmod(0o600)
        with tempfile.NamedTemporaryFile(
            dir=path.parent, mode="w", encoding="utf-8", delete=False
        ) as f:
            json.dump(j, f, ensure_ascii=False, indent=2)
        os.replace(f.name, path)
        print("Cursor 설정 반영")
        continue
    if not shutil.which(app):
        print(app, "실행 파일이 없습니다. local-config 예시를 사용하세요.")
        continue
    if subprocess.run([app, "mcp", "get", name], capture_output=True).returncode == 0:
        print(app, "기존 등록을 유지합니다.")
        continue
    if app == "claude":
        run(
            "claude",
            "mcp",
            "add-json",
            "--scope",
            "user",
            name,
            json.dumps({"type": "stdio", **cfg}),
        )
    else:
        run(
            "codex",
            "mcp",
            "add",
            name,
            *(
                ["--env", "DGD_SOURCES=" + cfg["env"]["DGD_SOURCES"]]
                if "env" in cfg
                else []
            ),
            "--",
            *cmd,
        )
print("설치 경로", root)
print("설정 예시", out)
run(py, "server.py", "doctor")
