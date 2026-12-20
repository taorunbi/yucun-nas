# 屿存 NAS

[![CI](https://github.com/taorunbi/yucun-nas/actions/workflows/ci.yml/badge.svg)](https://github.com/taorunbi/yucun-nas/actions/workflows/ci.yml) ![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB) ![Flask 3.1](https://img.shields.io/badge/Flask-3.1-08796e) ![SQLite](https://img.shields.io/badge/SQLite-003B57) ![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?logoColor=black)

面向家庭用户的单机 NAS 原型，目标平台为 Debian 12。通过浏览器管理共享文件、账号权限、私人相册和备份，支持从历史版本或独立备份恢复文件。

**[下载 Windows x64 免安装体验包](https://github.com/taorunbi/yucun-nas/releases/download/v1.0.1/Yucun-NAS-1.0.1-Windows-x64.zip)** · [全部下载与 SHA-256 校验值](https://github.com/taorunbi/yucun-nas/releases/tag/v1.0.1) · [详细演示指南](docs/DEMO.md)

## 快速体验

1. 将体验包**全部解压**，双击 `Start.cmd`。已包含 Python 和运行依赖，无需安装、管理员权限或外部服务。
2. 浏览器会打开本机页面。若没有自动打开，请访问命令窗口中显示的 `127.0.0.1` 地址。端口由系统分配。
3. 创建临时管理员，密码至少 10 个字符。没有预设账号。请使用虚构凭据和内置样例。
4. 保持命令窗口开启。体验结束后回到窗口按 **Enter**。正常退出会清理临时账号和数据，浏览器已下载的文件会保留。

> GitHub 的 **Code → Download ZIP** 是源码包。直接体验请下载上方 Windows 体验包。整包未做代码签名，如单位限制脚本运行，请按单位软件使用规范选择源码运行方式。

![屿存 NAS 运维中心，展示对象巡检、告警和服务状态](docs/screenshots/ops-preview.png)

## 推荐体验流程

| 入口 | 操作 | 可以验证什么 |
| --- | --- | --- |
| 版本与整理 | 导入版本样例，打开「观测计划.md」 | 对比两次修改，预览并还原旧版 |
| 数据保护 | 为「版本实验室」创建独立备份，在任务完成后返回并点击「演练」 | 从备份逐份写入临时副本，回读并核验 SHA-256 |
| 共享文件 → 数据保护 | 将样例移入回收站，在备份行选择「对比与多选」 | 找到缺失文件，恢复到新私有共享，保留原目录 |
| 账号与权限 | 创建访客并授予只读权限，在独立浏览器会话中登录访客 | 验证读写限制和撤权后的会话失效 |
| 照片图库 / 文件助手 | 分别导入演示插画和文档，浏览时间线或查询集合时间 | 查看私人相册、离线检索及原文引用 |

[恢复演练](docs/screenshots/recovery-preview.png) · [应用管理](docs/screenshots/apps-preview.png) · [照片图库](docs/screenshots/gallery-preview.png) · [移动端](docs/screenshots/account-mobile.png)

## 功能与边界

- **文件与协作**支持分块续传、批量操作、冲突处理、回收站和限时交付。用户组授权与个人授权统一计算，访客最多只读。
- **保护与运维**支持定时快照、恢复点锁定、独立 ZIP 备份、对象巡检、告警和审计。快照依赖源对象，独立包可下载后在新会话导入。
- **演示模式**仅监听回环地址。上传和恢复会在临时目录实际读写文件。磁盘、RAID、UPS、容器和 SMB 发布为模拟操作，不探测物理磁盘、不启用真实网络共享。强制终止可能留下临时文件。
- **适用范围**为实习展示和功能验证。移动端采用前台浏览器，文件助手使用本地检索和原文抽取。尚未完成系统镜像、真实阵列重建、手机后台同步或整机验收。请勿用于保存唯一副本。

## 从源码运行

需要 Python 3.11 或更高版本。首次安装依赖需要联网。在项目根目录执行以下命令。

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe demo.py
```

**Linux / macOS**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python demo.py
```

`demo.py` 固定使用临时演示模式。可加 `--no-browser` 手动打开页面。原有 `python app.py` 默认演示地址为 http://127.0.0.1:8120 。独立 Debian 实验环境见[部署说明](docs/DEPLOYMENT.md)。

## 工程与验证

后端使用 Flask、Waitress、SQLite 和 Pillow，前端使用原生 JavaScript。共享以逻辑目录组织，文件内容按不可变对象存放，保护任务由 SQLite 队列串行调度。

| 目录 | 内容 |
| --- | --- |
| [src/](src/) | 权限、存储、传输、恢复、图库和文件助手 |
| [templates/](templates/) · [static/](static/) | Web 控制台模板、脚本与样式 |
| [tests/](tests/) | 96 项自动化测试与 8 套 Edge 回归流程 |
| [docs/](docs/) | 演示步骤、部署说明与界面截图 |
| [deploy/](deploy/) | 独立实验机的 systemd 和 Samba 配置示例 |
| [scripts/](scripts/) | 源码打包和 Windows 便携构建 |

每次推送和拉取请求都会触发 [GitHub Actions](.github/workflows/ci.yml)，在 Windows、Python 3.13 和 Edge 上检查公开文件清单，并对解压后的源码包运行完整回归。

在仓库根目录激活虚拟环境后执行 `python -m unittest -v`。完整回归需另装 Playwright 和 Microsoft Edge，运行 `python scripts/build_release.py --check` 会在源码包的解压副本上执行后端与浏览器测试。

<details>
<summary>Windows 便携包构建</summary>

Windows 便携构建使用 64 位 CPython 3.13 虚拟环境。将 [Python 官方嵌入包](https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip) 保存到 `.release/python.zip`，安装运行依赖后执行 `python scripts/build_windows.py`。脚本核对运行包摘要，输出到 `.release/dist/`，第三方许可证随包保留。

</details>
