# 基于 RK3588 HandBrake 基础镜像构建轻量 Web 控制面板
# 可通过 --build-arg BASE_IMAGE=ghcr.io/<你的用户名>/handbrake-rk3588:latest 指向你自己的补丁版基础镜像
ARG BASE_IMAGE=emcd39/handbrake-rk3588:latest
FROM ${BASE_IMAGE}

ARG USE_CN_MIRROR=1

# 安装 Python3 及轻量 Web 框架 (FastAPI + Uvicorn)
# 国内网络优先走阿里云 apt + 清华 PyPI，失败自动回退官方源
RUN set -eux; \
    if [ "$USE_CN_MIRROR" = "1" ]; then \
        if [ -f /etc/apt/sources.list.d/ubuntu.sources ]; then \
            cp /etc/apt/sources.list.d/ubuntu.sources /tmp/ubuntu.sources.bak; \
            sed -i 's|ports.ubuntu.com/ubuntu-ports|mirrors.aliyun.com/ubuntu-ports|g' /etc/apt/sources.list.d/ubuntu.sources; \
        elif [ -f /etc/apt/sources.list ]; then \
            cp /etc/apt/sources.list /tmp/sources.list.bak; \
            sed -i 's|ports.ubuntu.com/ubuntu-ports|mirrors.aliyun.com/ubuntu-ports|g' /etc/apt/sources.list; \
        fi; \
    fi; \
    apt-get update || ( \
        [ -f /tmp/ubuntu.sources.bak ] && cp /tmp/ubuntu.sources.bak /etc/apt/sources.list.d/ubuntu.sources || true; \
        [ -f /tmp/sources.list.bak ] && cp /tmp/sources.list.bak /etc/apt/sources.list || true; \
        apt-get update \
    ); \
    rm -f /tmp/ubuntu.sources.bak /tmp/sources.list.bak; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        ca-certificates; \
    (python3 -m pip install --no-cache-dir --break-system-packages \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        "fastapi>=0.110,<1.0" "uvicorn>=0.27,<1.0" \
    || python3 -m pip install --no-cache-dir --break-system-packages \
        "fastapi>=0.110,<1.0" "uvicorn>=0.27,<1.0"); \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/*

COPY webui /opt/webui

WORKDIR /opt/webui

ENV LANG=C.UTF-8 \
    PYTHONUNBUFFERED=1 \
    WEBUI_PORT=5880 \
    WEBUI_DATA_DIR=/config/webui \
    ENABLE_NOVNC_GUI=0

EXPOSE 5880

# 默认仅启动轻量 Web 控制面板（不启动 Xvfb / VNC / GTK 远程桌面，省内存与 CPU）
CMD ["python3", "/opt/webui/run.py"]
