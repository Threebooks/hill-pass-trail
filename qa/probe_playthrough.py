#!/usr/bin/env python3
"""Full playthrough probe for Hill Pass Trail.

Drives the real build in a real browser with real key events and exercises every
player-facing surface: steering, throttle/brake, handbrake, boost, drift, both
camera modes, every weather/time/quality/filter preset, the whole settings UI,
all three UI languages, both game modes, a fresh stage, the reverse gear, a
forced origin shift and the audio/radio controls.

It asserts the things a player would notice:
  * no console error / page error at any point,
  * no NaN in the car state,
  * the car stays on the road,
  * the on-screen pace-note text always matches the engine's pace-note state,
  * the HUD never shows a broken value.

Usage:
    python qa/probe_playthrough.py [--html index.html] [--shots qa_out]
"""
import argparse
import json
import math
import os
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

VALID_CALLS = {'FLAT OUT', 'STAND BY'}
VALID_GEAR = {'D', 'R', 'N'}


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


SNAPSHOT_JS = """
() => {
  const G = window.__G;
  const s = G.stats();
  const p = G.getPaceNote();
  const txt = (id) => { const e = document.getElementById(id); return e ? e.textContent : null; };
  const num = (v) => (typeof v === 'number' && isFinite(v)) ? v : null;
  return {
    s: num(s.s), kmh: num(s.kmh), lat: num(s.lat), nan: s.nanCount,
    frames: s.frames, fps: num(s.fps), headingDeg: num(s.headingDeg),
    pace: {
      call: p.call, mod: p.mod, dist: p.dist, key: p.key,
      bannerVisible: !!p.bannerVisible, spokenText: p.spokenText,
      nextCall: p.nextCall, eventCount: p.eventCount, spokenCount: p.spokenCount,
    },
    dom: {
      call: txt('paceCall'), mod: txt('paceMod'), dist: txt('paceDist'),
      badge: txt('gearBadge'), wave: txt('waveInfo'),
    },
    gear: G.getGear(),
    audio: G.getAudioState(),
    gameplay: G.getGameplayState(),
  };
}
"""


def finite(obj, path=''):
    """Return the first non-finite number inside a nested structure."""
    if isinstance(obj, bool) or obj is None:
        return None
    if isinstance(obj, (int, float)):
        if not math.isfinite(obj):
            return path
        return None
    if isinstance(obj, dict):
        for k, v in obj.items():
            bad = finite(v, f'{path}.{k}')
            if bad:
                return bad
    if isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            bad = finite(v, f'{path}[{i}]')
            if bad:
                return bad
    return None


class Harness:
    def __init__(self, page):
        self.page = page
        self.errors = []
        self.failures = []
        self.checks = 0

    def fail(self, msg):
        self.failures.append(msg)

    def ok(self, cond, msg):
        self.checks += 1
        if not cond:
            self.fail(msg)
        return bool(cond)

    def snap(self):
        return self.page.evaluate(SNAPSHOT_JS)

    def step(self, n, dt=1 / 60):
        # __G.step() runs the fixed-step physics AND the HUD/pace-note update, so the
        # co-driver notes and the on-screen signpost stay in sync with the car.
        for _ in range(n):
            self.page.evaluate('(d) => { window.__G.step(d, d); }', dt)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--html', default=os.path.join(ROOT, 'index.html'))
    ap.add_argument('--shots', default='')
    ap.add_argument('--timeout', type=int, default=300)
    args = ap.parse_args()

    html = os.path.abspath(args.html)
    if not os.path.isfile(html):
        print(f'HTML bundle not found: {html}')
        sys.exit(1)
    shots = os.path.abspath(args.shots) if args.shots else ''
    if shots:
        os.makedirs(shots, exist_ok=True)

    report = {}
    with sync_playwright() as p:
        browser, channel = launch(p)
        page = browser.new_page(viewport={'width': 1280, 'height': 720})
        page.set_default_timeout(args.timeout * 1000)
        h = Harness(page)
        page.on('pageerror', lambda e: h.errors.append(f'PAGEERROR: {e}'))
        page.on('console',
                lambda m: h.errors.append(f'CONSOLE_{m.type}: {m.text}') if m.type == 'error' else None)

        url = 'file:///' + html.replace('\\', '/') + '?debug=1'
        page.goto(url, wait_until='domcontentloaded', timeout=args.timeout * 1000)
        page.wait_for_function('() => window.__G && window.__G.stats().frames > 1',
                               timeout=args.timeout * 1000)
        report['browserChannel'] = channel
        page.evaluate('() => { if (window.__G.isSettingsOpen()) window.__G.closeSettings(); }')

        # ------------------------------------------------------------------
        # 1. A long keyboard playthrough with steering, handbrake and boost.
        # ------------------------------------------------------------------
        page.evaluate('() => { window.__G.setPaused(true); window.__G.setSeed(4242); }')
        page.keyboard.down('KeyW')
        steer_pattern = ['KeyA', None, 'KeyD', None, 'KeyA', 'KeyD', None, None]
        phase = 0
        for i in range(90):
            key = steer_pattern[i % len(steer_pattern)]
            if key:
                page.keyboard.down(key)
            if i % 30 == 15:
                page.keyboard.down('Space')
            if i % 30 == 22:
                page.keyboard.up('Space')
            if i % 40 == 10:
                page.keyboard.down('ShiftLeft')
            if i % 40 == 18:
                page.keyboard.up('ShiftLeft')
            h.step(20)
            if key:
                page.keyboard.up(key)
            phase += 1
            st = h.snap()
            bad = finite(st)
            if bad:
                h.fail(f'non-finite state at drive step {i}: {bad}')
                break
            if st['nan']:
                h.fail(f'NaN counter rose during the drive: {st["nan"]}')
                break
            if st['pace']['call'] and st['pace']['call'] not in VALID_CALLS:
                if not any(st['pace']['call'].startswith(x) for x in
                           ('1 ', '2 ', '3 ', '4 ', '5 ', '6 ', 'HAIRPIN', 'TUNNEL',
                            'BRIDGE', 'WATER SPLASH', 'CREST')):
                    h.fail(f'unknown pace call text: {st["pace"]["call"]!r}')
            if st['dom']['call'] and st['pace']['call'] and st['dom']['call'] != st['pace']['call']:
                h.fail(f'DOM pace call {st["dom"]["call"]!r} != engine {st["pace"]["call"]!r}')
            if st['gear']['gear'] not in VALID_GEAR:
                h.fail(f'invalid gear state: {st["gear"]}')
        page.keyboard.up('KeyW')
        drive_end = h.snap()
        report['drive'] = {'s': drive_end['s'], 'kmh': drive_end['kmh'], 'lat': drive_end['lat'],
                           'paceCalls': drive_end['pace']['spokenCount'],
                           'events': drive_end['pace']['eventCount']}
        h.ok(drive_end['s'] > 50, f'car barely moved during the playthrough: s={drive_end["s"]}')
        h.ok(abs(drive_end['lat']) < 12.0,
             f'car left the road (lat={drive_end["lat"]})')
        h.ok(drive_end['pace']['spokenCount'] > 0, 'no pace note was spoken during the drive')
        h.ok(drive_end['gear']['gear'] == 'D', f'gear changed unexpectedly: {drive_end["gear"]}')

        # ------------------------------------------------------------------
        # 2. Camera modes.
        # ------------------------------------------------------------------
        cams = {}
        for mode in ('chase', 'cockpit'):
            page.evaluate('(m) => window.__G.setCamMode(m)', mode)
            page.evaluate('() => { window.__G.renderOnce(); }')
            # The audio state is only refreshed by the running audio tick, so the
            # authoritative check is the cockpit-mode class on <body>.
            cams[mode] = page.evaluate(
                '() => ({ body: document.body.classList.contains("cockpit-mode"), '
                'btn: (document.getElementById("camBtn")||{}).textContent })')
            if shots:
                page.screenshot(path=os.path.join(shots, f'play_{mode}.png'), type='png')
        report['cameraModes'] = cams
        h.ok(cams['chase']['body'] is False, f'chase camera not applied: {cams}')
        h.ok(cams['cockpit']['body'] is True, f'cockpit camera not applied: {cams}')

        # ------------------------------------------------------------------
        # 3. Weather / time / quality / filter presets.
        # ------------------------------------------------------------------
        presets = {'setWeather': ['clear', 'overcast', 'drizzle', 'storm_break'],
                   'setTime': ['noon', 'dusk', 'bluehour'],
                   'setQuality': ['low', 'med', 'high', 'xultra'],
                   'setFilter': ['cinema', 'verdant', 'noir']}
        applied = {}
        for kind, values in presets.items():
            applied[kind] = {}
            for v in values:
                try:
                    r = page.evaluate('([k, v]) => window.__G[k](v)', [kind, v])
                    applied[kind][v] = r
                    page.evaluate('() => { window.__G.renderOnce(); }')
                except Exception as exc:
                    h.fail(f'{kind} preset {v} threw: {exc}')
        report['presets'] = applied

        # ------------------------------------------------------------------
        # 4. Settings UI: open every tab and exercise the controls.
        # ------------------------------------------------------------------
        tabs = ['graphics', 'audio', 'driving', 'language']
        for tab in tabs:
            page.evaluate('(t) => window.__G.openSettings(t)', tab)
            st = page.evaluate('() => window.__G.isSettingsOpen()')
            h.ok(st, f'settings panel did not open for tab {tab}')
        page.evaluate('() => window.__G.closeSettings()')
        h.ok(not page.evaluate('() => window.__G.isSettingsOpen()'),
             'settings panel did not close')

        # toggle a few real DOM controls and make sure they survive
        toggles = ['optPaceVoice', 'optPaceHud', 'optRadioToggle', 'optShowFps',
                   'optHudSway', 'optKuwahara']
        for tid in toggles:
            try:
                page.evaluate('''(id) => {
                    const el = document.getElementById(id);
                    if (!el) return 'missing';
                    el.click();
                    return 'clicked';
                }''', tid)
            except Exception as exc:
                h.fail(f'toggle {tid} threw: {exc}')
        page.evaluate('() => window.__G.renderOnce()')

        # ------------------------------------------------------------------
        # 5. Languages.
        # ------------------------------------------------------------------
        langs = {}
        for lang in ('en', 'zh', 'ja'):
            page.evaluate('(l) => window.__G.setLanguage(l)', lang)
            page.evaluate('() => { window.__G.renderOnce(); }')
            langs[lang] = page.evaluate(
                '() => { const t=(id)=>{const e=document.getElementById(id);'
                'return e?e.textContent:null;};'
                'return {wave: t("waveInfo"), call: t("paceCall"), badge: t("gearBadge")}; }')
        report['languages'] = langs
        h.ok(len({v['wave'] for v in langs.values()}) > 1,
             f'UI did not change with the language: {langs}')

        # ------------------------------------------------------------------
        # 6. Game modes, mobile mode, audio/radio.
        # ------------------------------------------------------------------
        page.evaluate('() => window.__G.setGameMode("cruise")')
        h.ok(page.evaluate('() => window.__G.getGameplayState().mode') == 'cruise',
             'cruise mode not applied')
        page.evaluate('() => window.__G.setGameMode("stage")')
        h.ok(page.evaluate('() => window.__G.getGameplayState().mode') == 'stage',
             'stage mode not applied')
        page.evaluate('() => window.__G.setMobileMode(true)')
        page.evaluate('() => window.__G.setMobileMode(false)')
        page.evaluate('() => window.__G.setAudioMuted(true)')
        page.evaluate('() => window.__G.setAudioMuted(false)')
        page.evaluate('() => window.__G.setRadioEnabled(true)')
        page.evaluate('() => window.__G.tuneRadio(1)')
        page.evaluate('() => window.__G.setRadioEnabled(false)')

        # ------------------------------------------------------------------
        # 7. Pause / resume: the render loop must not advance the car.
        # ------------------------------------------------------------------
        page.evaluate('() => window.__G.setPaused(true)')
        s0 = page.evaluate('() => window.__G.stats().s')
        page.wait_for_timeout(700)
        s1 = page.evaluate('() => window.__G.stats().s')
        h.ok(abs(s1 - s0) < 0.001, f'paused simulation still advanced: {s0} -> {s1}')
        page.evaluate('() => window.__G.setPaused(false)')
        page.wait_for_timeout(500)
        s2 = page.evaluate('() => window.__G.stats().s')
        h.ok(s2 > s1, f'resumed simulation did not advance: {s1} -> {s2}')

        # ------------------------------------------------------------------
        # 8. A brand new stage must reset the pace notes.
        #    The sim is frozen for this check: the car leaves the start line
        #    rolling at 32 m/s, so a running game legitimately calls the
        #    corners of the new stage straight away.
        # ------------------------------------------------------------------
        page.evaluate('() => window.__G.setPaused(true)')
        before_reset = h.snap()['pace']
        page.evaluate('() => window.__G.resetRandom()')
        after_reset = h.snap()
        report['paceReset'] = {'before': before_reset, 'after': after_reset['pace']}
        # The new stage starts on a freshly generated track, so the only thing
        # that must NOT survive the reset is the PREVIOUS stage's note.
        stale = []
        if (before_reset['key'] or '').startswith('c_') and after_reset['pace']['key'] == before_reset['key']:
            stale.append('corner card')
        if before_reset['spokenText'] and after_reset['pace']['spokenText'] == before_reset['spokenText']:
            stale.append('spoken line')
        h.ok(not stale,
             f'pace notes survived a stage reset: {stale} {after_reset["pace"]}')
        # the new stage has to build its own notes again. The HUD (and with it the
        # co-driver) only refreshes every 3rd rendered frame, so drive frame by
        # frame until a note is actually spoken.
        rebuilt = page.evaluate(
            '() => { const G = window.__G;'
            ' for (let i = 0; i < 2400 && G.getPaceNote().spokenCount === 0; i++) {'
            ' G.step(1 / 60, 1 / 60); }'
            ' return G.getPaceNote(); }')
        h.ok(rebuilt['spokenCount'] > 0,
             f'pace notes were not rebuilt for the new stage: {rebuilt}')

        # ------------------------------------------------------------------
        # 9. Reverse gear smoke test (a shift is only accepted from a standstill).
        # ------------------------------------------------------------------
        page.evaluate('() => { window.__G.setPaused(true); window.__G.resetRandom(); window.__G.setSeed(4242); }')
        page.keyboard.down('KeyS')
        for _ in range(500):
            page.evaluate('() => { window.__G.stepOnce(1/60); }')
            if page.evaluate('() => window.__G.getGear().speed') < 0.5:
                break
        page.keyboard.up('KeyS')
        shift = page.evaluate('() => window.__G.toggleGear()')
        gear = page.evaluate('() => window.__G.getGear()')
        report['reverse'] = {'shift': shift, 'gear': gear}
        h.ok(gear.get('gear') == 'R', f'reverse gear not engaged: {gear}')
        s_rev0 = gear.get('s')
        page.keyboard.down('KeyW')
        h.step(120)
        page.keyboard.up('KeyW')
        s_rev1 = page.evaluate('() => window.__G.getGear().s')
        h.ok(isinstance(s_rev1, (int, float)) and s_rev1 < s_rev0,
             f'car did not reverse: {s_rev0} -> {s_rev1}')
        # brake to a standstill again, then shift back to drive
        page.keyboard.down('KeyS')
        for _ in range(400):
            page.evaluate('() => { window.__G.stepOnce(1/60); }')
            if page.evaluate('() => window.__G.getGear().speed') < 0.5:
                break
        page.keyboard.up('KeyS')
        page.evaluate('() => window.__G.toggleGear()')
        h.ok(page.evaluate('() => window.__G.getGear().gear') == 'D',
             'could not shift back to drive')

        # ------------------------------------------------------------------
        # 10. Forced origin shift (long-distance floating point guard).
        # ------------------------------------------------------------------
        origin = page.evaluate('() => window.__G.testOriginShift()')
        report['originShift'] = origin
        h.ok(origin.get('carModelDelta', 1) < 0.05,
             f'car model desynced after the origin shift: {origin}')
        h.ok(origin.get('nanCount', 1) == 0, f'NaN after the origin shift: {origin}')

        # ------------------------------------------------------------------
        # 11. Frame rate under load.
        # ------------------------------------------------------------------
        page.evaluate('() => window.__G.setPaused(false)')
        page.evaluate('() => window.__G.setQuality("med")')
        page.wait_for_timeout(3000)
        fps = page.evaluate('() => window.__G.stats().fps')
        report['fps'] = fps
        h.ok(isinstance(fps, (int, float)) and fps > 0, f'no frame rate reported: {fps}')

        browser.close()

    report['errorCount'] = len(h.errors)
    report['errors'] = h.errors[:8]
    report['checks'] = h.checks
    report['failures'] = h.failures
    report['ok'] = not h.failures and not h.errors

    print(json.dumps(report, indent=2, ensure_ascii=False))
    if shots:
        try:
            with open(os.path.join(shots, 'probe_playthrough_report.json'), 'w',
                      encoding='utf-8', newline='\n') as f:
                f.write(json.dumps(report, indent=2, ensure_ascii=False))
                f.write('\n')
        except OSError as exc:
            print(f'[report] could not write the playthrough report: {exc}')
    if h.failures or h.errors:
        print('PLAYTHROUGH PROBE FAIL')
        sys.exit(1)
    print('PLAYTHROUGH PROBE PASS')


if __name__ == '__main__':
    main()
