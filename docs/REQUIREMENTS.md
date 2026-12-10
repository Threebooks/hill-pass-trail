# 需求台账 · Hill Pass Trail

> 本文件是**活的开发需求清单**。用户每提一条要求，就追加一条记录（编号、日期、原文、状态、落地位置）。
> 开发约定见仓库根 `AGENTS.md`。

## 工作约定（长期有效）

| # | 约定 | 说明 |
|---|---|---|
| C1 | 唯一开发目录 | `开发文件/Racing car`（本仓库）；不另起工程 |
| C2 | 不在 C 盘写东西 | 所有产物留在仓库内或系统临时区 |
| C3 | 不手改 `index.html` | 只改 `src/`，用 `python scripts/build.py` 生成 |
| C4 | 提交前门禁全绿 | `build.py --check` + `check_hygiene.py` + `node --check src/*.js` |
| C5 | 需求先入账 | 新需求先记到本文件，再动代码，完成后写"落地位置" |
| C6 | 中英双语注释 | 代码注释英文；玩家可见文案走 i18n |

## 状态图例

- `待排期` 已记录，尚未开工
- `进行中` 正在改
- `已完成` 已实现并通过门禁
- `搁置` 暂不做（写明原因）
- `已否决` 不做（写明原因）

## 需求清单

| 编号 | 日期 | 需求 | 状态 | 落地位置 / 备注 |
|---|---|---|---|---|
| REQ-001 | 2026-12-09 | 云端 CI 调通 | 已完成 | 2026-12-10 全绿（push `467a39c`）：Static gates / Probe (runtime|steering|graphics) / Headless WebGL2 gates 全部 success。闸门 job 实测 29m34s（SwiftShader、960x540、low、1 帧/预设），预算 step 55 min / job 70 min。二次全绿（push `9e67605`，run 48452534626，2026-12-10 01:56:57Z→02:20:33Z 即 **23m06s** 整轮）：`[boot] 35040ms channel=chromium`、`[gate4] low/med/high/xultra wall=103142/51540/29689/14167ms glErr=0`、`[gate5] total=718649ms scenes=10`、Probe (runtime) `0.27 fps, 1.095 Hz, 4.0/5 substeps` → RENDERER-BOUND PASS。结论：预算 55/70 min 对 23–30 min 的实际耗时留有约 2 倍余量。历史：run #1：JS 语法/构建/卫生 3 项已过；Playwright 软渲染 WebGL2 闸门超 20 分钟未结束（疑似 SwiftShader 太慢）。2026-12-10 复工：闸门降 `--scene-quality low --preset-renders 1 --boot-timeout 240`，每 job 加 `timeout-minutes`，拆 static / webgl-gates / probes 三条轨道，浏览器缓存，失败也上传 `gate_report.json` |
| REQ-002 | 2026-12-09 | 建立需求文档并在本仓库内持续开发 | 已完成 | `AGENTS.md`、`docs/REQUIREMENTS.md` |
| REQ-003 | 2026-12-09 | 最高画质只有 24–35 fps，需要优化到可玩 | 待排期 | 基线实测与方案见 `docs/PERFORMANCE.md`。结论：填充率瓶颈。首选动态分辨率（DRS），其次 MSAA→FXAA、阴影降档 |
| REQ-004 | 2026-12-09 | 做成完整游戏：手机 + 电脑都能玩 | 待排期 | 产品方案见 `docs/GAME_DESIGN.md`（G1–G5 里程碑）。先做 G1 游戏骨架，移动端在 G5 |
| REQ-005 | 2026-12-09 | 增加联机功能 | 待排期 | `docs/GAME_DESIGN.md` §3.5 + `docs/ROADMAP.md` P4；2–4 人房间码，复用 104 B 包与 Node ws |
| REQ-006 | 2026-12-09 | 玩法不再只有无限跑，车辆不再单一 | 待排期 | `docs/GAME_DESIGN.md` §3.1–3.3：具名赛段 + 5 台车 + 计时赛/幽灵/对手赛/无尽/每日挑战。加车前需先抽 `PV.CarSpec` |
| REQ-007 | 2026-12-10 | 完善 CI 调试（原文："完善cl调试"） | 已完成 | 与 REQ-001 合并推进：`.github/workflows/ci.yml` 三轨道重构（static / webgl-gates / probes，各带 `timeout-minutes`、pip 与 Playwright 浏览器缓存、失败也上传报告）；`qa/verify_gates.py` 新增 `--preset-renders`、`--viewport`、`--scenes`、启动失败报告、`[boot]`/`[gate4]`/`[gate5]` 计时日志、**分阶段检查点报告**（被超时杀掉也留下 `"partial"` 阶段）；判定行统一镜像成 `::notice::`/`::error::` 检查注解——GitHub 作业日志必须登录才能下载，注解是匿名唯一可读的遥测通道；`qa/probe_runtime.py` 新增 `--software-gl`/`--viewport`/`--scene-quality`/`--min-frames` 与 renderer-bound 判据（饱和 50% 钳制即通过）；采样改为**等到真实帧再判定**（默认 4 帧、90 s 上限），彻底修掉软件渲染下固定 8 s 窗口偶发 0 帧被误报成「有余量却丢时间」的假红；`frames==0` 单独给出「渲染器从未运行」错误；actions 升到 Node 24 世代（checkout@v5 / setup-node@v5 / setup-python@v6 / cache@v5 / upload-artifact@v7） |
| REQ-008 | 2026-12-10 | 手感与操控性全面重做（原文："现在的手感一点都不好"）；先手感/操控，再 bug，再新玩法，菜单/骨架/加车/联机全部后置 | 进行中 | 第一轮已完成：`src/rallycar.js` 纵向动力按抓地上限封顶 + 扭矩曲线、刹车按抓地封顶、渐进手刹（0.09 s 斜坡）、前轮锁角随车速收紧（155 km/h 14.4°→7.4°）、水洼判定覆盖 54%→8%。0–100 km/h 1.37→4.05 s。第二轮（转向输入曲线/回正、相机跟随、引擎与挡位手感）待做 |

## 待排期 / 未分配需求

（用户后续提出，先记这里，再移入上表）
