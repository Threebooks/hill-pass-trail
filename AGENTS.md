# AGENTS.md — Hill Pass Trail 开发约定

> 任何在此仓库工作的 AI/人类，先读本文件，再读 `docs/REQUIREMENTS.md`。

## 0. 工作范围（硬约束）

- **唯一的开发目录**：本仓库根（`开发文件/Racing car`）。所有源码、文档、工具、产物都放这里或其子目录。
- **禁止在 C 盘 / 用户目录 / 系统目录创建任何文件或目录**（临时文件用仓库内 `qa_out/` 或系统临时区）。
- 仓库外的 `../../.tools/`（SSH 桥、密钥）仅用于推送 GitHub，不属于游戏工程，勿混入源码。

## 1. 构建（单一真相源 = src/）

`index.html` 是 `scripts/build.py` 从 `src/*.js` + `shell_head.html` + `shell_tail.html` 确定性打包出来的产物（83 万字节，单文件离线可跑）。

- **永远不要手改 `index.html`**。改 `src/`，然后：
  ```
  python scripts/build.py            # 重新构建
  python scripts/build.py --check    # 校验工作区与 src 同步（CI 用）
  ```
- 模块顺序由 build.py 的 `MODULES` 列表固定，新增模块要同时更新它。

## 2. 提交前门禁（必须全绿）

```
python scripts/build.py --check
python scripts/check_hygiene.py
for f in src/*.js; do node --check "$f"; done
```

可选实机回归：`python qa/verify_gates.py --html index.html --save-shots`（需要 Playwright）。

## 3. 文档

- 需求台账：`docs/REQUIREMENTS.md`（用户每提一条需求，追加编号 + 原文 + 状态）
- 架构：`docs/ARCHITECTURE.md`；硬契约（语义 alpha、质量预设、104B 联机包）：`docs/SPEC_LOCK.md`
- 路线图：`docs/ROADMAP.md`；测试钩子（window.__G）：`docs/TESTING_HOOKS.md`
- 性能基线与优化方案：`docs/PERFORMANCE.md`（改渲染管线后必须重测并更新）
- 产品设计与里程碑：`docs/GAME_DESIGN.md`

## 4. 代码风格

- 14 个运行时 IIFE，挂 `window.PV`，无模块系统、无构建期依赖、零外部请求。
- 注释英文为主，UI 文案走 i18n（en/zh/ja）。
- 尊重 `SPEC_LOCK.md` 的语义 alpha 约定，改渲染管线前先读它。
