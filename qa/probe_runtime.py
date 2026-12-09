#!/usr/bin/env python3
"""Runtime probe for the Hill Pass Trail fixed-timestep core (ROADMAP Phase 0).

Answers three questions that the static gates cannot:

  1. Does the simulation actually advance at the fixed rate it claims?
     (`simStepsPerSecond` must land on 1/FIXED_DT = 60.0 Hz, not near the
     render rate.)
  2. Does the render loop stay ahead of the simulation on fast displays?
     (`stepsPerFrame` < 1 means the interpolator is doing real work.)
  3. Does a real keyboard input still move the car, and is the page clean of
     runtime errors?

Usage:
    python qa/probe_runtime.py [--html index.html] [--seconds 4.0] [--drive-steps 60]
"""
import argparse
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def launch_args():
    """Mirror the channel/GL strategy in verify_gates.py so both tools behave
    identically on Windows (real GPU) and on Linux CI (SwiftShader)."""
    if sys.platform == 'win32':
        return ['--use-gl=angle', '--use-angle=d3d11', '--enable-webgl',
                '--ignore-gpu-blocklist', '--disable-gpu-sandbox']
    return ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl',
            '--ignore-gpu-blocklist']


def launch(p):
    args = launch_args()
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
    ap.add_argument('--seconds', type=float, default=4.0, help='Measurement window in seconds.')
    ap.add_argument('--drive-steps', type=int, default=60, help='Manual fixed steps for the drive test.')
    ap.add_argument('--timeout', type=int, default=300, help='Boot timeout in seconds.')
    args = ap.parse_args()

    html = os.path.abspath(args.html)
    if not os.path.isfile(html):
        print(f'HTML bundle not found: {html}')
        sys.exit(1)

    errors = []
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

        # The boot overlay starts open, so the simulation is paused until the
        # player dismisses it. Close it before measuring.
        page.evaluate('() => { if (window.__G.isSettingsOpen()) window.__G.closeSettings(); window.__G.setPaused(false); }')
        time.sleep(0.5)
        a = page.evaluate('() => window.__G.getFixedStep()')
        time.sleep(args.seconds)
        c = page.evaluate('() => window.__G.getFixedStep()')

        steps = c['stepsTotal'] - a['stepsTotal']
        frames = c['simFrames'] - a['simFrames']
        steps_per_sec = steps / max(1e-6, args.seconds)

        s0 = page.evaluate('() => window.__G.stats().s')
        page.keyboard.down('KeyW')
        for _ in range(max(0, args.drive_steps)):
            page.evaluate('() => { window.__G.stepOnce(0.0167); }')
        page.keyboard.up('KeyW')
        s1 = page.evaluate('() => window.__G.stats().s')

        report = {
            'browserChannel': channel,
            'windowSeconds': args.seconds,
            'simStepsInWindow': steps,
            'renderFramesInWindow': frames,
            'stepsPerFrame': round(steps / max(1, frames), 4),
            'simStepsPerSecond': round(steps_per_sec, 3),
            'expectedSimHz': round(1.0 / c['fixedDt'], 3),
            'renderFps': page.evaluate('() => window.__G.stats().fps'),
            'driveDistanceM': round(s1 - s0, 2),
            'errorCount': len(errors),
            'errors': errors[:5],
        }
        browser.close()

    print(json.dumps(report, indent=2, ensure_ascii=False))

    ok = True
    if abs(report['simStepsPerSecond'] - report['expectedSimHz']) > 3.0:
        print(f"FAIL: simulation ran at {report['simStepsPerSecond']} Hz, expected ~{report['expectedSimHz']} Hz")
        ok = False
    if report['driveDistanceM'] < 10.0:
        print(f"FAIL: keyboard drive moved only {report['driveDistanceM']} m")
        ok = False
    if report['errorCount']:
        print(f"FAIL: {report['errorCount']} runtime error(s)")
        ok = False
    if not ok:
        sys.exit(1)
    print('RUNTIME PROBE PASS')


if __name__ == '__main__':
    main()
