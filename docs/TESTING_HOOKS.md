# TESTING_HOOKS — `window.__G` Automated Probe Reference

To keep the production global scope clean, `window.__G` is exposed only when `?debug=1` is present in the URL, `window.__HPT_DEBUG` is truthy, or `navigator.webdriver` is true (Playwright / Puppeteer / Selenium).

## 51 Available Probe Methods (`src/hud_audio.js`)

| Category | Methods |
| :--- | :--- |
| **Telemetry & State** | `stats()`, `getGameplayState()`, `getAudioState()`, `getPaceNote()`, `getRadioState()`, `getMobileState()`, `getLanguage()`, `getThemes()`, `getSegments()`, `isSettingsOpen()`, `getGear()`, `getCarState()` |
| **Scene & Camera Control** | `setSeed(seed)`, `resetRandom()`, `setTheme(id, sOffset)`, `setSegment(templateName)`, `setPair(segA, segB, sOffset)`, `setCamMode('chase' \| 'cockpit')`, `setCamOrbit(yaw, dist, height)`, `placeCar(s, lat, speedMs)` |
| **Atmosphere & Graphics** | `setQuality('low' \| 'med' \| 'high' \| 'xultra')`, `setCustomGraphics(key, val)`, `setWeather(key)`, `setTime(key)`, `setFilter(key)`, `setKuwahara(bool)`, `setRain(val)`, `setEyeAdapt(val)`, `setShowFps(bool)` |
| **UI, Gameplay & Audio** | `openSettings()`, `closeSettings()`, `setLanguage('en' \| 'zh' \| 'ja')`, `setGameMode('stage' \| 'cruise')`, `setMobileMode(bool)`, `setMobileAutoGas(bool)`, `setAudioMuted(bool)`, `setRadioEnabled(bool)`, `tuneRadio(delta)`, `toggleGear()`, `triggerDrift()`, `triggerPuddle()` |
| **Deterministic Stepping** | `pause()`, `setPaused(bool)`, `step(dt)`, `stepOnce(dt)`, `stepFixed(n)`, `renderOnce()`, `benchPerf(frames)` |
| **Fixed-Timestep & Wire State** | `getFixedStep()`, `getSimState()`, `getSimHash()`, `applySimState(base64)` |
| **Mathematical Invariant Gates** | `auditTopology(segCount)`, `runInvariants()`, `testOriginShift()` |

> **Note**: Active camera mode (`'chase'` vs `'cockpit'`) is reported under `window.__G.getAudioState().camMode`.

> **Note**: `getCarState()` exposes the raw chassis state (`vLong`, `vLat`, `yawRate`,
> `headingErr`, `gear`, `onShoulder`, `maxLatAllowed`, …) and `toggleGear()` performs a
> D/R shift — both are used by `qa/probe_features.py` to verify the reverse gear and the
> localized pace note.

## CI profile (`.github/workflows/ci.yml`)

The workflow runs three parallel tracks. The SwiftShader one cannot afford the
desktop-quality run, so it trades frames for wall-clock time without dropping any
gate:

```
python qa/verify_gates.py --html index.html --software-gl \
  --scene-quality low --preset-renders 1 --boot-timeout 240 \
  --viewport 960x540 --report qa_out/gate_report.json
```

Measured on `ubuntu-latest` (push `467a39c`, all green): the whole gate sweep takes
**29m34s**, and the time is SwiftShader shader compilation rather than pixels - one
frame per preset already costs seconds. That is why the job gets a 55-minute step
budget and a 70-minute job budget instead of a smaller viewport.

| Flag | Default | Why CI overrides it |
| :--- | :--- | :--- |
| `--scene-quality` | `high` | `low` keeps the 10-scene pixel-liveness gate (liveness thresholds are resolution-independent) while cutting the software-rasterizer cost |
| `--preset-renders` | `4` | `1` frame per preset still proves the `gl.getError() == 0` contract; the other three frames only re-measure SwiftShader shader compilation |
| `--boot-timeout` | `180` | `240` on CI; a boot failure now writes `gate_report.json` with the captured console errors and exits 1 instead of dying with a bare traceback |
| `--viewport` | `1280x720` | `960x540` on CI; the pixel-liveness thresholds are resolution-independent, so the smaller framebuffer only cuts software-rasterizer work |
| `--scenes` | all ten | unset on CI, the full sweep fits the budget. Available when a runner cannot afford ten scenes: `--scenes 01_alpine,08_cockpit,10_bridge` |

Every run also prints `[boot]`, `[gate4]` and `[gate5]` timings, so a slow runner
can be diagnosed from the log without re-running it.

### Runtime probe under software rendering

```
python qa/probe_runtime.py --html index.html --software-gl \
  --seconds 8.0 --viewport 640x360 --scene-quality low --timeout 300
```

`probe_runtime.py` asserts that the simulation holds its fixed 60 Hz clock. A
software rasterizer renders at 1–2 fps, so the accumulator always reaches
`MAX_SIM_STEPS = 5` (`src/hud_audio.js:3340`) before it can catch up. The probe samples until at least four frames actually arrived
(`--min-frames`, 90s cap) rather than trusting a fixed wall-clock window, because
a SwiftShader frame can take seconds and an 8s sample occasionally caught zero
frames and reported a dead loop. It then accepts a renderer-bound run only when the
loop *saturates* that clamp
(`stepsPerFrame >= 0.5 * maxSteps`, printed as `RENDERER-BOUND`); a loop that loses
time with clamp capacity to spare still fails. The half-clamp line, not 80%, is the
cut because a shared runner's rasteriser load swings between runs and 80% flipped
the verdict on back-to-back pushes. `--software-gl`, `--viewport` and
`--scene-quality` exist so a Windows workstation can reproduce the Linux runner
exactly instead of guessing what CI's SwiftShader will do.

Every verdict line is mirrored as a `::notice::` / `::error::` workflow command
under `GITHUB_ACTIONS`, so a red run explains itself through the annotations API
(`/check-runs/{id}/annotations`) even though job logs need an authenticated token.

`verify_gates.py --report PATH` also rewrites PATH after boot, after the quality
presets and after every scene, with `"partial": "<phase>"` while the run is still
going. A job killed by its step timeout therefore still uploads a report that says
which phase it died in, instead of an empty artifact.

## Feature Probe (`qa/probe_features.py`)

`python qa/probe_features.py --shots qa_out` verifies the two player-facing features
that the static gates cannot cover:

| Check | Expectation |
| :--- | :--- |
| Pace note language | The **same** track event is announced in `en` / `zh` / `ja`; the DOM text matches the engine text; the distance unit follows the language (`m` / `米`) |
| Shift while rolling | `toggleGear()` is refused with `reason: 'tooFast'` above ~8 km/h |
| Shift from standstill | Gear becomes `R`, the HUD badge shows `R` |
| Reverse drive | Holding the accelerator moves the car **backwards** along the stage at ≤ 23 km/h, with a finite car state |
| Shift back | Braking to a stop re-engages `D` and forward driving still works |

## Steering Direction Regression (`qa/probe_steering.py`)

`python qa/probe_steering.py --html index.html` pins down the one invariant the
static gates cannot see: **which way the car actually swings for a given key, in
every gear**. The measurement is taken on a near-straight segment from a
standstill over the first 0.7 s of the manoeuvre, and the gear is verified for
every case, so a refused shift can never be mistaken for a result.

| Case | Front wheels | Expected nose |
| :--- | :--- | :--- |
| `drive_steer_left` | left | **LEFT** |
| `drive_steer_right` | right | **RIGHT** |
| `reverse_steer_left` | left | **RIGHT** — a real car backs up with the nose swinging away from the steer |
| `reverse_steer_right` | right | **LEFT** |

The reference is the kinematic bicycle model itself (`ψ̇ = v·tan δ / L`): the
response is proportional to the **signed** longitudinal speed, so it has to flip
in reverse. The probe writes a JSON report and exits non-zero on a failure.

## Full-Flow Real-Device Probe (`qa/probe_playthrough.py`)

`python qa/probe_playthrough.py --shots qa_out` drives the game through a
keyboard playthrough (steering, handbrake, boost) and then exercises every
surface the static gates cannot cover: both camera modes, all weather / time /
quality / filter presets, the settings panel and its toggles, the three
languages, both game modes, mobile mode, audio and radio, pause / resume, a
fresh stage, the reverse gear, the forced origin shift and the frame rate. It
fails on any console error, any non-finite state, a DOM/engine text mismatch or
an unknown pace call text, and it stores its report as
`qa_out/probe_playthrough_report.json`.

## Graphics Override Probe (`qa/probe_graphics.py`)

`python qa/probe_graphics.py --html index.html --out qa_out` verifies the runtime
graphics override contract (`SPEC_LOCK.md` §9).

| Check | Expectation |
| :--- | :--- |
| Manual render scale | `setCustomGraphics('dpr', 0.75)` is applied and reported by `getEffectiveGraphics()` |
| Every override key | `shadowSize` / `msaa` / `grassDensity` / `lensQuality` / `kuwahara` / `ssr` / `bloom` all take effect and read back |
| Preset immutability | `PV.QUALITY_PRESETS` is **byte-identical** before and after a runtime override — the renderer clones the preset, it never mutates the global table |
| Preset switch keeps the scale | `setQuality('high')` **keeps** the manual `dpr = 0.75`, while `msaa` / `grassDensity` / `shadowSize` reset to that preset's values |
| Same preset re-applies fully | `setQuality('high')` twice restores `high`'s own render scale (1.50) |
| Clearing an override | `setCustomGraphics('dpr', null)` falls back to the preset value and re-enables `dprFollowPreset` |
| Shared car assets | `PV.getCarVisualAssets(gl)` returns the **same** object every call; two `PV.CarVisual` instances share the body / wheel mesh and the car program, but own separate scratch matrices |

## Frame-Time Benchmark (`qa/bench_fps.py`)

`python qa/bench_fps.py --html index.html --trials 3 --out qa_out/bench.json`
measures where a frame actually goes, instead of guessing.

| Measurement | Method |
| :--- | :--- |
| `renderMs` | 10× `renderOnce()` bracketed by a 1×1 `gl.readPixels`. The ANGLE/D3D11 backend does **not** block on `gl.finish()`, so `readPixels` is used to force a real GPU sync. |
| `simMs` | 60× `stepOnce(1/60)` — the fixed-step simulation cost alone (no rendering). |
| `liveFps` | Real frame rate over a 2 s wall-clock window through `requestAnimationFrame` — what the player sees. |

Every configuration is measured on a **fresh page**, so no shader recompile or
buffer reallocation leaks into the next sample. With `--trials N` the config
list is rotated per trial and the **median** is reported; with two `--html`
arguments the two builds are measured **back to back inside the same time
window** (the build order flips per trial), which is the only reliable way to
compare two builds on a machine whose GPU clocks drift.

| Switch (`setCustomGraphics` key) | Effect |
| :--- | :--- |
| `dpr` | Render scale 0.60–2.00 (resolution-scaling lever) |
| `shadowSize` | 512–4096 shadow map |
| `msaa` | 0–4 multisample count (0 = off, rebuilds the main FBOs) |
| `grassDensity` | 0–1 multiplier on the instanced grass / flora draw counts |
| `lensQuality`, `kuwahara`, `ssr`, `bloom` | Post-processing toggles |
| `composite` | Debug: bypass the uber-composite to isolate the post-chain cost |

## Phase 0 additions (fixed-timestep + online transport)

| Probe | Purpose |
| :--- | :--- |
| `getFixedStep()` | Returns `{fixedDt, maxSteps, accumulator, stepsLastFrame, stepsTotal, simFrames, avgStepsPerFrame}`. Used to assert the simulation really runs at 1/60 s regardless of the display refresh rate. |
| `stepFixed(n)` | Advances exactly `n` fixed 1/60 s ticks. Deterministic by construction — the basis of QA Gate 7. |
| `getSimState()` | Packs the car + input into the `PV.SimState` 104-byte wire packet and returns it as base64, together with the current track seed. |
| `getSimHash()` | FNV-1a hash over the packed car-state bytes. Identical state → identical hash on every peer. |
| `applySimState(base64)` | Restores a car state from a wire packet. Used by QA Gate 8 to prove the codec is lossless. |

> **Caveat**: `stepFixed(n)` is only deterministic while no human input is being
> applied. The QA gates therefore disable the mobile touch controller first
> (`setMobileMode(false)`) — its auto-gas would otherwise inject a non-zero
> throttle and change the trajectory.
