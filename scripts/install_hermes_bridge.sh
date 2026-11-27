#!/usr/bin/env bash
# 在Docker服务器上安装项目skill并同步运行变量，不修改Hermes镜像、不重启Hermes。
set -euo pipefail
if [[ $# -ne 2 ]]; then
  echo '用法: scripts/install_hermes_bridge.sh <Bridge compose文件> <Compose插值env文件>' >&2
  exit 2
fi
project_root="$(cd "$(dirname "$0")/.." && pwd)"
hermes_container=1Panel-hermes-agent-mu2o
docker exec "$hermes_container" mkdir -p /opt/data/skills/smart-home/xiaoai-bridge
# 显式打包运行文件，避免上传 macOS 元数据及 Python 缓存。
COPYFILE_DISABLE=1 tar -C "$project_root/skills/xiaoai-bridge" -cf - \
  SKILL.md tools/xiaoai-bridge references/music.md references/operations.md \
  references/speaker.md references/records.md |
  docker exec -i "$hermes_container" tar -xf - -C /opt/data/skills/smart-home/xiaoai-bridge
docker exec "$hermes_container" /opt/hermes/.venv/bin/python -c '
import pathlib,shutil,tempfile
root=pathlib.Path("/opt/data/skills/smart-home/xiaoai-bridge")
stale=root/"references/ha-device-control.md"
if stale.exists():
    backup=pathlib.Path(tempfile.mkdtemp(prefix="xiaoai-bridge-stale-",dir="/opt/data"))
    shutil.copy2(stale,backup/stale.name)
    stale.unlink()
for path in root.rglob("._*"):
    if path.is_file():path.unlink()
'
docker compose --env-file "$2" -f "$1" config --format json |
  docker exec -i "$hermes_container" /opt/hermes/.venv/bin/python -c '
import json,os,pathlib,re,tempfile
config=json.load(__import__("sys").stdin)
environment=config["services"]["bridge"]["environment"]
values={"OPEN_XIAOAI_TOKEN":environment["OPEN_XIAOAI_TOKEN"],
        "OPENXIAOAI_BASE_URL":environment.get("OPENXIAOAI_BASE_URL","http://xiaoai-ai:9092")}
if any(not value or any(c in value for c in "\r\n\"\x00") for value in values.values()):
    raise ValueError("unsupported_runtime_value")
path=pathlib.Path(os.environ["HERMES_HOME"])/".env"
original=path.read_text() if path.exists() else ""
lines=[]
for line in original.splitlines():
    key=line.partition("=")[0].strip()
    if key not in values:lines.append(line)
lines.extend(key+"=\""+value+"\"" for key,value in values.items())
fd,temporary=tempfile.mkstemp(prefix=".env-xiaoai-",dir=path.parent)
try:
    if path.exists():
        owner=path.stat()
        os.fchown(fd,owner.st_uid,owner.st_gid)
    with os.fdopen(fd,"w") as output:output.write("\n".join(lines)+"\n")
    os.replace(temporary,path)
finally:
    pathlib.Path(temporary).unlink(missing_ok=True)
cli=path.parent/"skills/smart-home/xiaoai-bridge/tools/xiaoai-bridge"
cli.chmod(0o755)
print("xiaoai-bridge skill及运行变量已同步；Hermes镜像与进程未修改")
'
