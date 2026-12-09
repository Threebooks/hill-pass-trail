# SPEC_LOCK — Non-Negotiable Numeric & Shader Contracts

Any refactor, extension, or clean-room reproduction by a human or AI agent MUST preserve these verified contracts. Silent simplification below these floors is a regression.

## 1. Main Framebuffer (`RGBA16F`) Semantic Alpha Contract (`src/frame_post.js`)
Every main-pass fragment shader writes a semantic material ID into `gl_FragColor.a`. All translucent passes MUST use `gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE)` so Alpha semantics are never corrupted.

| `scene.a` Range | Material Class | Exact Post-Process Behavior |
| :--- | :--- | :--- |
| `a < 0.60` or `depth >= 0.9992` | Sky dome & 360° distant mountains | Exempt from CAS sharpening and Kuwahara (`isSkyOrMtn`); god-rays pass through; radial blur attenuated to `0.18x` |
| `0.622 < a < 0.715` | Wet road puddles | Triggers 32-step + 5-step binary-refined SSR (`linZ < 78.0m`); world outline ink attenuated by `1.0 - nearPuddle * 0.96` to eliminate gravel black-ring noise |
| `0.72 < a < 0.92` (written as `0.82`) | Hero car `#22` | Triggers dedicated `1.75px` crisp dark ink outline; **100% exempt from radial motion blur** (`carProtect = 0.0`, blur loop skips `0.72 < ss.a < 0.92`); reflected by near puddles (`linZ < 18.0m`) |
| `a = 1.0` | Terrain, trees, foliage, props, bridges, tunnels | Distance-faded world ink (`depthInk` + restricted `creaseInk`) with `snowPuddleSafe` and `roadZoneSafe` suppression masks |

## 2. Procedural PBR Texture Floors (`src/textures.js`)
- All 21 textures are generated offline-free on Canvas2D at boot using deterministic `mulberry32` PRNG and uploaded with mipmaps + `EXT_texture_filter_anisotropic` (up to `16x`).
- Road mud/aggregate, grass, rock, masonry, brick, wood, birch bark, snow rock, flagstone, and red clay all generate paired Albedo + Sobel Normal/Height maps (`buildSobelNormalWithHeight`).

## 3. Endless Streaming Topology & Floating-Origin Invariants (`src/track_ground.js`)
- Active ring buffer: `ACTIVE_SEGS = 6` segments; 33 templates across 7 themed biomes (`THEMES`).
- Lateral terrain cross-section extends to `±155m` with deep grounding skirts (`CROSS_LATS`) so cliff/valley edges never float.
- **Hard Automated Gates**:
  - `auditTopology(60)`: `selfIntersections === 0`, `maxSeamGap <= 0.005`, `backToBack === 0`.
  - `testOriginShift()`: `nanCount === 0`, `carModelDelta < 0.01` across floating-origin resets.
    `carModelDelta` is measured against the pose the model matrix is designed to encode,
    i.e. `pos + suspBounce` — **not** against the raw `pos`. The sprung-body travel
    (`suspBounce`) is clamped to `[-0.025, 0.065]` and is an intentional visual offset;
    comparing against raw `pos.y` would flag a legitimate bounce as an origin desync.
  - Multi-seed `runInvariants()`: `nanCount === 0`, `maxRoadProfileDelta <= 0.01m`, `carGroundDelta <= 0.05m`.

## 4. Quality Presets (`src/glsl_common.js`)
| Key | Label | DPR | Shadow Map | MSAA | SSR | Lens Quality | Grass Density | Fog Far |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `low` | `LOW` | 1.00 | 1024 | 0 | off | 1 | 0.55 | 580m |
| `med` | `MED` | **1.00** | 1536 | 2 | off | 1 | 0.80 | 680m |
| `high` | `ULTRA` | 1.50 | 2048 | 4 | on | 2 | 1.00 | 920m |
| `xultra` | `XULTRA` | 1.75 | 4096 | 4 | on | 3 | 1.00 | 980m |

> `med` 的 DPR 由 1.15 调整为 **1.00**（2026-12-09）：帧时间随像素数平方增长，"均衡"预设渲染高于 1.0 没有道理。同场 A/B 实测（3 trial 中位数）**126.6 → 159.7 fps（+26 %）**，帧时间 8.81 → 6.85 ms。

## 5. Pace Notes & Spatial WebAudio Contract (`src/hud_audio.js`)
- Speed-adaptive lookahead: `lookMax = clamp(speedMs * leadSec + 32, 74, 245)`.
- Immediate silence on stop: when speed `< 4.5 m/s` or paused, call `speechSynthesis.cancel()` and hide pace banner.
- Cockpit view engages cabin low-pass filter; tunnel interiors engage procedural impulse-response (IR) reverb and attenuate exterior rain.
- **Written pace note (路书) localization**: the on-screen signpost (main call, modifier, distance unit, next-corner card) always uses the language selected in the settings UI (`zh` / `en` / `ja`). Track events carry *semantic* keys (`callKey`, `modKey`) and the text is derived at render time, so switching the language must never rescan the track or change which event is announced. The **spoken** co-driver line stays unified English (EN-US).
- While the car is in reverse gear the pace banner is hidden and the co-driver voice is cancelled (pace notes describe the road ahead, which is behind the car while backing up).
- `window.__G` is gated behind `?debug=1 || window.__HPT_DEBUG || navigator.webdriver` so normal players have a clean global scope while Playwright/QA retains full observability.

## 6. Online Wire Format (`src/sim_state.js`)

`PV.SimState` is the **single authoritative codec** for every byte that crosses the network. No other module may invent its own packing. The layout is append-only; reordering fields breaks wire compatibility.

| Offset | Size | Content |
| :--- | :---: | :--- |
| 0 | 1 B | protocol version (currently `1`) |
| 1 | 1 B | flags: bit0 = handbrake, bit1 = boost |
| 2..3 | 2 B | reserved (padding — the header MUST stay 8-byte aligned) |
| 4..7 | 4 B | reserved (future tick counter) |
| 8..19 | 12 B | driver input: steer, throttle, brake (3 × f32 LE) |
| 20..103 | 84 B | car state: 21 × f32 LE |

- Total packet length is **exactly 104 bytes** and is asserted by QA Gate 8.
- Car-state field order (append only): `s, lat, speed, vLong, vLat, headingErr, latVel, yawRate, slipAngle, driftAngle, steerInput, bodyRoll, bodyPitch, yaw, pitch, bank, boost, driftScore, posX, posY, posZ`.
- The 8-byte header is **deliberate**: a `Float32Array` view onto an `ArrayBuffer` requires a byte offset that is a multiple of 4. Do not shrink it back to 6.
- `Math.random()` is forbidden inside any code path that can influence the car state. Today it appears only in audio synthesis and particle systems (`fx_rain.js`), never in `rallycar.js`, `track_ground.js` or `gameplay_mobile.js`.

## 7. Fixed-Timestep & Render Interpolation Contract

- The simulation advances in **fixed 1/60 s ticks** (`FIXED_DT`), never with the raw frame delta. Two peers must integrate the same physics with the same dt or their cars diverge.
- The main loop accumulates real frame time and runs up to `MAX_SIM_STEPS = 5` fixed ticks per frame. If the device cannot keep up, the **backlog is dropped** (`simAccumulator = 0`) rather than spiralling — the game slows down instead of freezing.
- `RallyCar.updateVisualPose(alpha)` interpolates the render pose between the previous and the current simulation state. `alpha = simAccumulator / FIXED_DT`.
- The **camera is a visual system**: it updates at the display refresh rate inside `renderFrame(frameDt)` and tracks the *interpolated* pose (`car.visPos` / `car.visModelMat`), never the raw simulation pose. Using the raw pose would leave the car up to one tick ahead of the chase camera.
- The floating-origin recentering callback MUST move the simulation pose **and** the interpolation endpoints together (`RallyCar.shiftOriginPose`). Otherwise the interpolator lerps across the origin jump and streaks the car.
- Track generation must stay pure: `track.reset(seed)` sets `_deterministicSeed = true`, and `_rand()` then draws exclusively from the seeded `mulberry32` stream. The online session always drives `reset(serverSeed)` so every peer builds an identical circuit.
- QA Gate 7 asserts that the same seed plus the same fixed-tick sequence yields a byte-identical car-state hash, and that different seeds do not.

## 8. Reverse Gear Contract (`src/rallycar.js`)

- The gearbox has exactly two states: `D` (drive) and `R` (reverse). `RallyCar.shiftGear()` toggles between them and is **refused while the car is still rolling** (`|vLong| > 2.2 m/s` → `{ ok: false, reason: 'tooFast' }`); a shift engages from a standstill only.
- In `R` the accelerator pushes the car **backwards** along the stage; every braking / engine-braking / rolling-drag term opposes the *actual* motion, so the same equations also describe the car rolling backwards down a hill. Reverse speed is capped at `6.5 m/s` (≈ 23 km/h) and the car may not reverse past `s = 4 m` (the start line).
- The lateral / yaw system keeps the classic bicycle model's sign convention and stays stable at negative longitudinal speed: while reversing the tires roll **backwards**, so the steering term of the front slip angle is negated (`αF = atan2(vLatF, |v|) − δ`) and the Coriolis term uses the signed longitudinal velocity (`vLong · ψ̇`). This reproduces the real reversing behaviour (**wheels left → the nose swings right**); mirroring the steer input *and* mirroring the result back would cancel the steering response and leave reverse steering behaving exactly like drive steering. A light ESP-style assist additionally pulls the lateral velocity back to zero.
- The gear is part of the UI contract: `PV.getDrivetrainTelemetry()` reports `gearLabel = 'R'` and `gear = -1` in reverse, the HUD badge shows `D` / `R`, and the chase camera flips to a rear-facing reverse camera (the rig sits ahead of the car and looks back).
- The reverse gear must never change the deterministic wire format: the gear is **not** part of the 104-byte `PV.SimState` packet, so a peer that never shifts still produces a byte-identical state hash (QA Gate 7).

## 9. Runtime Graphics Override Contract (`src/frame_post.js`)

- `PV.QUALITY_PRESETS` is an **immutable** table. `FramePostRenderer.setQuality()` stores a **clone** of the selected preset in `this.quality`; every runtime override is applied to that clone, so an override can never mutate the global preset table (or leak into the next preset).
- `FramePostRenderer.setCustomOption(key, val)` is the single entry point for runtime graphics overrides and supports exactly these keys:

| Key | Range | Effect |
| :--- | :--- | :--- |
| `dpr` | 0.60 – 2.00 | Render scale; `this.width` / `this.height` = CSS size × scale. Rebuilds the main FBOs. |
| `shadowSize` | 512 – 4096 | Shadow map texture size (separate FBO, rebuilt on change). |
| `msaa` | 0 – 4 | Multisample count of the main HDR pass; `0` disables it. Rebuilds the main FBOs. |
| `grassDensity` | 0 – 1 | Multiplier on the instanced grass / flora draw counts in `src/blades_flowers.js` (`0` = hidden). |
| `lensQuality` | 0 – 3 | Camera-lens optics level (0 = off). |
| `kuwahara` | bool | Painterly Kuwahara filter. |
| `ssr` | bool | Wet-puddle screen-space reflection. |
| `bloom` | bool | HDR bloom chain. |
| `composite` | bool | **Debug only** — bypasses the uber-composite to isolate the post-chain cost. Implemented as a **separate, lazily compiled shader variant** (`compositeBypassProg`, `#define COMPOSITE_BYPASS`), so the normal render path pays **zero** cost for this debug switch and the boot time is unaffected. |

- `null` clears an override and falls back to the preset value. `getEffectiveGraphics()` reports the **effective** values (never the raw preset), and `window.__G.setCustomGraphics(key, val)` is the probe used by `qa/bench_fps.py`.
- **A manual render scale survives a quality-preset switch** (2026-12-09). `setQuality()` no longer clears `dprOverride`; switching presets must never silently cost the player frames. Re-applying the **same** preset (`setQuality()` with the current key) is the explicit "re-apply this preset" gesture and restores that preset's own render scale. `setCustomOption('dpr', null)` clears the override and re-enables "follow preset". `getEffectiveGraphics().dprFollowPreset` reports which of the two states is active.
- The frame rate is dominated by **fill rate**: the measured frame time scales with the pixel count, so `dpr` is the only override with a first-order effect. Shadow precision, bloom, lens optics, SSR, Kuwahara and grass density are all second-order (< 10 %).
