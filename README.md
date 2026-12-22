<div align="center">

# Minimap Renderer

**将《战舰世界》回放转化为原生 16:9 `1920×1080` 60 FPS 小地图战术视频与四语 2.4K 超高清全景复盘战报**

[English](README_EN.md) · [问题反馈](https://github.com/In-dor/minimap_renderer/issues) · [贡献指南](.github/CONTRIBUTING.md) · [原始项目](https://github.com/WoWs-Builder-Team/minimap_renderer)

[![Tests](https://github.com/In-dor/minimap_renderer/actions/workflows/tests.yml/badge.svg)](https://github.com/In-dor/minimap_renderer/actions/workflows/tests.yml)
[![Python 3.10–3.13](https://img.shields.io/badge/Python-3.10%E2%80%933.13-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Game Version](https://img.shields.io/badge/WoWS-≤%2015.11.0-00B4D8)](https://github.com/In-dor/minimap_renderer)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-2E7D32.svg)](LICENSE)
[![Maintained](https://img.shields.io/badge/状态-持续维护-00A86B.svg)](https://github.com/In-dor/minimap_renderer)

<img src="images/minimap.gif" alt="Minimap Renderer 战术小地图视频演示" width="920">

</div>

> [!IMPORTANT]
> 原仓库 [WoWs-Builder-Team/minimap_renderer](https://github.com/WoWs-Builder-Team/minimap_renderer) 已归档停更。当前持续维护、适配最新客户端版本并包含原生 16:9 宽屏战术 HUD、新机制图层、四语 2.4K 战报引擎与统一批处理 CLI 的分支为 **[In-dor/minimap_renderer](https://github.com/In-dor/minimap_renderer)**，请在本仓库安装、更新与提交反馈。

`Minimap Renderer` 是一款面向《战舰世界》（World of Warships）`.wowsreplay` 回放文件的战术可视化与战局复盘工具。只需一次解析，即可同步输出 **原生 16:9 `1920×1080` 流畅无重影 60 FPS 小地图延时视频**、**对齐官方结算真值的四语 2.4K 全景复盘战报长图** 以及 **友方舰船配装导出文件**，同时内置单条命令完成**目录批量渲染**与**赛事级双阵营上帝视角合流**。

---

## 核心特性

### 1. 原生 16:9 宽屏战术视频与现代化 HUD（`*.mp4`）

- **原生 `1920×1080`（`16:9`）高度锚定流式布局**：基于不可变 `LayoutMetrics` 引擎，默认输出主流宽屏 `1920×1080`（同步兼容 `1280×720`、`2560×1440`、`3840×2160`、经典 `8:5` `1920×1200`/`1360×850` 以及 `--no-hud` 纯小地图 `1016×1080`/`1130×1200`）。直接在目标分辨率上矢量级缩放海图、字号与图标，宽屏下右侧战术卡片自然拓展（丝带/成就由 `4×6` 扩展至 `5×8`、击杀与聊天栏更宽敞）。
- **原生状态时间插值（`native` 60 FPS）**：在渲染器内部对舰船位置、航向角、舰载机、炮弹与鱼雷做物理状态插值，并按真实间隔 `dt` 自动适配跳秒区间，彻底消除传统帧混合拖影与重影。
- **高光片段裁剪与节奏控制**：
  - **`--start MM:SS` / `--end MM:SS` 极速切片**：起始时刻之前自动走零绘图纯状态快进（沉船、尾迹、消耗品、击杀/聊天、炮弹与鱼雷状态 100% 同步），任意时间窗精准出片；
  - **`--slowmo-kills` 击杀自动慢放**：自动识别并合并击杀窗口，配合 Cosine 平滑变速过渡（默认 `--slowmo-factor 0.33`）与同步帧步长，放大关键交火瞬间；
  - **`--timeline` 底部事件进度条**：独立预留底栏展示战局进度、红绿击杀菱形刻度、金色占点易主/成就刻度与慢放高亮区，不遮挡海图任何像素；
  - **图层细粒度开关**：提供 `--hide-smoke`、`--hide-shots`、`--hide-labels`、`--hide-ribbons`、`--hide-trails`、`--hide-ranges`、`--hide-mechanics`、`--no-chat`、`--no-quick-cmd` 按需定制洁净画面。
- **高级战术叠加与新机制图层可视化**：
  - **淡出舰船尾迹（`--trail-seconds`）**：默认绘制近 45 秒分级淡出航迹，灭点/跨度跳变自动断段，沉船后自然淡出；
  - **射程 / 实时隐蔽 / RPF 参考圈**：为录制者叠加主炮射程圈（自动计入水侦加成）与直接来自服务器事件的实时动态隐蔽圈（开火扩圈、进烟/气旋缩圈即时响应），开启 `--enable-b-mechanics` 时可显示无线电定位（RPF）16 扇区定向弧；
  - **舰载机航向尖角与残血条**：保持正向清晰的机种符号，外围叠加航向尖角（Chevron）、极短淡出航迹与中队血条；
  - **潜艇与特殊模式战场机制**：按严格 Z-Order 低干扰叠加潜艇 3px 侧边深度阶梯条、声呐脉冲弧、漏油浮标、潜艇监视双虚线环与水听器扩散脉冲环，以及移动风暴圈、飞艇护航航线与双队进度图标、军备竞赛增益球、反潜空投落点、导弹轨迹、水雷区与作战指令金色描边；消耗品中断事件实时熄灭雷达/水听作用圈；
  - **无线电指令接入视频聊天卡**：按事件当时占点快照精准解码快捷无线电指令，以浅青色 `[CMD]` 融入聊天流（同玩家 3 秒同类去重）。
- **四语 HUD 本地化与全域隐私脱敏**：支持 `--lang en|zh|ja|ko`（全套内置字体与离线词库零豆腐块），配合 `--anon` / `--anon-keep-self` 统一匿名化玩家昵称、军团标签及聊天提及。
- **高性能异步编码流水线**：结合 RGB 帧缓冲内存池复用、连通簇分块抗锯齿烟幕、1 Hz 静态底图与死船分离、编译编码器列表缓存与后台异步 FFmpeg 硬件编码线程。

### 2. 四语 2.4K 超高清战后复盘全景战报（`*-report.png`）

<div align="center">
  <img src="images/battle_report.png" alt="2.4K 战后复盘全景战报预览" width="920">
</div>

- **离线四语本地化（`zh` / `en` / `ja` / `ko`）**：内置完整离线四语 UI 与游戏词库（无需外部 `global.mo` 即可直接渲染），全卡片针对四语排版做防溢出适配。
- **单次解析零额外开销**：同时渲染视频与战报时直接复用内存解析结果，单次数据包遍历即可提取 `Packet 0x22`（`playersPublicInfo`）官方结算真值与 `Avatar.receive_CommonCMD` 无线电指令；使用 `--report-only` 可跳过视频、约 1 秒独立出图。
- **升级版个人高光 Hero 面板**：展示舰船等级/舰种/系别、存活状态或击沉者、金色分队徽章、**按武器大类智能聚合的伤害明细**、四维战斗统计卡、**航行距离 / 占点防守 / 主炮命中率微型胶囊指标条**、**主炮穿透比例彩色微条**、**本人击沉目标清单**，以及自适应成就勋章与全量战功丝带网格。
- **行动模式专属星级顶栏与 `--compact-ops` 折叠**：自动识别 PvE 行动对局，顶栏绘制 5 星评级与主/副任务达成进度，记分板上方展示双列任务清单卡；传入 `--compact-ops` 可智能折叠低存在感 AI 增援波次为紧凑汇总行（长图高度立降约 50%）。
- **全模式自适应双阵营记分板**：新增**双队舰种存活剪影汇总条**（大波次行动自动切换 `CV/BB/CA/DD/SS` 计数徽章），完整呈现归一化伤害占比条（Data Bar）、伤害、协助点亮、承伤、潜在伤害、基础经验（训练/军团战自动回退原始经验并标注）与个人勋章角标。
- **双层战局节奏图 & 内嵌 `760×760` 航迹小地图**：
  - **上层时间轴**：全队实时血量包络线 + 右轴双方积分虚线（行动模式自动切换主/副任务完成竖标）+ 防重叠事件标记（首杀 `FB`、占点易主、本人勋章与传奇舰长天赋触发）；
  - **下层输出节奏**：录制者累计伤害渐变面积曲线 + 每 60 秒分段伤害/DPM 柱状条（高亮峰值输出段）；
  - 左侧融合 `760×760` 静态航迹小地图（时间渐变高光航迹、全队推进幽灵线与防碰撞击沉标），右下方呈现单次排版双栏文字聊天与精准快照解码的无线电日志。
- **全域 `--anon` / `--anon-keep-self` 隐私保护**：覆盖 Hero（含分队搭档与击沉者）、记分板、聊天与无线电发言者及正文昵称替换、`account_db_id`/`clan_id` 归零，且页脚不回显原始回放文件名。

### 3. 批量渲染、配装导出与双视角合流

- **目录 / 通配符批量渲染**：`--replay` 支持传入多个文件、通配符或目录，搭配 `-o OUTPUT_DIR`、`--skip-existing` 与单场异常隔离汇总退出码，在单进程内自动复用解码与编码探测缓存。
- **玩家配装自动导出（`*-builds.json`）**：自动提取友方舰船配件、消耗品、信号旗与舰长技能并生成 [WoWs ShipBuilder](https://app.wowssb.com/) 链接（可用 `--no-builds` 关闭）。
- **双阵营上帝视角合流（`--replay-red` / `RenderDual`）**：直接通过 CLI `--replay-red` 将同一场对局红绿双方两份回放合流渲染为无战争迷雾的赛事复盘视频。

---

## 快速安装

### 环境要求

- Python `3.10` – `3.13`
- Windows 或 Linux
- 有效的《战舰世界》`.wowsreplay` 回放文件

项目通过 `imageio-ffmpeg` 内置提供 FFmpeg 视频编码可执行文件，常规安装后开箱即用，无需手动配置系统 `PATH`。

> [!TIP]
> 也可以直接从 [GitHub Releases](https://github.com/In-dor/minimap_renderer/releases) 下载对应版本的 `.whl` 安装包并通过 `pip install minimap_renderer-*.whl` 离线快速安装。

### Windows

```bat
py -3.10 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install --upgrade git+https://github.com/In-dor/minimap_renderer.git
```

### Linux

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install --upgrade git+https://github.com/In-dor/minimap_renderer.git
```

安装完成后提供三个等价命令行入口：
- `minimap-renderer`（推荐）
- `wows-minimap`（简短别名）
- `python -m render`（向后兼容模块入口）

---

## 快速上手

使用默认推荐配置渲染一场回放（原生 16:9 `1920×1080`、60 FPS、15× 倍速，同时输出视频、配装 JSON 与 2.4K 战报）：

```bash
minimap-renderer --replay "path/to/battle.wowsreplay"
```

Windows 示例（亦可用 `wows-minimap` 或 `python -m render`）：

```bat
minimap-renderer --replay "F:\Replays\20260713_165525_PRSB510-Slava_54_Faroe.wowsreplay"
```

输出文件默认保存在回放同级目录下（可用 `-o` / `--report-path` 自定义）：

```text
battle.mp4            # 1920x1080 (16:9) 60 FPS 小地图战术延时视频
battle-builds.json    # 友方玩家 WoWs ShipBuilder 配装链接
battle-report.png     # 2.4K 超高清战后复盘全景战报长图
```

### 常用场景速查

**仅生成 2.4K 战报（秒级出图，支持四语与行动折叠）：**

```bash
minimap-renderer --replay "battle.wowsreplay" --report-only --lang zh --compact-ops
```

**裁剪高光片段 + 击杀慢放 + 底部事件进度条：**

```bash
minimap-renderer --replay "battle.wowsreplay" \
  --start 04:00 --end 09:30 --slowmo-kills --timeline
```

**经典 8:5（`1920×1200`）或 2K 宽屏（`2560×1440`）或纯小地图无 HUD：**

```bash
minimap-renderer --replay "battle.wowsreplay" --aspect 8:5
minimap-renderer --replay "battle.wowsreplay" --resolution 2560x1440
minimap-renderer --replay "battle.wowsreplay" --no-hud
```

**匿名隐私分享（保留自己昵称可选 `--anon-keep-self`）：**

```bash
minimap-renderer --replay "battle.wowsreplay" --anon --lang en
minimap-renderer --replay "battle.wowsreplay" --anon-keep-self
```

**批量渲染整个目录（跳过已存在输出并隔离单场错误）：**

```bash
minimap-renderer --replay "replays/" -o "outputs/" --skip-existing
```

---

## 命令行参数详解

```text
minimap-renderer --replay PATH [PATH ...]
                 [--replay-red REPLAY2] [--green-tag TAG] [--red-tag TAG]
                 [-o PATH] [--skip-existing] [--no-builds]
                 [--no-report | --report-only] [--report-path PATH]
                 [--fps FPS] [--speed SPEED] [--resolution WIDTHxHEIGHT]
                 [--aspect {auto,16:9,8:5}] [--no-hud] [--quality 1-10]
                 [--interpolation {native,blend,motion,duplicate}]
                 [--codec {h264,h265,av1}] [--encoder {auto,cpu,nvenc,qsv,vaapi,amf}]
                 [--start MM:SS] [--end MM:SS] [--slowmo-kills] [--slowmo-factor FACTOR]
                 [--ending | --no-ending] [--timeline] [--trail-seconds N]
                 [--hide-smoke] [--hide-shots] [--hide-labels] [--hide-ribbons]
                 [--hide-trails] [--hide-ranges] [--hide-mechanics]
                 [--no-chat] [--no-quick-cmd] [--team-tracers] [--no-progress]
                 [--enable-b-mechanics]
                 [--lang {zh,en,ja,ko}] [--anon] [--anon-keep-self] [--compact-ops]
                 [--version]
```

### 输入、批处理与输出控制

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `--replay` | 必填 | 一个或多个 `.wowsreplay` 文件、通配符（如 `replays/*.wowsreplay`）或目录路径 |
| `-o`, `--output` | `None` | 单场模式可指定输出视频/战报文件路径或目录；批量模式须指定输出目录 |
| `--skip-existing` | `False` | 目标输出文件已存在时跳过渲染，适合断点续跑目录批处理 |
| `--no-builds` | `False` | 跳过导出友方 ShipBuilder 配装 JSON（`*-builds.json`） |
| `--no-report` | `False` | 跳过渲染后的 2.4K 战报生成（与 `--report-only` 互斥） |
| `--report-only` | `False` | 仅生成 2.4K 战报长图，跳过视频与配装导出（与 `--no-report` 互斥） |
| `--report-path` | `None` | 自定义战报保存路径（单场）或目录（批量） |
| `--replay-red` | `None` | 双视角合流模式：指定敌方阵营回放文件（不可与 `--report-only` 同用） |
| `--green-tag` / `--red-tag` | `""` | 双视角模式下绿队 / 红队名称标签 |
| `--version` | — | 打印当前 `minimap-renderer` 版本号并退出 |

### 视频编码与画布布局

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `--fps` | `60` | 输出视频帧率（`> 0`；`native` 模式下需满足 `--fps >= --speed`） |
| `--speed` | `15` | 延时播放倍速（例如 `15` 代表约 15 倍速浓缩整场战斗） |
| `--resolution` | `1920x1080` | 原生渲染分辨率（正偶数；HUD 模式支持宽高比 `1.55–2.40`，如 `1920x1080`、`2560x1440`、`1920x1200`） |
| `--aspect` | `auto` | 未显式指定 `--resolution` 时的预设比例：`auto` / `16:9`（`1920x1080`） / `8:5`（`1920x1200`） |
| `--no-hud` | `False` | 隐藏右侧 HUD 面板，未显式传 `--resolution` 时自动推导纯小地图尺寸（`1016x1080` / `1130x1200`） |
| `--quality` | `8` | 编码质量（`1-10`），`8` 约对应 CRF/CQ `20`，兼顾清晰文字与体积 |
| `--interpolation` | `native` | 帧插值模式：`native`（单视角推荐）、`blend`（双视角默认）、`motion`、`duplicate` |
| `--codec` | `h264` | 视频编码格式：`h264`（兼容性最佳）、`h265`（高压缩率）或 `av1` |
| `--encoder` | `auto` | 编码后端：`auto` 自动探测硬件并回退 CPU，或显式指定 `cpu`/`nvenc`/`qsv`/`vaapi`/`amf` |

### 切片、节奏与图层控制

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `--start` / `--end` | `None` | 裁剪战斗起止时刻，支持 `MM:SS`、`HH:MM:SS` 或纯秒数（要求 `start < end`） |
| `--slowmo-kills` | `False` | 在舰船击杀前后窗口自动平滑慢放 |
| `--slowmo-factor` | `0.33` | 击杀慢放时的倍速系数（范围 `(0, 1]`） |
| `--ending` / `--no-ending` | 自动 | 强制显示或跳过终局 `VICTORY/DEFEAT/DRAW` 横幅（截断片段默认跳过） |
| `--timeline` | `False` | 在画布底部启用独立事件进度条（击杀、占点、慢放刻度） |
| `--trail-seconds` | `45` | 舰船淡出尾迹时长（战斗秒数，`0` 关闭） |
| `--hide-smoke` / `--hide-shots` | `False` | 隐藏烟幕图层 / 炮弹弹道图层 |
| `--hide-labels` / `--hide-ribbons` | `False` | 隐藏海图舰名血条标签 / 右侧丝带与勋章区 |
| `--hide-trails` / `--hide-ranges` | `False` | 隐藏舰船尾迹 / 射程与隐蔽参考圈 |
| `--hide-mechanics` | `False` | 隐藏风暴、飞艇、增益球、导弹、水雷等特殊机制图层 |
| `--no-chat` / `--no-quick-cmd` | `False` | 关闭聊天面板（视频+战报）/ 仅隐藏视频聊天中的无线电 `[CMD]` 指令 |
| `--team-tracers` | `False` | 按敌我阵营着色炮弹弹道（默认按 AP/HE/SAP 弹种着色） |
| `--no-progress` | `False` | 关闭终端 `tqdm` 进度条 |
| `--enable-b-mechanics` | `False` | 启用 B 类扩展协议提取（RPF 定位扇区、传奇舰长天赋触发、开火惩罚与炮弹详情） |

### 多语言、隐私与战报选项

| 参数 | 默认值 | 说明 |
| --- | ---: | --- |
| `--lang` | 未指定 | 指定 `zh`/`en`/`ja`/`ko`；未传时视频 HUD 默认 `en`、2.4K 战报默认 `zh`，显式传入则两者同步使用该语言 |
| `--anon` | `False` | 全域脱敏玩家昵称、军团标签与账号/军团 ID（同时覆盖视频与战报） |
| `--anon-keep-self` | `False` | 脱敏其余全部玩家但保留录制者本人昵称与军团信息 |
| `--compact-ops` | `False` | 行动模式战报中折叠低输出 AI 增援波次为汇总行，显著压缩长图高度 |

---

## 视频编码器与插值模式

### 视频编码器（`--codec` 与 `--encoder`）

在默认的 `--encoder auto` 模式下，程序会先缓存解析 FFmpeg 已编译的编码器列表，直接跳过未编译后端（Windows 跳过 VAAPI），再按 **NVIDIA NVENC → Intel Quick Sync (QSV) → Linux VAAPI → AMD AMF** 顺序实测真实单帧编码能力；若当前环境无可用 GPU，则自动回退至 CPU 编码器。

| 编码格式 | NVIDIA (`nvenc`) | Intel (`qsv`) | Linux (`vaapi`) | AMD (`amf`) | CPU 回退 (`cpu`) | 特点与适用场景 |
| --- | --- | --- | --- | --- | --- | --- |
| `h264` | `h264_nvenc` | `h264_qsv` | `h264_vaapi` | `h264_amf` | `libx264` | 浏览器、社交平台与播放器兼容性最好，**默认推荐** |
| `h265` | `hevc_nvenc` | `hevc_qsv` | `hevc_vaapi` | `hevc_amf` | `libx265` | 同等画质下体积更小（带 `hvc1` 标签） |
| `av1` | `av1_nvenc` | `av1_qsv` | `av1_vaapi` | `av1_amf` | `libsvtav1` / `libaom-av1` | 压缩率最高；系统 FFmpeg 含 `libsvtav1` 时自动优先启用 |

> [!TIP]
> **Docker / LXC / Linux NAS 硬件加速提示**：
> - 显式指定 `--encoder qsv` 或 `--encoder vaapi` 初始化失败时会直接报错；Intel Linux NAS 建议保持 `--encoder auto`。
> - 容器使用 VAAPI 需挂载 `/dev/dri/renderD128`（可通过 `VAAPI_DEVICE` 覆盖）、赋予 `render` 组权限并安装媒体驱动；若捆绑二进制不含 VAAPI，可设置 `IMAGEIO_FFMPEG_EXE=/usr/bin/ffmpeg`。

### 帧插值模式（`--interpolation`）

| 模式 | 工作原理 | 推荐用途 |
| --- | --- | --- |
| `native` | 在渲染引擎内对舰船坐标、航向、飞机、炮弹与鱼雷做物理状态时间插值 | **单视角默认推荐** |
| `blend` | 通过 FFmpeg `framerate` 滤镜混合相邻源帧 | **双视角默认** / 兼容旧版 |
| `duplicate` | 直接复制源帧匹配目标帧率，开销最低 | 极限追求速度 / 双视角无重影 |
| `motion` | 调用 FFmpeg `minterpolate` 双向运动补偿，CPU 开销大 | 仅限实验性测试 |

---

## 双阵营上帝视角合流（`--replay-red` / `RenderDual`）

针对军团战、锦标赛或训练房复盘，如果同时拥有同一场对局（相同 `game_arena_id`、相同客户端版本且分属敌对阵营）的两份回放文件，推荐直接使用内置 CLI 合流渲染：

```bash
minimap-renderer \
  --replay "team_alpha.wowsreplay" \
  --replay-red "team_bravo.wowsreplay" \
  --green-tag "Alpha" \
  --red-tag "Bravo" \
  -o "minimap_dual.mp4"
```

如需在 Python 脚本中调用 `RenderDual`（注意渲染 `1920x1080` / `1920x1200` 等带右侧面板分辨率时请传入 `logs=True`；若仅渲染纯小地图则保持 `logs=False` 并使用如 `(1016, 1080)` 或 `(800, 850)`）：

```python
from replay_parser import ReplayParser
from renderer.render import RenderDual

with open("team_alpha.wowsreplay", "rb") as f1, open("team_bravo.wowsreplay", "rb") as f2:
    alpha_data = ReplayParser(f1, strict=True).get_info()["hidden"]["replay_data"]
    bravo_data = ReplayParser(f2, strict=True).get_info()["hidden"]["replay_data"]

    RenderDual(
        alpha_data,
        bravo_data,
        green_tag="Alpha",
        red_tag="Bravo",
        logs=True,
        lang="zh",
    ).start(
        "minimap_dual.mp4",
        fps=30,
        speed=15,
        resolution=(1920, 1080),
        interpolation="blend",
    )
```

> 注：`RenderDual` 对齐双端整数事件时间轴，不支持 `native` 插值模式，CLI 默认自动切换为 `blend`（也可手动指定 `duplicate`）。

---

## 版本兼容性、自动化更新工具与问题反馈

- **支持最新版本**：当前完整支持 **`0.11.6` ~ `15.11.0`** 全系列版本（采用去重 `defs_store` 与 S3 分层压缩资源），兼容随机战、排位战、军团战、对决、人机、飞艇护航、军备竞赛及 PvE 行动模式。
- **新版本自动化适配工具**：维护者与贡献者可使用内置的零污染数据更新管线与协议健康自检 CLI 快速跟进新游戏补丁：
  ```bash
  # 1. 只读提取游戏资源到临时目录、入库 entity_defs、生成 S3 增量资源与四语词库，并自动体检
  python tools/update_game_data.py \
    --wows-path "D:\Games\World_of_Warships" \
    --version 15.12.0 \
    --replay replays/sample.wowsreplay

  # 2. 独立执行协议 Schema Diff、资源/消耗品审计与回放冒烟测试
  python tools/protocol_health.py diff 15_11_0 15_12_0
  python tools/protocol_health.py audit --version 15_12_0
  python tools/protocol_health.py smoke --replay "replays/*.wowsreplay"
  ```
- 如遇解析报错或渲染异常，请使用 [Bug Report 表单](https://github.com/In-dor/minimap_renderer/issues/new?template=bug_report.yml) 提交反馈，附上客户端版本、服务器区域、Python 版本、操作系统、完整命令与堆栈日志以及可复现的 `.wowsreplay` 压缩包。

---

## 源码开发与测试

克隆仓库并按平台创建虚拟环境、安装开发依赖（`pyproject.toml` 中的 `[dev]` 扩展）：

```bash
git clone https://github.com/In-dor/minimap_renderer.git
cd minimap_renderer
```

### Windows

```bat
py -3.10 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
pytest tests -m "not slow" -W error::FutureWarning
```

### Linux

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
pytest tests -m "not slow" -W error::FutureWarning
```

完整端到端回放回归测试可执行 `pytest tests -m slow -v`；代码风格检查使用 `ruff check src tests`。更多流程详见 [贡献指南](.github/CONTRIBUTING.md)。

---

## 项目沿革与致谢

本仓库复刻并演进自已归档的 [WoWs-Builder-Team/minimap_renderer](https://github.com/WoWs-Builder-Team/minimap_renderer)，在此基础上持续跟进新版客户端协议适配，重构了原生 16:9 高清时间插值流水线、新机制可视化图层、四语 2.4K 全景复盘战报系统以及自动化版本维护工具链。

衷心感谢原项目维护者 `notyourfather`、`Trackpad` 及历代社区贡献者，同时感谢 Monstrofil 开发的 [replays_unpack](https://github.com/Monstrofil/replays_unpack) 为回放数据包解包奠定的坚实基础。

## 许可证

本项目基于 [GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE) 开源发布。
