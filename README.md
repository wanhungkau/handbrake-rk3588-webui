# HandBrake RK3588 WebUI

面向 **Rockchip RK3588 ARM64 NAS**（Linux 6.1+ / Docker）的轻量级 HandBrake Web 控制面板，用于替代传统的 noVNC + GTK 远程桌面方案，直接调度容器内的 `HandBrakeCLI` 发挥 **RKMPP 硬件解码 + RKRGA 硬件转换 + RKMPP 硬件编码** 性能。

---

## ✨ 功能特性

- **零远程桌面开销**：默认不再启动 Xvfb / VNC / Openbox / GTK 桌面环境，仅运行轻量 FastAPI + Vue 3 服务，大幅降低空闲内存与 CPU 占用。
- **RK3588 全硬件管线加速**：
  - 支持 `h265_rkmpp` / `h264_rkmpp` / `mjpeg_rkmpp` 硬编码与 `--enable-hw-decoding rkmpp` 硬解码；
  - 顶部状态栏实时显示 **RKMPP 硬件环境就绪指示灯**、CPU / 内存 / 温度状态；
  - 内置 `rkmpp-patch/apply_rkmpp_fixes.py` 与 `Dockerfile.patched`，精准修复上游镜像中 RKMPP `-q` 恒定质量崩溃、4K 10-bit `RGA blit failed: -12` 卡死、长视频硬解大面积丢帧三大底层问题。
- **RK3588 实测参考**（4K 50fps 10-bit HEVC，6 分 06 秒 / 18325 帧 → 4K 50fps H.265 RKMPP）：
  - **速度**：约 **123 ~ 124 fps**（2 分 28 秒完成，>2.4× 实时）
  - **资源占用**：CPU 约 **14%**，VPU 解码 **59%**，VPU 编码 **91%**，**0 丢帧**
  - **码控模式**：全面验证支持 `CBR`、`VBR`、`AVBR`（目标/峰值/下限码率）与 `-q`（CQP 恒定质量）
- **灵活目录管理 & 首次启动向导（适合 NAS 应用部署）**：
  - 支持在 `docker-compose.yaml` 中仅挂载一个 NAS 共享大目录（如 `/data`），首次打开网页自动弹窗引导选择 **素材目录（支持多个）、默认输出目录、监控目录**，支持一键自动创建缺失目录；
  - 后续随时可在「设置 → 目录管理」调整目录配置，即时生效无需重启容器；同时也完全兼容传统的 `/storage`、`/watch`、`/output` 分开挂载模式。
- **NAS 文件浏览与批量队列**：
  - 直接浏览挂载的 NAS 目录（单选、多选、递归扫描子目录、按名称/大小/修改时间排序、隐藏已转码文件、批量扫描视频规格）；
  - 实时队列总进度与预计剩余时间、单任务进度/FPS/ETA/实时日志、暂停/继续、队列排序、并发控制、失败重试；
  - 历史记录顶部统计卡片（完成数、源体积、输出体积、累计节省空间），支持按配置与完成时间筛选，以及浏览器内置 **HTML5 视频快览（HTTP Range 分片流式播放）**。
- **可视化编码配置 & 预设管理**：
  - 内置通用不限分辨率的 `RKMPP H.265 (推荐)` 与 `RKMPP H.264 (兼容)` 双方案，编码器列表置顶展示 RKMPP 硬编，硬件解码优先 RKMPP 硬解；
  - 支持 `Mbps / kbps` 码率单位一键切换、RKMPP 可视化码控面板（`AVBR / VBR / CBR`、峰值/下限码率、GOP 与 `-x` 参数双向同步）以及易引发 RKMPP 异常滤镜的默认关闭与开启风险提醒；
  - 支持点击快捷按钮一键填充文件名模板变量与实测可用的 RKMPP `-x` 参数；
  - 支持导入 HandBrake 导出的 `.json` 预设文件，并在「添加任务」页以折叠参数摘要条直观预览当前输出编码、分辨率、帧率与码率。
- **监控文件夹 & 自动化后处理**：
  - 支持多监控规则与文件写入稳定等待时间（防止 SMB 拷贝未完成即触发转码）；
  - 支持自定义排除的文件扩展名、保留源子目录结构、转码完成后保留/移动/删除源文件；
  - 支持 **企业微信、Bark、Telegram、Server酱、通用 Webhook** 推送通知。
- **局域网离线可用 & 现代化桌面界面**：
  - 部署时通过环境变量设置登录密码（Cookie 会话）；
  - 纯本地离线打包 Vue 3 与 **Google Sans Flex + Noto Sans SC** 字体，局域网无外网也能正常渲染；
  - 支持 **中英双语** 与 **日间 / 夜间 / 跟随系统** 主题切换。

---

## 📁 目录结构

```text
.
├── Dockerfile                  # 快速构建版（基于已打好补丁的 handbrake-rk3588 基础镜像）
├── Dockerfile.patched          # 源码修复构建版（自动拉取源码打 RKMPP 补丁并编译 HandBrakeCLI）
├── docker-compose.yaml         # Docker Compose 部署示例（已脱敏）
├── .dockerignore
├── .gitignore
├── presets/
│   └── RKMPP-H265-Presets.json # 示例自定义预设（可在面板“编码配置”中导入）
├── rkmpp-patch/
│   └── apply_rkmpp_fixes.py    # 针对 emcd39/handbrake-rk3588 的 3 项 RKMPP 底层 Bug 补丁脚本
└── webui/
    ├── run.py                  # 服务入口
    ├── app/                    # FastAPI 后端（队列、HandBrakeCLI 封装、监控、通知、鉴权）
    └── static/                 # 纯本地前端（Vue 3 + 离线字体 + 中英双语）
```

---

## 🚀 快速部署（Docker Compose）

### 1. 准备配置文件

编辑 `docker-compose.yaml`，修改以下必选项：

1. **设置登录密码**（留空则不启用登录验证）：
   ```yaml
   - WEBUI_PASSWORD=你的强密码
   ```
2. **修改目录映射与用户权限**：
   推荐采用**单一大目录挂载**（把 NAS 共享目录统一挂到 `/data`），首次打开网页时会弹出「欢迎使用 · 配置工作目录」向导，在网页里直接挑选素材库、默认输出目录与监控目录即可：
   ```yaml
   environment:
     # 绿联 NAS（UGOS Pro）默认管理员账户通常为 PUID=1000、PGID=10
     # 其他品牌 NAS 或多用户环境可在宿主机终端执行 id 查看实际值
     - PUID=1000
     - PGID=10
     - WEBUI_MOUNT_ROOT=/data
     - WEBUI_BROWSE_ROOTS=/data
   volumes:
     - ./config:/config:rw
     - /你的NAS共享大目录:/data:rw
     - /sys/firmware/devicetree/base:/proc/device-tree:ro
   ```
   > 同时也完全兼容传统分开挂载 `/storage`、`/watch`、`/output` 三个目录的方式，见 `docker-compose.yaml` 内注释。

### 2. 构建并启动

默认使用 `Dockerfile.patched` 从源码自动应用 RKMPP 修复补丁并构建镜像。首次在 RK3588 上编译约需 15～25 分钟，后续仅更新 `webui/` 时会直接复用 Docker 缓存、几秒即可完成：
```bash
docker compose up -d --build
```
如国内网络访问 GitHub 较慢，可附加加速前缀：
```bash
docker compose build --build-arg GH_PROXY=https://ghfast.top/ && docker compose up -d
```
> 后续将提供预构建的 Docker Hub 镜像以支持直接拉取运行。

### 3. 访问面板
浏览器打开：`http://<你的NAS局域网IP>:5880`

---

## ⚙️ 环境变量说明

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `WEBUI_PASSWORD` | 空 | 网页登录密码；留空则关闭登录验证 |
| `WEBUI_PORT` | `5880` | 容器内 Web 监听端口 |
| `WEBUI_MOUNT_ROOT` | 空 | 单一大目录挂载入口（如 `/data`）；设置后首次向导将从该目录引导选择子目录 |
| `WEBUI_BROWSE_ROOTS` | `/storage,/watch,/output` | 允许在网页中浏览与输出的安全根目录边界（英文逗号分隔；存在 `/data` 时自动纳入） |
| `WEBUI_DEFAULT_OUTPUT` | `/output` | 新建任务时的默认输出目录（可在网页「设置 → 目录管理」动态覆盖） |
| `WEBUI_DEFAULT_WATCH` | `/watch` | 新建监控规则时的默认目录（可在网页「设置 → 目录管理」动态覆盖） |
| `WEBUI_DATA_DIR` | `/config/webui` | SQLite 数据库、任务日志与自定义预设存放目录 |
| `WEBUI_SESSION_DAYS` | `30` | 勾选“保持登录”时的会话有效期（天） |
| `PUID` / `PGID` | `1000` / `10` | 输出文件与新建子目录的归属 UID / GID（绿联 NAS 默认通常为 `1000` / `10`；其他 NAS 可执行 `id` 查看） |
| `ENABLE_NOVNC_GUI` | `0` | `0`=仅启动轻量 WebUI；`1`=同时保留原镜像 5800 端口 noVNC |

---

## 💡 RK3588 推荐参数参考

- **4K 50fps 素材（H.265 RKMPP）**：
  - 硬件解码：`RKMPP 硬件解码`
  - 质量控制：平均码率 `18000` kbps（18 Mbps）
  - 高级编码参数 (`-x`)：`rc_mode=AVBR:maxrate=28M:minrate=4M:bufsize=56M`（可在面板中一键点选填入）
  - 音频：直通（`copy`），无法直通时自动回退 `av_aac`
  - 同时转码并发数：单路 4K 50p 已可跑满约 91% VPU 编码器，建议并发保持 `1`
- **恒定质量模式 (`-q`)**：使用补丁版镜像时可直接使用 `-q 24`～`26`（数值越小画质越高、体积越大）。

---

## 🙏 致谢

- [emcd39/handbrake-rk3588](https://github.com/emcd39/handbrake-rk3588)
- [nyanmisaka/ffmpeg-rockchip](https://github.com/nyanmisaka/ffmpeg-rockchip)
- [HandBrake](https://handbrake.fr/)
