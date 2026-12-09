# TESTING_HOOKS — `window.__G` Automated Probe Reference

To keep the production global scope clean, `window.__G` is exposed only when `?debug=1` is present in the URL, `window.__HPT_DEBUG` is truthy, or `navigator.webdriver` is true (Playwright / Puppeteer / Selenium).

## 51 Available Probe Methods (`src/hud_audio.js`)

| Category | Methods |
| :--- | :--- |
| **Telemetry & State** | `stats()`, `getGameplayState()`, `getAudioState()`, `getPaceNote()`, `getRadioState()`, `getMobileState()`, `getLanguage()`, `getThemes()`, `getSegments()`, `isSettingsOpen()` |
| **Scene & Camera Control** | `setSeed(seed)`, `resetRandom()`, `setTheme(id, sOffset)`, `setSegment(templateName)`, `setPair(segA, segB, sOffset)`, `setCamMode('chase' \| 'cockpit')`, `setCamOrbit(yaw, dist, height)` |
| **Atmosphere & Graphics** | `setQuality('low' \| 'med' \| 'high' \| 'xultra')`, `setCustomGraphics(key, val)`, `setWeather(key)`, `setTime(key)`, `setFilter(key)`, `setKuwahara(bool)`, `setRain(val)`, `setEyeAdapt(val)`, `setShowFps(bool)` |
| **UI, Gameplay & Audio** | `openSettings()`, `closeSettings()`, `setLanguage('en' \| 'zh' \| 'ja')`, `setGameMode('stage' \| 'cruise')`, `setMobileMode(bool)`, `setMobileAutoGas(bool)`, `setAudioMuted(bool)`, `setRadioEnabled(bool)`, `tuneRadio(delta)`, `triggerDrift()`, `triggerPuddle()` |
| **Deterministic Stepping** | `pause()`, `setPaused(bool)`, `step(dt)`, `stepOnce(dt)`, `stepFixed(n)`, `renderOnce()`, `benchPerf(frames)` |
| **Fixed-Timestep & Wire State** | `getFixedStep()`, `getSimState()`, `getSimHash()`, `applySimState(base64)` |
| **Mathematical Invariant Gates** | `auditTopology(segCount)`, `runInvariants()`, `testOriginShift()` |

> **Note**: Active camera mode (`'chase'` vs `'cockpit'`) is reported under `window.__G.getAudioState().camMode`.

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
