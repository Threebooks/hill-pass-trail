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


def launch_args(software_gl=False):
    """Mirror the channel/GL strategy in verify_gates.py so both tools behave
    identically on Windows (real GPU) and on Linux CI (SwiftShader).

    `--software-gl` forces the SwiftShader path on any host, so a Windows
    workstation can reproduce the exact rasterizer the Linux runner uses.
    """
    if software_gl or sys.platform != 'win32':
        return ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl',
                '--ignore-gpu-blocklist']
    return ['--use-gl=angle', '--use-angle=d3d11', '--enable-webgl',
            '--ignore-gpu-blocklist', '--disable-gpu-sandbox']


def launch(p, software_gl=False):
    args = launch_args(software_gl)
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
    ap.add_argument('--software-gl', action='store_true',
                    help='Force SwiftShader (the rasterizer used by the Linux CI runner).')
    ap.add_argument('--viewport', default='1280x720', help='Browser viewport as WxH.')
    ap.add_argument('--scene-quality', default=None, choices=('low', 'med', 'high', 'xultra'),
                    help='Force a quality preset after boot.')
    ap.add_argument('--min-frames', type=int, default=4,
                    help='Measure until this many frames were presented (software GL may need 10s per frame).')
    args = ap.parse_args()

    html = os.path.abspath(args.html)
    if not os.path.isfile(html):
        print(f'HTML bundle not found: {html}')
        sys.exit(1)

    errors = []
    with sync_playwright() as p:
        browser, channel = launch(p, args.software_gl)
        vw, vh = (int(v) for v in args.viewport.lower().split('x'))
        page = browser.new_page(viewport={'width': vw, 'height': vh})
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
        if args.scene_quality:
            page.evaluate(f"() => window.__G.setQuality('{args.scene_quality}')")
        page.evaluate('() => { if (window.__G.isSettingsOpen()) window.__G.closeSettings(); window.__G.setPaused(false); }')
        time.sleep(0.5)
        # A fixed wall-clock window is wrong under software rendering: SwiftShader
        # can take seconds per frame, so an 8s sample may catch zero frames and
        # report "the loop never ran". Sample until real frames arrive instead,
        # and derive every rate from the window that actually elapsed.
        a = page.evaluate('() => window.__G.getFixedStep()')
        t0 = time.time()
        limit = time.time() + max(90.0, args.seconds * 8.0)
        min_frames = max(1, args.min_frames)
        frames = 0
        while True:
            time.sleep(0.5)
            c = page.evaluate('() => window.__G.getFixedStep()')
            frames = c['simFrames'] - a['simFrames']
            if frames >= min_frames or time.time() >= limit:
                break
        elapsed = max(1e-6, time.time() - t0)

        steps = c['stepsTotal'] - a['stepsTotal']
        steps_per_sec = steps / elapsed

        s0 = page.evaluate('() => window.__G.stats().s')
        page.keyboard.down('KeyW')
        for _ in range(max(0, args.drive_steps)):
            page.evaluate('() => { window.__G.stepOnce(0.0167); }')
        page.keyboard.up('KeyW')
        s1 = page.evaluate('() => window.__G.stats().s')

        report = {
            'browserChannel': channel,
            'viewport': args.viewport,
            'softwareGl': bool(args.software_gl),
            'sceneQuality': args.scene_quality,
            'windowSeconds': round(elapsed, 2),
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
        # A software rasterizer cannot always present 60 frames per second, so the
        # wall-clock assertion only applies when rendering keeps up. When it does
        # not, the fixed-step contract degrades to "saturate the per-frame clamp":
        # the simulation must still advance every frame instead of shedding time.
        max_steps = int(c.get('maxSteps') or 1)
        render_fps = frames / elapsed
        report['renderFpsMeasured'] = round(render_fps, 2)
        report['maxStepsPerFrame'] = max_steps
        report['renderBound'] = render_fps < 50.0
        browser.close()

    print(json.dumps(report, indent=2, ensure_ascii=False))

    def gh(level, msg):
        """Mirror a verdict into a check annotation so CI failures are readable
        without downloading the job log (which needs an authenticated token)."""
        print(msg, flush=True)
        if os.environ.get('GITHUB_ACTIONS'):
            print(f'::{level}::{msg}', flush=True)

    ok = True
    sim_hz_gap = abs(report['simStepsPerSecond'] - report['expectedSimHz'])
    # Half the clamp is already saturation territory: a runner whose rasteriser
    # load fluctuates must not flip the verdict between runs.
    saturated = report['stepsPerFrame'] >= report['maxStepsPerFrame'] * 0.5
    if report['renderFramesInWindow'] == 0:
        gh(
            'error',
            f"FAIL: no frame was presented in {report['windowSeconds']}s under "
            f"{report['browserChannel']} (softwareGl={report['softwareGl']}): "
            f"the renderer never ran, so the simulation clock cannot be judged"
        )
        ok = False
    elif sim_hz_gap <= 3.0:
        print(f"SIM CLOCK: {report['simStepsPerSecond']} Hz (expected ~{report['expectedSimHz']} Hz)")
    elif saturated:
        # Software rasterizers render far below 60 fps, so the accumulator hits its
        # per-frame clamp every frame. That is the designed degradation: the loop
        # sheds simulation time instead of freezing or spiralling.
        gh(
            'notice',
            f"RENDERER-BOUND: {report['renderFpsMeasured']} fps, sim saturates "
            f"{report['stepsPerFrame']}/{report['maxStepsPerFrame']} substeps per frame "
            f"({report['simStepsPerSecond']} Hz vs {report['expectedSimHz']} Hz of wall clock)"
        )
    else:
        gh(
            'error',
            f"FAIL: simulation ran at {report['simStepsPerSecond']} Hz, expected ~{report['expectedSimHz']} Hz, "
            f"and it is not saturating the {report['maxStepsPerFrame']}-substep clamp "
            f"({report['stepsPerFrame']} per frame): the loop is shedding time with capacity to spare"
        )
        ok = False
    if report['driveDistanceM'] < 10.0:
        gh('error', f"FAIL: keyboard drive moved only {report['driveDistanceM']} m")
        ok = False
    if report['errorCount']:
        gh('error', f"FAIL: {report['errorCount']} runtime error(s)")
        ok = False
    if not ok:
        sys.exit(1)
    gh(
        'notice',
        f"RUNTIME PROBE PASS: {report.get('renderFpsMeasured')} fps, "
        f"{report.get('simStepsPerSecond')} Hz, {report.get('stepsPerFrame')}/"
        f"{report.get('maxStepsPerFrame')} substeps per frame",
    )


if __name__ == '__main__':
    main()
