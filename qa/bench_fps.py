#!/usr/bin/env python3
"""Frame-time benchmark for Hill Pass Trail.

Measures the pure render frame time (the ANGLE/D3D11 backend does not block on
`gl.finish()`, so a 1x1 `readPixels` forces a real GPU sync), plus the fixed-step
simulation cost, for a fixed deterministic scene.

Every configuration is measured on a fresh page so that no shader recompile or
buffer reallocation leaks into the next sample. With `--trials N` the config
list is rotated between trials and the median is reported, which keeps slow
GPU/thermal drift from being read as a per-config difference.

Usage:
    python qa/bench_fps.py --html index.html [--tag current] [--out report.json]
                           [--trials 3] [--only med,low]
"""
import argparse
import json
import os
import statistics
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

BOOT = """
(place) => {
  const G = window.__G;
  const call = (name, ...a) => { try { if (typeof G[name] === 'function') G[name](...a); } catch (e) {} };
  call('isSettingsOpen') && call('closeSettings');
  call('setPaused', true);
  call('setSeed', 4242);
  call('setTheme', 0, 72);
  call('setWeather', 'drizzle');
  call('setTime', 'morning');
  call('setCamMode', 'chase');
  if (place) call('placeCar', 120, 0, 24);
}
"""

# Pure render frame time.
RENDER_MS = """
() => {
  const G = window.__G;
  const gl = document.querySelector('canvas').getContext('webgl2');
  const px = new Uint8Array(4);
  const sync = () => { gl.bindFramebuffer(gl.READ_FRAMEBUFFER, null); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); };
  for (let i = 0; i < 3; i++) G.renderOnce();
  sync();
  const t0 = performance.now();
  for (let i = 0; i < 10; i++) { G.renderOnce(); }
  sync();
  return (performance.now() - t0) / 10;
}
"""

# Real-time frame rate over a wall-clock window (what the player actually sees).
FPS_JS = """
(sec) => new Promise((resolve) => {
  const G = window.__G;
  const f0 = G.stats().frames, t0 = performance.now();
  const tick = () => {
    const dt = performance.now() - t0;
    if (dt >= sec * 1000) {
      resolve({ fps: (G.stats().frames - f0) / (dt / 1000), ms: dt / Math.max(1, G.stats().frames - f0) });
    } else { requestAnimationFrame(tick); }
  };
  requestAnimationFrame(tick);
})
"""

# Fixed-step simulation cost only (no rendering).
SIM_MS = """
() => {
  const G = window.__G;
  const t0 = performance.now();
  for (let i = 0; i < 60; i++) G.stepOnce(1 / 60);
  return (performance.now() - t0) / 60;
}
"""

CONFIGS = [
    ('low',                 [('setQuality', 'low')]),
    ('med',                 [('setQuality', 'med')]),
    ('high',                [('setQuality', 'high')]),
    ('xultra',              [('setQuality', 'xultra')]),
    ('med dpr1.0',          [('setQuality', 'med'), ('setCustomGraphics', 'dpr', 1.0)]),
    ('med dpr1.15',         [('setQuality', 'med'), ('setCustomGraphics', 'dpr', 1.15)]),
    ('med dpr0.85',         [('setQuality', 'med'), ('setCustomGraphics', 'dpr', 0.85)]),
    ('med dpr0.75',         [('setQuality', 'med'), ('setCustomGraphics', 'dpr', 0.75)]),
    ('med dpr0.60',         [('setQuality', 'med'), ('setCustomGraphics', 'dpr', 0.60)]),
    ('med grass0',          [('setQuality', 'med'), ('setCustomGraphics', 'grassDensity', 0)]),
    ('med grass0.4',        [('setQuality', 'med'), ('setCustomGraphics', 'grassDensity', 0.4)]),
    ('med shadow512',       [('setQuality', 'med'), ('setCustomGraphics', 'shadowSize', 512)]),
    ('med lens0',           [('setQuality', 'med'), ('setCustomGraphics', 'lensQuality', 0)]),
    ('med noBloom',         [('setQuality', 'med'), ('setCustomGraphics', 'bloom', False)]),
    ('med msaa0',           [('setQuality', 'med'), ('setCustomGraphics', 'msaa', 0)]),
    ('med msaa4',           [('setQuality', 'med'), ('setCustomGraphics', 'msaa', 4)]),
    ('med noTyndall',       [('setQuality', 'med'), ('__raw__', 'PV.LIGHT.tyndallStrength = 0;')]),
    ('med noComposite',     [('setQuality', 'med'), ('setCustomGraphics', 'composite', False)]),
    ('med dpr1.0 msaa0',    [('setQuality', 'med'), ('setCustomGraphics', 'dpr', 1.0),
                             ('setCustomGraphics', 'msaa', 0)]),
]

APPLY = """
(calls) => {
  const G = window.__G;
  for (const [name, ...args] of calls) {
    try {
      if (name === '__raw__') { (0, eval)(args[0]); continue; }
      if (typeof G[name] === 'function') G[name](...args);
    } catch (e) {}
  }
}
"""

EFFECTIVE = """
() => {
  const G = window.__G;
  try {
    const g = G.getEffectiveGraphics ? G.getEffectiveGraphics() : null;
    if (g) return g;
  } catch (e) {}
  return G.stats().graphics || {};
}
"""


def launch(p):
    args = (['--use-gl=angle', '--use-angle=d3d11', '--enable-webgl',
             '--ignore-gpu-blocklist', '--disable-gpu-sandbox'] if sys.platform == 'win32'
            else ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl',
                  '--ignore-gpu-blocklist'])
    channels = ('msedge', 'chrome', None) if sys.platform == 'win32' else (None, 'chrome', 'msedge')
    for channel in channels:
        try:
            kw = {'headless': True, 'args': args}
            if channel:
                kw['channel'] = channel
            return p.chromium.launch(**kw), (channel or 'chromium')
        except Exception:
            continue
    raise RuntimeError('No Chromium/Chrome/Edge browser available for Playwright.')


def measure(browser, url, vw, vh, calls, place):
    page = browser.new_page(viewport={'width': vw, 'height': vh})
    page.set_default_timeout(300000)
    page.goto(url, wait_until='domcontentloaded')
    page.wait_for_function('() => window.__G && window.__G.stats().frames > 1')
    page.evaluate(BOOT, place)
    page.evaluate(APPLY, [list(c) for c in calls])
    page.evaluate('() => window.__G.renderOnce()')
    r_ms = float(page.evaluate(RENDER_MS))
    s_ms = float(page.evaluate(SIM_MS))
    page.evaluate('() => window.__G.setPaused(false)')
    live = page.evaluate(FPS_JS, 2.0)
    gfx = page.evaluate(EFFECTIVE)
    page.close()
    return {
        'renderMs': r_ms,
        'simMs': s_ms,
        'liveFps': float(live['fps']),
        'gfx': gfx,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--html', action='append', default=None,
                    help='build to measure; repeat for a paired A/B run')
    ap.add_argument('--tag', default='')
    ap.add_argument('--viewport', default='1600x900')
    ap.add_argument('--out', default='')
    ap.add_argument('--trials', type=int, default=1)
    ap.add_argument('--only', default='', help='comma separated config labels to keep')
    ap.add_argument('--no-place', action='store_true',
                    help='do not teleport the car (needed when comparing builds with different probes)')
    args = ap.parse_args()

    htmls = [os.path.abspath(h) for h in (args.html or [os.path.join(ROOT, 'index.html')])]
    vw, vh = (int(x) for x in args.viewport.split('x'))
    urls = ['file:///' + h.replace('\\', '/') + '?debug=1' for h in htmls]

    configs = CONFIGS
    if args.only:
        keep = {s.strip() for s in args.only.split(',') if s.strip()}
        configs = [c for c in CONFIGS if c[0] in keep]

    samples = {(label, hi): [] for label, _ in configs for hi in range(len(htmls))}

    with sync_playwright() as p:
        browser, channel = launch(p)
        for trial in range(max(1, args.trials)):
            # Rotate the order per trial so a slow drift (GPU clocks, thermals)
            # cannot be mistaken for a per-config difference.
            order = configs[trial % len(configs):] + configs[:trial % len(configs)]
            for label, calls in order:
                # Paired A/B: every build is measured for the same config inside the
                # same time window, and the build order flips every trial.
                build_order = list(range(len(htmls)))
                if trial % 2:
                    build_order.reverse()
                for hi in build_order:
                    r = measure(browser, urls[hi], vw, vh, calls, not args.no_place)
                    samples[(label, hi)].append(r)
                    print(f'[t{trial + 1}] {label:18s} [{os.path.basename(os.path.dirname(htmls[hi])) or os.path.basename(htmls[hi])[:12]}] '
                          f'render {r["renderMs"]:6.2f} ms  sim {r["simMs"]:5.3f} ms  '
                          f'live {r["liveFps"]:6.1f} fps', flush=True)
        browser.close()

    rows = []
    for label, _ in configs:
        row = {'config': label}
        base = None
        for hi in range(len(htmls)):
            runs = samples[(label, hi)]
            fps = statistics.median(x['liveFps'] for x in runs)
            rms = statistics.median(x['renderMs'] for x in runs)
            row[f'build{hi}'] = {
                'html': htmls[hi],
                'renderMs': round(rms, 2),
                'renderMsAll': [round(x['renderMs'], 2) for x in runs],
                'simMs': round(statistics.median(x['simMs'] for x in runs), 3),
                'liveFps': round(fps, 1),
                'liveFpsAll': [round(x['liveFps'], 1) for x in runs],
                'gfx': runs[-1]['gfx'],
            }
            if base is None:
                base = fps
            else:
                row.setdefault('deltaPct', {})[f'build{hi}'] = round((fps - base) / base * 100.0, 1)
        rows.append(row)

    for r in rows:
        parts = [f'{r["config"]:18s}']
        for hi in range(len(htmls)):
            b = r[f'build{hi}']
            parts.append(f'b{hi}: {b["liveFps"]:6.1f} fps / {b["renderMs"]:5.2f} ms  {b["liveFpsAll"]}')
        if 'deltaPct' in r:
            parts.append('  delta ' + ' '.join(f'b{k}={v:+.1f}%' for k, v in r['deltaPct'].items()))
        print('  '.join(parts), flush=True)

    report = {'html': htmls, 'tag': args.tag, 'channel': channel,
              'viewport': args.viewport, 'trials': args.trials, 'rows': rows}
    if args.out:
        with open(args.out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(report, indent=2, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
