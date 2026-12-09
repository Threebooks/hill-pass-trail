#!/usr/bin/env python3
"""Feature probe for the pace-note localization and the reverse gear.

Verifies two player-facing features that the static gates cannot cover:

  1. The written pace note (路书) follows the settings UI language: the very
     same track event must be announced with the Chinese / English / Japanese
     call text, the modifier, the distance unit and the "next corner" card.
  2. The car has a real reverse gear: the D/R selector is refused while the car
     is still rolling, works from a standstill, drives the car backwards along
     the stage, shows the R badge and never produces a NaN.

Usage:
    python qa/probe_features.py [--html index.html] [--shots qa_out]
"""
import argparse
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# Roll the deterministic car forward until a pace-note event is on screen and
# report both the engine state and the DOM text the player actually reads.
CAPTURE_PACE_JS = """
() => {
  const G = window.__G;
  G.setPaused(true);
  G.setSeed(4242);
  for (let i = 0; i < 900; i++) {
    // step() advances the fixed ticks AND refreshes the HUD (the banner is only
    // re-rendered from the render loop, so a bare stepOnce() would keep a stale note)
    G.step(0.05, 1 / 60);
    const p = G.getPaceNote();
    if (p.bannerVisible && p.key !== 'flat_out' && p.key !== 'stopped') {
      const txt = (id) => { const e = document.getElementById(id); return e ? e.textContent : null; };
      return {
        lang: G.getLanguage(),
        key: p.key,
        call: p.call,
        mod: p.mod,
        dist: p.dist,
        nextCall: p.nextCall,
        domCall: txt('paceCall'),
        domMod: txt('paceMod'),
        domDist: txt('paceDist'),
        domNextTag: txt('paceNextTag'),
        domNextCall: txt('paceNextCall'),
        gearBadge: txt('gearBadge'),
      };
    }
  }
  return null;
}
"""

# Read the CURRENT on-screen pace note without touching the simulation, so the
# very same track event can be compared across languages.
READ_PACE_JS = """
() => {
  const G = window.__G;
  const txt = (id) => { const e = document.getElementById(id); return e ? e.textContent : null; };
  const p = G.getPaceNote();
  return {
    lang: G.getLanguage(),
    key: p.key,
    call: p.call,
    mod: p.mod,
    dist: p.dist,
    nextCall: p.nextCall,
    domCall: txt('paceCall'),
    domMod: txt('paceMod'),
    domDist: txt('paceDist'),
    domNextTag: txt('paceNextTag'),
    domNextCall: txt('paceNextCall'),
    gearBadge: txt('gearBadge'),
  };
}
"""

STATE_JS = """
() => {
  const G = window.__G;
  const s = G.stats();
  const g = G.getGear();
  return { s: s.s, kmh: s.kmh, gear: g.gear, reversing: g.reversing, lat: g.lat,
           speed: g.speed, badge: (document.getElementById('gearBadge')||{}).textContent };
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


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--html', default=os.path.join(ROOT, 'index.html'))
    ap.add_argument('--shots', default='', help='Directory for verification screenshots.')
    ap.add_argument('--timeout', type=int, default=300, help='Boot timeout in seconds.')
    args = ap.parse_args()

    html = os.path.abspath(args.html)
    if not os.path.isfile(html):
        print(f'HTML bundle not found: {html}')
        sys.exit(1)

    shots = os.path.abspath(args.shots) if args.shots else ''
    if shots:
        os.makedirs(shots, exist_ok=True)

    errors = []
    failures = []
    report = {}

    with sync_playwright() as p:
        browser, channel = launch(p)
        page = browser.new_page(viewport={'width': 1280, 'height': 720})
        page.set_default_timeout(args.timeout * 1000)
        page.on('pageerror', lambda e: errors.append(f'PAGEERROR: {e}'))
        page.on('console', lambda m: errors.append(f'CONSOLE_{m.type}: {m.text}') if m.type == 'error' else None)

        url = 'file:///' + html.replace('\\', '/') + '?debug=1'
        page.goto(url, wait_until='domcontentloaded', timeout=args.timeout * 1000)
        page.wait_for_function(
            '() => window.__G && window.__G.stats && window.__G.stats().frames > 1',
            timeout=args.timeout * 1000,
        )
        report['browserChannel'] = channel
        page.evaluate('() => { if (window.__G.isSettingsOpen()) window.__G.closeSettings(); }')

        # ------------------------------------------------------------------
        # 1. Pace note localization: the SAME event must be announced in three
        #    languages. The simulation is NOT re-run between the languages, so
        #    the comparison proves the banner itself is localized.
        # ------------------------------------------------------------------
        page.evaluate('(l) => window.__G.setLanguage(l)', 'en')
        first = page.evaluate(CAPTURE_PACE_JS)
        if not first:
            failures.append('no pace note was captured while driving forward')
        pace = {}
        for lang in ('en', 'zh', 'ja'):
            page.evaluate('(l) => window.__G.setLanguage(l)', lang)
            pace[lang] = page.evaluate(READ_PACE_JS)
            if shots:
                page.evaluate('() => window.__G.renderOnce()')
                page.screenshot(path=os.path.join(shots, f'pace_{lang}.png'), type='png')
        report['paceNote'] = pace

        if first:
            keys = {k: pace[k]['key'] for k in pace}
            if len(set(keys.values())) != 1:
                failures.append(f'languages reported different track events: {keys}')
            texts = {k: pace[k]['domCall'] for k in pace}
            if len(set(texts.values())) != 3:
                failures.append(f'pace call text did not change with the language: {texts}')
            if not any('一' <= ch <= '鿿' for ch in (pace['zh']['domCall'] or '')):
                failures.append(f"Chinese pace call is not localized: {pace['zh']['domCall']!r}")
            if not any('一' <= ch <= '鿿' for ch in (pace['ja']['domCall'] or '')):
                failures.append(f"Japanese pace call is not localized: {pace['ja']['domCall']!r}")
            if not (pace['en']['domCall'] or '').isascii():
                failures.append(f"English pace call is not ASCII: {pace['en']['domCall']!r}")
            for lang in ('en', 'zh', 'ja'):
                dom_call = pace[lang]['domCall']
                if dom_call != pace[lang]['call']:
                    failures.append(f'{lang}: DOM call {dom_call!r} != engine call {pace[lang]["call"]!r}')
            if pace['zh']['domDist'] == pace['en']['domDist']:
                failures.append(f"distance unit did not follow the language: {pace['zh']['domDist']!r}")

        # ------------------------------------------------------------------
        # 2. Reverse gear.
        # ------------------------------------------------------------------
        page.evaluate('() => { window.__G.setLanguage("zh"); window.__G.setPaused(true); window.__G.setSeed(4242); }')

        # 2a. A shift while the car is still rolling must be refused.
        page.keyboard.down('KeyW')
        for _ in range(150):
            page.evaluate('() => { window.__G.stepOnce(1 / 60); }')
        page.keyboard.up('KeyW')
        fast = page.evaluate(STATE_JS)
        shift_fast = page.evaluate('() => window.__G.toggleGear()')
        report['shiftWhileRolling'] = {'state': fast, 'result': shift_fast}
        if shift_fast.get('ok'):
            failures.append('reverse engaged while the car was still rolling')
        if fast.get('gear') != 'D':
            failures.append(f"gear changed unexpectedly while rolling: {fast}")

        # 2b. Brake to a standstill, then shift into R.
        page.keyboard.down('KeyS')
        for _ in range(400):
            page.evaluate('() => { window.__G.stepOnce(1 / 60); }')
            st = page.evaluate(STATE_JS)
            if st['speed'] < 1.0:
                break
        page.keyboard.up('KeyS')
        stopped = page.evaluate(STATE_JS)
        shift_r = page.evaluate('() => window.__G.toggleGear()')
        after_r = page.evaluate(STATE_JS)
        report['shiftToReverse'] = {'stopped': stopped, 'result': shift_r, 'state': after_r}
        if not shift_r.get('ok') or after_r.get('gear') != 'R':
            failures.append(f"could not engage reverse from a standstill: {shift_r} / {after_r}")
        if after_r.get('badge') != 'R':
            failures.append(f"gear badge did not switch to R: {after_r.get('badge')!r}")

        # 2c. The accelerator now drives the car BACKWARDS along the stage.
        #     The car is placed cleanly on the centre line first, so the measurement
        #     reflects the reverse drivetrain and not the state of a wall scrape.
        page.evaluate('() => window.__G.placeCar(140, 0, 0)')
        s_before = page.evaluate('() => window.__G.stats().s')
        page.keyboard.down('KeyW')
        for _ in range(180):
            page.evaluate('() => { window.__G.stepOnce(1 / 60); }')
        page.keyboard.up('KeyW')
        reversed_state = page.evaluate(STATE_JS)
        report['reversing'] = {'sBefore': s_before, 'state': reversed_state}
        if shots:
            page.evaluate('() => window.__G.renderOnce()')
            page.screenshot(path=os.path.join(shots, 'reverse_chase.png'), type='png')

        if reversed_state.get('s') is None or s_before is None:
            failures.append('missing stage distance during the reverse test')
        elif s_before - reversed_state['s'] < 8.0:
            failures.append(f"car did not reverse (s {s_before} -> {reversed_state['s']})")
        if reversed_state.get('kmh', 0) > 40:
            failures.append(f"reverse speed is unrealistically high: {reversed_state['kmh']} km/h")
        for key in ('s', 'kmh', 'lat', 'speed'):
            val = reversed_state.get(key)
            if isinstance(val, float) and (val != val or val in (float('inf'), float('-inf'))):
                failures.append(f"non-finite car state during reverse: {key}={val}")

        # 2d. Shift back to drive (the car has to come to a stop first).
        page.keyboard.down('KeyS')
        for _ in range(400):
            page.evaluate('() => { window.__G.stepOnce(1 / 60); }')
            if page.evaluate('() => window.__G.getCarState().speed') < 1.0:
                break
        page.keyboard.up('KeyS')
        shift_d = page.evaluate('() => window.__G.toggleGear()')
        back = page.evaluate(STATE_JS)
        report['shiftBackToDrive'] = {'result': shift_d, 'state': back}
        if not shift_d.get('ok') or back.get('gear') != 'D':
            failures.append(f"could not shift back to D: {shift_d} / {back}")

        # 2e. Forward driving must still work after all of that.
        s_fwd0 = page.evaluate('() => window.__G.stats().s')
        page.keyboard.down('KeyW')
        for _ in range(150):
            page.evaluate('() => { window.__G.stepOnce(1 / 60); }')
        page.keyboard.up('KeyW')
        s_fwd1 = page.evaluate('() => window.__G.stats().s')
        report['forwardAfterReverse'] = {'from': s_fwd0, 'to': s_fwd1}
        if s_fwd1 <= s_fwd0:
            failures.append(f"car no longer drives forward after reversing: {s_fwd0} -> {s_fwd1}")

        browser.close()

    report['errorCount'] = len(errors)
    report['errors'] = errors[:5]
    report['failures'] = failures
    if errors:
        failures.append(f'{len(errors)} runtime error(s): {errors[:3]}')
    report['ok'] = not failures

    print(json.dumps(report, indent=2, ensure_ascii=False))
    if failures:
        print('FEATURE PROBE FAIL')
        sys.exit(1)
    print('FEATURE PROBE PASS')


if __name__ == '__main__':
    main()
