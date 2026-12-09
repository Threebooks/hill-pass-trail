#!/usr/bin/env python3
"""Graphics-override probe for Hill Pass Trail.

Verifies the runtime graphics override contract (`SPEC_LOCK.md` §9) and pins down
the behaviour that silently cost the player frames: **a manually tuned render
scale must survive a quality-preset switch**.

Checks:
  1. `setCustomGraphics('dpr', ...)` takes effect and is reported by
     `getEffectiveGraphics()`.
  2. Every override key is accepted and the effective value is reported back.
  3. `PV.QUALITY_PRESETS` is NOT mutated by a runtime override — the preset
     table must stay immutable.
  4. Switching to a **different** quality preset keeps the manual render scale
     (the fix) while the preset's own overrides (msaa / grass / shadow) reset.
  5. Re-applying the **same** preset restores that preset's own render scale.
  6. Clearing the override (`setCustomGraphics('dpr', null)`) falls back to the
     preset value and re-enables "follow preset".

Usage:
    python qa/probe_graphics.py [--html index.html] [--out qa_out]
"""
import argparse
import json
import os
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# Preset values the probe asserts against (src/glsl_common.js → QUALITY_PRESETS).
MED_DPR, HIGH_DPR = 1.00, 1.50
MED_MSAA, HIGH_MSAA = 2, 4
MED_GRASS, HIGH_GRASS = 0.80, 1.00
MED_SHADOW, HIGH_SHADOW = 1536, 2048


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


PROBE = """
(cfg) => {
  const G = window.__G;
  const out = { steps: [], failures: [] };
  const read = () => G.stats().graphics || {};
  const fail = (msg) => out.failures.push(msg);
  const near = (a, b) => Math.abs((a === undefined || a === null ? NaN : a) - b) < 1e-6;

  // 1. preset baseline
  G.setQuality('med');
  const base = read();
  out.steps.push({ step: 'preset med', dpr: base.dpr, shadowSize: base.shadowSize,
                   msaa: base.msaa, grassDensity: base.grassDensity });
  if (!near(base.dpr, cfg.medDpr)) fail('MED preset dpr is ' + base.dpr + ', expected ' + cfg.medDpr);
  if (!near(base.msaa, cfg.medMsaa)) fail('MED preset msaa is ' + base.msaa + ', expected ' + cfg.medMsaa);

  // 2. manual render scale
  G.setCustomGraphics('dpr', 0.75);
  const scaled = read();
  out.steps.push({ step: 'manual dpr 0.75', dpr: scaled.dpr, dprFollowPreset: scaled.dprFollowPreset });
  if (!near(scaled.dpr, 0.75)) fail('dpr override did not apply: ' + scaled.dpr);
  if (scaled.dprFollowPreset !== false) fail('a manual render scale must clear the "follow preset" flag');

  // 3. every override key is accepted
  const keys = [
    ['shadowSize', 1024], ['msaa', 0], ['grassDensity', 0.4],
    ['lensQuality', 2], ['kuwahara', true], ['ssr', true], ['bloom', false],
  ];
  const applied = {};
  for (const [k, v] of keys) {
    G.setCustomGraphics(k, v);
    applied[k] = read()[k];
  }
  out.steps.push({ step: 'override keys', applied });
  if (applied.shadowSize !== 1024) fail('shadowSize override failed: ' + applied.shadowSize);
  if (applied.msaa !== 0) fail('msaa override failed: ' + applied.msaa);
  if (!near(applied.grassDensity, 0.4)) fail('grassDensity override failed: ' + applied.grassDensity);
  if (applied.lensQuality !== 2) fail('lensQuality override failed: ' + applied.lensQuality);
  if (applied.kuwahara !== true) fail('kuwahara override failed: ' + applied.kuwahara);
  if (applied.ssr !== true) fail('ssr override failed: ' + applied.ssr);
  if (applied.bloom !== false) fail('bloom override failed: ' + applied.bloom);

  // 4. the preset table must stay immutable
  const presetBefore = JSON.stringify(window.PV.QUALITY_PRESETS);
  G.setCustomGraphics('grassDensity', 0.05);
  G.setCustomGraphics('dpr', 0.6);
  const presetAfter = JSON.stringify(window.PV.QUALITY_PRESETS);
  out.presetUnchanged = (presetBefore === presetAfter);
  if (!out.presetUnchanged) fail('PV.QUALITY_PRESETS was mutated by a runtime override');

  // 5. switching to a DIFFERENT preset keeps the manual render scale
  G.setCustomGraphics('dpr', 0.75);
  G.setQuality('high');
  const afterSwitch = read();
  out.steps.push({ step: 'after setQuality(high)', dpr: afterSwitch.dpr, msaa: afterSwitch.msaa,
                   grassDensity: afterSwitch.grassDensity, shadowSize: afterSwitch.shadowSize });
  out.presetKeepsRenderScale = near(afterSwitch.dpr, 0.75);
  out.presetResetsMsaa = near(afterSwitch.msaa, cfg.highMsaa);
  out.presetResetsGrass = near(afterSwitch.grassDensity, cfg.highGrass);
  out.presetResetsShadow = near(afterSwitch.shadowSize, cfg.highShadow);
  if (!out.presetKeepsRenderScale) fail('switching the quality preset wiped the manual render scale: ' + afterSwitch.dpr);
  if (!out.presetResetsMsaa) fail('switching preset did not reset msaa: ' + afterSwitch.msaa);
  if (!out.presetResetsGrass) fail('switching preset did not reset grass density: ' + afterSwitch.grassDensity);
  if (!out.presetResetsShadow) fail('switching preset did not reset the shadow map: ' + afterSwitch.shadowSize);

  // 6. re-applying the SAME preset restores that preset's own render scale
  G.setQuality('high');
  const samePreset = read();
  out.steps.push({ step: 'after setQuality(high) again', dpr: samePreset.dpr });
  out.samePresetResetsRenderScale = near(samePreset.dpr, cfg.highDpr);
  if (!out.samePresetResetsRenderScale) fail('re-applying the same preset did not restore the preset render scale: ' + samePreset.dpr);

  // 7. clearing the override falls back to the preset value
  G.setCustomGraphics('dpr', 0.8);
  G.setCustomGraphics('dpr', null);
  const cleared = read();
  out.steps.push({ step: 'clear dpr override', dpr: cleared.dpr, dprFollowPreset: cleared.dprFollowPreset });
  out.clearOverrideFallsBack = near(cleared.dpr, cfg.highDpr);
  out.clearOverrideFollowsPreset = cleared.dprFollowPreset === true;
  if (!out.clearOverrideFallsBack) fail('clearing the dpr override did not fall back: ' + cleared.dpr);
  if (!out.clearOverrideFollowsPreset) fail('clearing the dpr override did not re-enable "follow preset"');

  // 8. the car's meshes and shader programs are SHARED by every car instance
  const gl = document.querySelector('canvas').getContext('webgl2');
  const assets1 = PV.getCarVisualAssets(gl);
  const assets2 = PV.getCarVisualAssets(gl);
  const vis1 = new PV.CarVisual(gl, assets1);
  const vis2 = new PV.CarVisual(gl, assets2);
  out.sharedAssets = {
    sameRegistryEntry: assets1 === assets2,
    sameBodyMesh: vis1.assets.bodyMesh === vis2.assets.bodyMesh,
    sameBodyVao: vis1.assets.bodyMesh.vao === vis2.assets.bodyMesh.vao,
    sameWheelMesh: vis1.assets.wheelMesh === vis2.assets.wheelMesh,
    sameCarProgram: vis1.assets.carProg === vis2.assets.carProg,
    perCarMatricesDiffer: vis1.wheelMat !== vis2.wheelMat,
  };
  for (const [k, v] of Object.entries(out.sharedAssets)) {
    if (!v) fail('shared car asset check failed: ' + k + ' = ' + v);
  }

  out.ok = out.failures.length === 0;
  return out;
}
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--html', default=os.path.join(ROOT, 'index.html'))
    ap.add_argument('--out', default=os.path.join(ROOT, 'qa_out'))
    args = ap.parse_args()

    html = os.path.abspath(args.html)
    url = 'file:///' + html.replace('\\', '/') + '?debug=1'
    cfg = {
        'medDpr': MED_DPR, 'highDpr': HIGH_DPR,
        'medMsaa': MED_MSAA, 'highMsaa': HIGH_MSAA,
        'medGrass': MED_GRASS, 'highGrass': HIGH_GRASS,
        'medShadow': MED_SHADOW, 'highShadow': HIGH_SHADOW,
    }

    with sync_playwright() as p:
        browser, channel = launch(p)
        page = browser.new_page(viewport={'width': 1280, 'height': 720})
        page.set_default_timeout(300000)
        errors = []
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.goto(url, wait_until='domcontentloaded')
        page.wait_for_function('() => window.__G && window.__G.stats().frames > 1')
        report = page.evaluate(PROBE, cfg)
        browser.close()

    report['browserChannel'] = channel
    report['errorCount'] = len(errors)
    report['errors'] = errors
    if errors:
        report['ok'] = False
        report['failures'].append(f'{len(errors)} console error(s)')

    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, 'probe_graphics_report.json')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(report, indent=2, ensure_ascii=False) + '\n')

    print(json.dumps(report, indent=2, ensure_ascii=False))
    print('GRAPHICS PROBE ' + ('PASS' if report['ok'] else 'FAIL'))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
