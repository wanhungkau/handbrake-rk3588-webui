"""容器启动入口：启动 FastAPI/Uvicorn Web 控制面板（可选保留原 noVNC GUI）。"""
import os
import subprocess
import sys

import uvicorn


def main():
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    port = int(os.environ.get("WEBUI_PORT") or "5880")
    keep_gui = os.environ.get("ENABLE_NOVNC_GUI", "0").strip().lower() in ("1", "true", "yes")

    if keep_gui and os.path.exists("/init"):
        # 可选兼容模式：后台运行新 Web 面板，前台继续运行原镜像的 /init (noVNC 5800)
        subprocess.Popen([
            sys.executable, "-m", "uvicorn", "app.main:app",
            "--host", "0.0.0.0", "--port", str(port), "--no-access-log",
        ])
        os.execv("/init", ["/init"])

    uvicorn.run("app.main:app", host="0.0.0.0", port=port, access_log=False)


if __name__ == "__main__":
    main()
