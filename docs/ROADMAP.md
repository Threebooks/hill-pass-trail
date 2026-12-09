# ROADMAP — 完整赛车游戏化 + 联机系统

> 本文档是「把 Hill Pass Trail 从无尽跑酷改造成完整赛车游戏，并加入联机系统」的
> 实施蓝图。所有数字契约以 `SPEC_LOCK.md` 为准，模块清单以 `ARCHITECTURE.md` 为准。
> 本文档记录**为什么**这么改和**按什么顺序**改。

---

## 0. 工作区布局与开发约定

> **本项目此后的一切开发都发生在下面这个目录里**，除非用户另有明确指定。

```
D:\软件安装\桌面管理\收纳路径\赛车游戏\游戏开发\开发文件\
├─ Racing car\                  ← 唯一的主开发目录（当前版本）
│  ├─ src\                      14 个运行时模块（IIFE，挂在 window.PV）
│  ├─ docs\                     架构与契约文档（含本文件）
│  ├─ scripts\                  build.py（确定性打包）、check_hygiene.py
│  ├─ qa\                       verify_gates.py（8 道门禁）、probe_runtime.py、
│  │                            probe_features.py、probe_steering.py（转向方向回归）、
│  │                            probe_playthrough.py（全流程实机探针）、
│  │                            probe_graphics.py（图形开关契约）、bench_fps.py（帧时间基准）
│  ├─ .github\workflows\        CI：语法 → 构建 → 卫生 → 门禁 → 运行时探针
│  ├─ index.html                构建产物（单文件，勿手改）
│  ├─ .venv\                    QA 用虚拟环境（143 MB，已 gitignore）
│  └─ qa_out\                   门禁产出的场景截图（已 gitignore）
└─ 备份文件夹\
   └─ Racing car\               ← 改造前的原始快照（28 文件，1.8 MB，逐字节留存）
```

**约定**

1. **所有源码、脚本、文档、产物一律落在 `开发文件\Racing car\` 内**，不要写到系统临时目录或工作区其他位置。
2. `index.html` 是**构建产物**，永远不要直接编辑它 —— 改 `src/`，然后跑 `python scripts/build.py`。
3. 每次改动后必须跑通全部门禁（见 §6 退出标准）。
4. `备份文件夹\Racing car` 是 **git 接入前的原始快照**，只作历史回滚点，不要在里面开发。
5. 需要临时脚本时，写进 `qa/` 或 `scripts/` 并变成可复用的项目工具，而不是留在临时目录。

### 版本控制

仓库根 = `开发文件\Racing car\`（`.github/workflows/ci.yml` 只有在仓库根才生效）。

| 项 | 值 |
| :--- | :--- |
| 分支 | `main`（CI 的 `push`/`pull_request` 都指向 `main`） |
| 基线提交 | `4197461` — 引擎基线 + Phase 0 联机地基 |
| 行尾 | `.gitattributes` 强制所有文本 `eol=lf`；仓库级 `core.autocrlf=false` + `core.safecrlf=true`（覆盖本机全局 `autocrlf=true`） |
| 忽略 | `.venv/`、`qa_out/`、`__pycache__/`、`node_modules/` |
| 未推送 | 尚未配置远端（remote），目前是纯本地仓库 |

> **行尾是这个项目的硬约束**：`build.py` 与 `check_hygiene.py` 都要求 `index.html` 为 LF。
> 本机全局 `core.autocrlf=true` 会在检出时把 LF 转成 CRLF，因此仓库级配置与
> `.gitattributes` 两者缺一不可。

---

## 1. 已确认的产品决策（2026-12-09）

| 决策项 | 选择 | 影响 |
| :--- | :--- | :--- |
| 游戏形态 | **双模式**：无尽 + 赛道竞速 | 保留现有无尽投入，新增闭合赛道 + 圈速 + 对手 |
| 联机同步模型 | **客户端权威 + 服务端校验** | 延迟最低、实现最简；需要反作弊校验层 |
| 服务器托管 | **先做本地局域网** | 无需公网 IP / 域名 / TLS；协议按可迁移到公网设计 |
| 同时在线人数 | **2–4 人** | 同步频率 20 Hz、带宽 < 10 KB/s/房间 |

**非目标（本期不做）**：公网托管、大厅匹配服务、观战系统、跨平台账号、云存档。

---

## 1. 为什么必须改造现有代码

现状是**可变步长 + 无限延伸**的架构，直接加联机会在三处崩掉：

| 现状 | 位置 | 联机下的后果 |
| :--- | :--- | :--- |
| 主循环是变步长（`rawDt` 钳制 4–45 ms 后做 0.35 系数平滑） | `hud_audio.js:3065` | 两端物理积分步长不同 → 车辆状态缓慢分岔 |
| 只渲染一辆车 | `rallycar.js` / `frame_post.js` | 看不到对手 |
| 没有主菜单体系（只有 `#pauseOverlay` 设置浮层） | `shell_head.html:1098` | 没有赛道选择 / 结算 / 车库入口 |

**已经具备、不需要重做的地基**（实测确认）：

- `mulberry32` 种子化 PRNG + `track.reset(seed)` → `_deterministicSeed=true`，
  **同种子必然生成同一条赛道**，且已被 5 种子门禁验证（`maxRoadProfileDelta = 0.0016`）。
  → 联机只需「服务器下发种子，所有客户端 `reset(seed)`」。
- `stepOnce(dt)` 固定步进入口 + 46 个 `window.__G` 探针 + Playwright 无头门禁
  → 可直接扩成「双客户端同步测试」。
- 轨道相对坐标系 `(s 弧长, lat 横向偏移)`
  → 网络同步天然省带宽，状态天然可插值。
- `Math.random` **只出现在音频与粒子**里，不触碰车辆状态
  → 车辆状态哈希是确定性的（门禁 7 已验证）。

---

## 2. 阶段划分

每个阶段都必须**通过全部既有门禁**才能进入下一阶段。门禁即验收标准，不靠人工肉眼。

### P0 — 地基（✅ 本轮完成）

| 交付物 | 说明 |
| :--- | :--- |
| `src/sim_state.js` | `PV.SimState`：联机协议的唯一编解码点。104 字节包（8 字节包头 + 3 输入 f32 + 21 车状态 f32） |
| 固定步长主循环 | 仿真固定 1/60 s 累加器 + `MAX_SIM_STEPS=5` 死亡螺旋保护；渲染仍在显示器刷新率 |
| 视觉姿态插值层 | `RallyCar.visPos/visYaw/visModelMat`；`updateVisualPose(alpha)` 在两次仿真之间插值，120/144 Hz 屏不抖 |
| 相机移到渲染帧率 | 相机是视觉系统，跟随插值姿态；此前它在仿真帧率更新 |
| 新增 `__G` 探针 | `getFixedStep()` / `stepFixed(n)` / `getSimState()` / `getSimHash()` / `applySimState()` |
| 新增门禁 7 | 固定步长确定性：同种子同 tick 序列 → 状态哈希逐位相同 |
| 新增门禁 8 | `PV.SimState` 往返无损：pack → apply → pack 字节相同，包长恒为 104 |

### P1 — 输入与设备层

| 交付物 | 说明 |
| :--- | :--- |
| `src/input_manager.js` | 设备无关输入抽象，统一输出 `{steer, throttle, brake, handbrake, boost}`。现有键盘 / 手柄 / 触控三路全部收编到这里 |
| 手柄深化 | 当前手柄支持只有 8 行（`hud_audio.js:2712`，只读 `pads[0]` 的 `axes[0]` 与 `buttons[4/5/6/7]`）。需要：多手柄、死区 + expo 曲线、轴/键重映射、D-Pad 菜单导航、震动 |
| 键位重绑定 UI | 当前 `KeyW/KeyA/KeyS/…` 硬编码 |
| 移动端打磨 | 横竖屏策略、`safe-area`（刘海）、高刷适配、**动态分辨率降级**（按实测帧率自动调渲染缩放）、后台暂停、`navigator.vibrate` 触觉反馈 |

> 动态分辨率降级对千元安卓机是救命项，比联机更直接影响留存，务必做。

### P2 — 菜单与存档

| 交付物 | 说明 |
| :--- | :--- |
| `src/menus.js` | UI 状态机：主菜单 / 模式选择 / 赛道选择 / 车库 / 结算 / 暂停。键盘 + 鼠标 + 手柄 + 触控四路导航 |
| `src/save_profile.js` | 版本化存档 schema：最佳圈速表、车库、进度、设置。当前 `localStorage` 只有 `hpt_best_score` 等散键 |

### P3 — 赛道竞速模式

| 交付物 | 说明 |
| :--- | :--- |
| `src/circuits.js` | **闭合赛道生成器**。现状：中心线永远向前不闭合。做法：按「直道 + 圆弧」序列布局，令总转角恰为 2π，并解算各段长度使首尾相接，再复用现有 33 个模板的曲率/高程剖面 |
| `src/race_session.js` | 圈数、计时、分段（sector）、最佳圈、幽灵回放、名次表 |
| 圈数与 `s` 回绕 | 现状 `s` 单调递增，需在赛道长度处回绕 |
| `src/ai_driver.js`（可选） | AI 对手沿 racing line 的控制器。2–4 人真人局可先不做 |

### P4 — 联机（客户端权威 + 服务端校验）

| 交付物 | 说明 |
| :--- | :--- |
| `server/` | Node.js + `ws`。**不跑权威物理**，只做：房间注册、种子下发、状态转发、合法性校验、名次与圈数统计、掉线处理 |
| `src/net_client.js` | WebSocket 客户端：连接、房间码、心跳/RTT、状态上行（20 Hz）、下行批处理、远端车插值缓冲 |
| `src/remote_cars.js` | 远端车渲染。当前 `RallyCar` 每实例自建网格，需要把车身/车轮网格提取为共享资源，N 个远端车复用同一套 VAO |
| 反作弊校验 | `PV.SimState.validateCarState()` 已提供基础合理性检查（速度上限、横向偏移上限、弧长上限）。服务端需补：逐帧位移连续性、输入频率上限 |

**协议草案**（控制消息 JSON，状态消息二进制）：

```
C→S  hello        {name, version}
C→S  room_join    {room, name}
S→C  room_state   {room, players[], seed, mode}
S→C  start        {seed, mode, startAt}
C→S  state        <binary 104B>         @20 Hz
S→C  state_batch  <binary N×104B>       @20 Hz
C→S  event        {type:'lap', lap, timeMs}
C→S  ping / S→C  pong
```

带宽：4 人 × 104 B × 20 Hz ≈ **8.3 KB/s**，局域网完全无压力。

### P5 — 发布

| 交付物 | 说明 |
| :--- | :--- |
| **PWA** | `manifest.json` + service worker。手机浏览器「添加到主屏幕」即可离线全屏游玩 —— 这是「电脑手机都能玩」最短的路径，且不依赖应用商店审核。**可以独立于联机单独交付** |
| CI 扩展 | 增加多人同步测试 job（两个 headless 客户端连同一房间，断言状态收敛） |
| 局域网部署说明 | 一条命令启动服务器 + 打印本机局域网 IP 供其他设备加入 |

> **构建形态保持单文件**：客户端仍是一个 `index.html`，零运行时依赖。PWA 的
> `manifest.json` 与 service worker 是两个极小的旁挂静态文件，不影响「游戏本体单文件」这个卖点。

---

## 3. 新增模块总表

| 模块 | 阶段 | 职责 |
| :--- | :---: | :--- |
| `src/sim_state.js` | P0 ✅ | 联机状态编解码（唯一权威格式） |
| `src/input_manager.js` | P1 | 设备无关输入抽象 + 重映射 |
| `src/menus.js` | P2 | UI 状态机与菜单 |
| `src/save_profile.js` | P2 | 版本化存档 |
| `src/circuits.js` | P3 | 闭合赛道定义与生成 |
| `src/race_session.js` | P3 | 圈数 / 计时 / 名次 |
| `src/ai_driver.js` | P3（可选） | AI 对手 |
| `src/net_client.js` | P4 | WebSocket 客户端 |
| `src/remote_cars.js` | P4 | 远端车渲染与插值 |

新增后客户端共 **21 个模块**，需同步更新 `scripts/build.py` 的 `MODULES` 列表、
`docs/ARCHITECTURE.md` 模块表、`docs/SPEC_LOCK.md`。

---

## 4. 风险登记

| 风险 | 影响 | 缓解 |
| :--- | :--- | :--- |
| 客户端权威 = 可作弊 | 作弊玩家可瞬移/加速 | 服务端校验：速度上限、位移连续性、输入频率；成绩只认服务端计时 |
| 跨引擎浮点不一致 | 若将来改用 lockstep，`Math.sin/cos` 可能差 1 ULP | 本期用客户端权威，**不需要**跨端严格一致；赛道几何靠同种子保证（纯 PRNG，无三角函数参与生成） |
| 闭合赛道生成器难度高 | P3 的主要工作量 | 先做 2–3 条手工编排赛道（固定模板序列），再做自动生成 |
| 远端车网格复用重构 | 触及 `rallycar.js` 绘制路径 | 复用 P0 已建立的 `visModelMat` 抽象；抽网格时保持单车主路径零改动 |
| 无版本库 | 大改无法回滚 | ✅ 已解决：`git init` 于 `Racing car\`，分支 `main`，基线提交 `4197461`，已通过克隆重建验证。`备份文件夹\Racing car` 另存改造前原始快照 |

---

## 5. 建议执行顺序

```
P0 地基 ──► P1 输入设备 ──► P2 菜单存档 ──► P3 赛道竞速 ──► P4 联机 ──► P5 发布
  ✅完成         单机体验         可玩性         新玩法        核心目标        分发
```

P5 的 PWA 部分**可以提前**，与 P1–P3 并行开发，因为 PWA 只依赖静态发布。

---

## 6. 每阶段的退出标准

统一为：**`build.py --check` PASS + `check_hygiene.py` PASS + `node --check` 14/14 +
`qa/verify_gates.py` PASS（0 errors / 0 failures）**，且新增功能对应的门禁必须存在。

---

## 7. 本轮已完成的功能增量（2026-12-09）

| 交付物 | 说明 | 验证 |
| :--- | :--- | :--- |
| 路书（屏幕领航牌）随语言切换 | 设置界面选简体中文 / English / 日本語，路书主牌、修正词、距离单位（`m` / `米`）与“下一个弯”卡片同步切换。事件只存语义键（`callKey` / `modKey`），文案在渲染时生成 → 切语言不重扫赛道、不改变所报事件。**语音领航仍统一纯英文 (EN-US)** | `qa/probe_features.py` |
| 车辆倒车挡 | `D` / `R` 两挡。停稳后按 `X`（手柄 B、移动端 REV）换挡；`R` 挡油门向后推车，最高 23 km/h，横向/偏航按**带符号的纵向速度**求解（倒挡时胎向后滚，前轮滑移角的转向项取反，因此与真车一致：倒挡打方向车头反向摆动），并带 ESP 辅助。挡位显示 `D` / `R`，倒挡时追尾相机翻转为倒车视角，路书隐藏、语音静音 | `qa/probe_features.py` + `qa/probe_steering.py` + `qa/verify_gates.py` |
| 帧率 P0：手动渲染倍率不再被预设清空 + `MED` 预设 dpr 1.15 → 1.00 | `setQuality()` 不再清空 `dprOverride`；再点一次同一张预设卡片 = 完整重应用该预设。`MED` 渲染倍率降到 1.00（同场 A/B 实测 **126.6 → 159.7 fps，+26 %**）。契约见 `SPEC_LOCK.md` §4 / §9 | `qa/probe_graphics.py` + `qa/bench_fps.py` |
| 车辆视觉层抽出 + 网格共享化 | 新增 `src/car_visual.js`：`PV.CarVisualAssets`（7 个网格 + 2 个 shader program，每个 GL context 只创建一次、**所有车共享**）与 `PV.CarVisual`（每车绘制状态）。`PV.RallyCar` 退化为纯物理层，只发布姿态、不碰 VAO。固定步长状态哈希 `e3054c3d` 重构前后逐位一致 | `qa/verify_gates.py`（门禁 7）+ `qa/probe_graphics.py` |

---

## 8. 性能实测与帧率优化（2026-12-09）

> 工具：新增 `qa/bench_fps.py`（每配置独立新页面 + `readPixels` 强制 GPU 同步 + 多次 trial 取中位数 + 两个构建背靠背配对测量）。所有数字都在 **1600×900** 下实测。

### 8.1 结论：瓶颈是填充率，不是物理也不是场景复杂度

`MED` 预设、1600×900、同一台机器空闲时 2 次 trial 取中位数（基线 124.6 fps / **9.24 ms**；逐项用"关掉某项后省下的时间"测量）：

| 项 | 实测 | 帧时间占比 |
| :--- | :--- | :---: |
| 仿真（固定步长 1/60 s） | **0.08 – 0.12 ms / 帧** | **~1 %** —— 物理完全不是瓶颈 |
| 帧时间 vs 像素数 | 呈 **平方** 增长（`dpr` 1.15 → 1.00，帧时间 8.21 → 6.32 ms，fps **+24 %**） | 纯填充率瓶颈 |
| 合成 pass（uber-shader，旁路后省下） | **2.40 ms** | **26 %** |
| └ 镜头光学（`evalLensOptics`，纯 ALU） | 0.76 ms | 8 % |
| └ 体积光 Tyndall（28 趟 × 2 采样 = 56 次/像素） | 0.70 ms | 8 % |
| └ 泛光 bloom（9 次 draw 的金字塔链） | 0.52 ms | 6 % |
| └ 其余（CAS / 三渲二描边 / 动态模糊 / 6 套色分级 / 暗角 / 颗粒） | ~0.4 ms | ~4 % |
| 草叶（实例化草 + 花，密度归零后省下） | 0.81 ms | 9 % |
| MSAA 2×（关掉后省下） | 0.99 ms | 11 % |
| 阴影 1536 → 512 | ≤ 0.5 ms | ≤ 5 % |

> 关键读法：**合成 pass 整体占 26 %，而它内部每个单独的效果都只有 4–8 %**。所以"把体积光拆成半分辨率"这类微优化最多拿 8 %，远小于把渲染倍率从 1.15 降到 1.00（**+24 %**）。

### 8.2 与上一版（HEAD）的配对 A/B —— 本轮功能改动**没有**造成帧率回退

两个构建**背靠背在同一时间窗口**测同一个配置（`--html 当前 --html 基线`，构建顺序逐 trial 翻转），2 次 trial 取中位数：

| 配置 | 当前构建 | HEAD 基线 | 差异（基线 vs 当前） |
| :--- | ---: | ---: | ---: |
| `low` | 178.9 fps | 171.1 fps | **−4.4 %** |
| `med` | 131.9 fps | 122.7 fps | **−6.9 %** |
| `high` | 78.8 fps | 72.7 fps | **−7.8 %** |
| `xultra` | 52.1 fps | 52.7 fps | **+1.0 %** |
| `med` @ dpr 1.00 | 164.2 fps | 155.5 fps | **−5.3 %** |

> 机器是共享的（同时有别的程序在抢 GPU），所以绝对 fps 在 **60–200 之间**随负载漂移，**这 ±8 % 就是本机可比的误差下限**。换一次跑（机器更忙时）符号会反过来（+0.4 / −2.4 / +0.3 / −0.8 / +0.1 %）。也就是说：**当前构建从未表现出稳定的劣势**，两个构建在测量噪声内不可区分。

源码层面是决定性的：路书本地化与倒车只碰了 `hud_audio.js` / `rallycar.js` / `glsl_common.js` / `shell_head.html` / `gameplay_mobile.js`，**渲染管线文件（`frame_post.js`、`trees_foliage.js`、`blades_flowers.js`、`track_ground.js`、`textures.js`）一行未改**，`QUALITY_PRESETS` 也一行未改。`frame_post.js` 本轮的唯一改动是**初始化期**的（预设克隆 + 新增 override 字段），逐帧路径的 shader 源码完全没动。

> 因此“之前 100 帧、现在 60 帧”**不是代码回退**，只能是运行条件变了：分辨率 / 画质预设 / 渲染倍率 / 显示器刷新率。

### 8.3 最可能的原因：切画质预设会**清空**手动设置的渲染倍率

`FramePostRenderer.setQuality()` 里有 `this.dprOverride = null`，切预设时手动调过的「渲染倍率」被重置回预设值（`med` = 1.15）。用户此前为了跑 100 帧把倍率调到 0.75–1.0，一旦点了画质预设卡片就悄悄跳回 1.15。

> ✅ **已修复（2026-12-09）**：切预设不再清空手动倍率；**再点一次同一张预设卡片** = "完整重应用该预设"，会把渲染倍率恢复成预设值；`setCustomOption('dpr', null)` 也会回到"跟随预设"。`qa/probe_graphics.py` 已把这三条行为固化成断言。

### 8.4 优化方案（按实测收益排序）

| 优先级 | 措施 | 预期收益 | 状态 |
| :--- | :--- | :--- | :--- |
| **P0** | 切预设时**保留**用户手动渲染倍率（或 UI 明确提示会重置） | 找回被抹掉的帧率，零画质损失 | ✅ 已落地（`qa/probe_graphics.py` 固化断言） |
| **P0** | `MED` 预设 `dpr` 1.15 → **1.00** | 同场 A/B（3 trial 中位数）：**126.6 → 159.7 fps（+26 %）**，帧时间 8.81 → 6.85 ms | ✅ 已落地（`SPEC_LOCK.md` §4） |
| **P0** | 渲染倍率滑块下限 75 → 50，并把「自动（动态分辨率）」接进 ROADMAP P1 | dpr 0.85 约 +57 %，0.75 约 +75 %，0.60 约 +143 % | ⬜ 未做 |
| **P1** | 把合成 pass 整体降到半分辨率（而不是单独拆某一个效果） | 上限 **−2.4 ms / +26 %**；只拆单个效果只有 4–8 %，不值得 | ⬜ 未做 |
| **P1** | `MSAA` 暴露为可调项（`med` 的 2× MSAA 实测占 **11 %**） | 关掉 2× → 0 约 +7 %；4× 比 2× 再慢 ~4 % | ✅ 运行时开关已加（`setCustomGraphics('msaa', n)`），**UI 未接** |
| **P2** | 草叶密度 / 阴影精度 / 泛光 暴露为可调项 | 草叶 9 %、阴影 ≤5 %、泛光 6 %，作为兜底手段 | ✅ 运行时开关已加，**UI 未接** |
| **P2** | 体积光 28 趟采样降到半分辨率 | 仅 8 %，**性价比低，建议不做** | ⬜ 建议不做 |

> 结论一句话：**这个项目的帧率问题只有一个真正的杠杆——渲染分辨率。** 后期链拆分的上限（约 26 %）和降 MSAA（约 7 %）加在一起都抵不上把倍率从 1.15 降到 1.00（**+24 %**），而且前者要动 shader。

### 8.5 新增的运行时图形开关（本轮落地）

`FramePostRenderer.setCustomOption()` 现在支持：`dpr` / `shadowSize` / `msaa` / `grassDensity` / `lensQuality` / `kuwahara` / `ssr` / `bloom`，外加一个调试用的 `composite`（旁路整个合成 pass，用来分离后期链成本）。
`QUALITY_PRESETS` 改为**克隆后使用**，运行时覆盖永远不会污染全局预设表。契约见 `SPEC_LOCK.md` §9。

---

## 9. 车辆资产路线评估：程序化几何 → glTF / GLB（2026-12-09）

### 9.1 技术上完全可行，本地跑没有任何障碍

- WebGL2 原生能画 glTF 2.0，**不需要引入 three.js**。手写一个最小 GLB 解析器（GLB 容器 + JSON/BIN chunk + accessors/bufferViews + mesh/primitive + material/texture + node 层级）约 300–450 行 JS，压缩后 15–20 KB；PNG/JPEG 用浏览器自带的 `createImageBitmap` 解码，不必自带解码器。
- 资产打包两条路：
  - **内嵌**：GLB → base64 → 塞进单文件 `index.html`（体积 +33 %）。一辆车必须压到 **1K 贴图 + 精简网格**（~300–600 KB GLB），否则 830 KB 的单文件会膨胀到好几 MB。
  - **外置**：`assets/car/*.glb` + 本地静态服务。`fetch` 在 `file://` 下会被 CORS 拦截，必须走 http。这是"很多车 + 改装"的必然选择 —— 几十辆车不可能全塞进单文件。
- **显存是更硬的约束**：glTF 惯用 2K PBR 贴图，一张 RGBA 2K = 16 MB；一辆车 4 个材质 × (baseColor + ORM + normal) = 12 张 ≈ **190 MB**。必须 1K + mipmap，或 KTX2/Basis 转码。

### 9.2 但"换更重的模型"在当前管线下会**更慢**，不是更快

现状一辆车 ≈ **13 次 draw call**（车身 / 内饰 / 方向盘 / 玻璃 / 雨刷 ×3 / 轮子 ×4 / 接触阴影 / 阴影 pass）。实体模型的顶点数、材质数、贴图显存都更高，直接换上去只会掉帧。

### 9.3 正确的顺序：先拆层，再换资产

> ✅ **第 1 步已落地（2026-12-09）**：新增 `src/car_visual.js`，把车辆拆成**物理层**（`PV.RallyCar`，只管仿真与姿态发布）和**视觉层**（`PV.CarVisual` / `PV.CarVisualAssets`，只管网格、program 与 draw call）。7 个网格与 2 个 shader program 改为**每个 GL context 只创建一次、所有车共享**（此前每辆车各自建一套）。物理层不再碰任何 VAO / program。

1. **`src/car_assets.js`** —— GLB 加载器 + 资产注册表（`carId → { body, glass, wheels[], mats[] }`）。挂载点已就位：`PV.CarVisualAssets` 就是当前的"程序化资产"，换成 GLB 时只替换这一层。
2. **`src/car_visual.js`** —— ✅ 已完成（见上）。`PV.CarVisual` 只消费姿态（pos / yaw / pitch / bank / steer / wheelSpin），不碰物理；物理层只发布姿态。这与 P4 的 `src/remote_cars.js` 是同一件事，可以合并推进。
3. **实例化**：车身 1 次 instanced draw（同一款车的所有实例）+ 轮子 1 次 instanced draw + 玻璃 1 次 → N 辆车 ≈ **3–4 次 draw call**，而不是 13N。`PV.createInstancedMesh()` 已经存在（树木 / 草 / 道具都在用）。
4. **LOD**：远处车换低模或 impostor 贴图。
5. **车库 / 展厅走独立轻量渲染路径**：现在的后期是一个 uber-shader（每像素约 105 次纹理采样），展厅必须绕开 SSR / 体积光 / 镜头雨滴 / 动态模糊，否则 N 辆车 × 全套后期会立刻爆。

### 9.4 改装的正确数据模型

| 类型 | 载体 | 实现 |
| :--- | :--- | :--- |
| 车漆 / 贴花 | **数据** | per-instance uniform（`uCarPaint`）+ 贴图图集分区 |
| 轮毂 / 轮胎 | **网格集** | 2–4 个变体网格，切换时换 mesh |
| 包围 / 尾翼 / 行李架 | **可选附加网格** | per-instance 可见性开关 |
| 马力 / 重量 / 轮胎抓地 / 悬挂 | **纯数值** | 物理参数表，与视觉完全解耦 —— 这才是改装影响手感的正确位置 |

现有车辆 shader 已经在用**顶点材质 ID**（`aAttr.x` → `vMatId`，0–12 共 13 种材质分支），这正是 glTF 迁移的抓手：把 glTF 的 primitive / material 映射成烘进顶点的 matId，就能继续用 1 次 draw call 画完整车身，并直接复用现有 shader 结构。

> ⚠️ 美术风险：现在这辆车"一半是几何、一半是 shader 手艺"——碳纤维编织纹、LED 尾灯、刹车卡钳、仪表盘、湿胎水珠、清漆高光全是 shader 里手写的程序化效果。换成实体模型后这些必须改用贴图重做，否则视觉会明显退化。

### 9.5 关于"实时渲染不是长久之计"

对驾驶游戏来说，**实时渲染就是产品形态本身**（预渲染全屏影像那套在 90 年代后就没落了）。真正的风险不是"实时 vs 预渲染"，而是**每辆车的成本**和**资产体积**。把内容做成数据（glTF + 材质槽 + 改装表）是完全正确的方向；把渲染本身换成预渲染不是。
