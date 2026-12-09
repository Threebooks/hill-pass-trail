#!/usr/bin/env python3
"""Steering-direction regression probe.

Pins down the single most player-visible invariant of the drivetrain: which way
the car actually swings for a given key, in EVERY gear.

  drive   + A (wheels left)   -> the nose swings LEFT
  drive   + D (wheels right)  -> the nose swings RIGHT
  reverse + A (wheels left)   -> the nose swings RIGHT  (a real car backs up
                                 with the nose swinging away from the steer)
  reverse + D (wheels right)  -> the nose swings LEFT

The measurement is taken on a near-straight segment from a standstill, over the
first 0.7 s of the manoeuvre, before the car can wander off the road; the gear
is verified for every case so a refused shift can never be mistaken for a
result.

Usage:
    python qa/probe_steering.py [--html index.html]
"""
import argparse
import json
import os
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# Positive yawRate means "the nose rotates LEFT" throughout this codebase.
EXPECTED = {
    'drive_steer_left': 'LEFT',
    'drive_steer_right': 'RIGHT',
    'reverse_steer_left': 'RIGHT',
    'reverse_steer_right': 'LEFT',
}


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


def step(page, n=1):
    for _ in range(n):
        page.evaluate('() => { window.__G.stepOnce(1/60); }')


def measure(page, steer_key, reverse):
    # A fresh stage resets the gear as well, so no case can inherit the previous one.
    page.evaluate("() => { window.__G.setPaused(true); window.__G.resetRandom(); "
                  "window.__G.setSegment('straight'); }")
    page.keyboard.down('KeyS')
    for _ in range(600):
        step(page)
        if page.evaluate('() => window.__G.getCarState().speed') < 0.5:
            break
    page.keyboard.up('KeyS')
    step(page, 20)
    if reverse:
        res = page.evaluate('() => window.__G.toggleGear()')
        gear = page.evaluate('() => window.__G.getCarState().gear')
        if gear != 'R':
            return {'error': f'shift refused: {res}'}
    page.keyboard.down('KeyW')
    if steer_key:
        page.keyboard.down(steer_key)
    yaw, drift = [], []
    for i in range(42):
        step(page)
        if 12 <= i <= 41:
            st = page.evaluate('() => window.__G.getCarState()')
            yaw.append(st['yawRate'])
            drift.append(st['driftAngle'])
    if steer_key:
        page.keyboard.up(steer_key)
    page.keyboard.up('KeyW')
    return {
        'gear': page.evaluate('() => window.__G.getCarState().gear'),
        'meanYawRate': round(sum(yaw) / len(yaw), 4),
        'meanDriftAngle': round(sum(drift) / len(drift), 4),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--html', default=os.path.join(ROOT, 'index.html'))
    ap.add_argument('--timeout', type=int, default=300)
    args = ap.parse_args()

    html = os.path.abspath(args.html)
    if not os.path.isfile(html):
        print(f'HTML bundle not found: {html}')
        sys.exit(1)

    results, failures = {}, []
    with sync_playwright() as p:
        browser, channel = launch(p)
        page = browser.new_page(viewport={'width': 1280, 'height': 720})
        page.set_default_timeout(args.timeout * 1000)
        page.goto('file:///' + html.replace('\\', '/') + '?debug=1',
                  wait_until='domcontentloaded', timeout=args.timeout * 1000)
        page.wait_for_function('() => window.__G && window.__G.stats().frames > 1',
                               timeout=args.timeout * 1000)
        page.evaluate('() => { if (window.__G.isSettingsOpen()) window.__G.closeSettings(); }')

        for label, steer_key, reverse in (
            ('drive_steer_left', 'KeyA', False),
            ('drive_steer_right', 'KeyD', False),
            ('reverse_steer_left', 'KeyA', True),
            ('reverse_steer_right', 'KeyD', True),
        ):
            r = measure(page, steer_key, reverse)
            results[label] = r
            if 'error' in r:
                failures.append(f'{label}: {r["error"]}')
                continue
            turn = ('LEFT' if r['meanYawRate'] > 0.02
                    else ('RIGHT' if r['meanYawRate'] < -0.02 else 'flat'))
            r['noseSwing'] = turn
            if turn != EXPECTED[label]:
                failures.append(f'{label}: nose swings {turn}, expected {EXPECTED[label]} '
                                f'(meanYawRate={r["meanYawRate"]})')
        browser.close()

    report = {'browserChannel': channel, 'results': results, 'failures': failures,
              'ok': not failures}
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if failures:
        print('STEERING PROBE FAIL')
        sys.exit(1)
    print('STEERING PROBE PASS')


if __name__ == '__main__':
    main()
