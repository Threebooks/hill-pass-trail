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
│  ├─ src\                      13 个运行时模块（IIFE，挂在 window.PV）
│  ├─ docs\                     架构与契约文档（含本文件）
│  ├─ scripts\                  build.py（确定性打包）、check_hygiene.py
│  ├─ qa\                       verify_gates.py（8 道门禁）、probe_runtime.py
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

统一为：**`build.py --check` PASS + `check_hygiene.py` PASS + `node --check` 12/12 +
`qa/verify_gates.py` PASS（0 errors / 0 failures）**，且新增功能对应的门禁必须存在。
