// === rallycar.js ===
// Physics + state of the rally car. The procedural geometry, the shader programs
// and every draw call live in `src/car_visual.js` (`PV.CarVisual`); this module
// only owns the simulation and publishes an interpolated pose.
(function (global) {
  'use strict';

  const PV = (global.PV = global.PV || {});

  PV.RallyCar = class RallyCar {
    constructor(gl, textures) {
      this.gl = gl;
      this.tex = textures;
      // ── VISUAL LAYER ───────────────────────────────────────────────
      // The mesh set and the shader programs are SHARED by every car (see
      // `PV.getCarVisualAssets`), so a second car costs zero extra geometry
      // memory and zero extra shader compiles. `PV.CarVisual` owns the draw
      // state; this class only publishes a pose and never touches a VAO.
      this.assets = PV.getCarVisualAssets(gl, textures);
      this.visual = new PV.CarVisual(gl, this.assets);
      this.cockpitV4 = PV.CockpitV4 ? new PV.CockpitV4(gl) : null;
      this.modelMat = PV.M4.create();
      // ── VISUAL POSE (interpolated) ────────────────────────────────────────
      // The simulation pose (this.pos / this.yaw / ...) is authoritative and only
      // advances on fixed 1/60 s ticks. The visual pose below is what actually gets
      // rendered: it is lerped between the previous and the current simulation
      // state by `alpha` so that motion stays smooth on 120/144 Hz displays while
      // the physics remains frame-rate independent (a hard prerequisite for the
      // online layer — see docs/ROADMAP.md Phase 0).
      this.visModelMat = PV.M4.create();
      this.visPos = [0, 0, 0];
      this.visYaw = 0; this.visPitch = 0; this.visBank = 0;
      this.visFwd = [0, 0, 1]; this.visRight = [-1, 0, 0];
      // Previous simulation pose (the "from" end of the interpolation).
      this.prevPos = [0, 0, 0];
      this.prevYaw = 0; this.prevPitch = 0; this.prevBank = 0;
      this.prevSuspBounce = 0; this.prevBodyRoll = 0; this.prevBodyPitch = 0;
      this.dashCanvas = document.createElement('canvas');
      this.dashCanvas.width = 512; this.dashCanvas.height = 256;
      this.dashCtx = this.dashCanvas.getContext('2d');
      this.dashTex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, this.dashTex);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      this._dashFrame = 0;
      this.wheelOffsets = PV.CAR_WHEEL_OFFSETS;
      this.reset();
    }


    reset() {
      this.s = 38.0; this.lat = 0.0; this.speed = 32.0;
      this.vLong = 32.0; this.vLat = 0.0; this.headingErr = 0.0;
      this.latVel = 0.0; this.yawRate = 0.0; this.slipAngle = 0.0;
      this.driftAngle = 0.0; this.steerInput = 0.0; this.wheelSpin = 0.0;
      this.bodyRoll = 0.0; this.bodyRollVel = 0.0;
      this.bodyPitch = 0.0; this.bodyPitchVel = 0.0;
      this.suspBounce = 0.0; this.suspVel = 0.0;
      this.wheelJounce = [0, 0, 0, 0]; this.wheelJounceVel = [0, 0, 0, 0];
      this.weightShift = 0.0; this.gripFactor = 0.88; this.isBraking = false;
      this.understeer = 0.0; this.surfaceType = 'gravel'; this.driftVel = 0.0;
      this.prevThrottleSmooth = 0.0; this.counterSteerActive = false;
      this.wallImpactVel = 0.0; this.impactShake = 0.0; this.onVerge = false;
      this.brakeGlow = 0.0; this.backfireTimer = 0.0;
      this.pos = [0, 0, 0]; this.yaw = 0; this.pitch = 0; this.bank = 0;
      this.fwd = [0, 0, 1]; this.right = [-1, 0, 0];
      this.boost = 100.0; this.boosting = false;
      this.gameMode = this.gameMode || 'stage';
      this.boost = this.gameMode === 'cruise' ? 100.0 : 45.0;
      this.driftScore = 0; this.driftCombo = 1.0; this.driftBank = 0;
      this.lastBankedPts = 0; this.wallHitEvent = false; this.lostBankPts = 0;
      this.checkpointEvent = false; this.roadCurv = 0; this._driftGrace = 0;
      this.checkpoints = 0; this.nextCheckpointS = 400.0;
      this.inPuddle = false; this.puddleIntensity = 0.0;
      this.driftHoldTimer = 0.0; this.autoDemo = true; this.handbrakeAmt = 0.0;
      this.prevThrottle = 0.0; this.backfireEvent = false;
      // Reverse gear state: 'D' = drive, 'R' = reverse. The gear selector only
      // accepts a shift once the car has actually come to a stop.
      this.gear = 'D'; this.gearLock = 0.0; this.gearShiftReason = '';
      this.perfectDriftEvent = false; this.checkpointWarned = false;
      // Reset the interpolation endpoints so the first rendered frame after a
      // reset is exact (no lerp from a stale pose) — see updateVisualPose().
      this.syncVisualPose();
    }

    /**
     * D <-> R gear selector.
     * A rally car can only be shifted into reverse once it has actually stopped,
     * so the request is refused while the car is still rolling (the HUD shows a
     * short "slow down first" hint). Returns { ok, gear, reason }.
     */
    shiftGear() {
      if (this.gearLock > 0) return { ok: false, gear: this.gear, reason: 'locked' };
      const speedAbs = Math.abs(this.vLong || 0);
      if (speedAbs > 2.2) {
        this.gearShiftReason = 'tooFast';
        return { ok: false, gear: this.gear, reason: 'tooFast' };
      }
      this.gear = (this.gear === 'D') ? 'R' : 'D';
      this.gearLock = 0.35;
      this.gearShiftReason = 'shifted';
      // The drivetrain is engaged from a standstill: the car settles before the
      // new gear takes effect (no instantaneous velocity snap).
      this.vLong = 0.0;
      this.vLat *= 0.35;
      this.yawRate *= 0.35;
      // Like a real driver, the car is straightened up a little when the gear is
      // selected, so backing out of a skewed stand-still does not start a spin.
      this.headingErr *= 0.6;
      this.autoDemo = false;
      return { ok: true, gear: this.gear, reason: 'shifted' };
    }

    /**
     * Copy the current simulation pose into the interpolation endpoints.
     * Called on reset and whenever the pose changes discontinuously.
     */
    syncVisualPose() {
      this.prevPos[0] = this.pos[0]; this.prevPos[1] = this.pos[1]; this.prevPos[2] = this.pos[2];
      this.prevYaw = this.yaw; this.prevPitch = this.pitch; this.prevBank = this.bank;
      this.prevSuspBounce = this.suspBounce;
      this.prevBodyRoll = this.bodyRoll; this.prevBodyPitch = this.bodyPitch;
      this.visPos[0] = this.pos[0]; this.visPos[1] = this.pos[1]; this.visPos[2] = this.pos[2];
      this.visYaw = this.yaw; this.visPitch = this.pitch; this.visBank = this.bank;
      this.visFwd[0] = this.fwd[0]; this.visFwd[1] = this.fwd[1]; this.visFwd[2] = this.fwd[2];
      this.visRight[0] = this.right[0]; this.visRight[1] = this.right[1]; this.visRight[2] = this.right[2];
      this.updateVisualPose(1);
    }

    /**
     * Translate the simulation pose AND the interpolation endpoints together.
     * Used by the floating-origin test, which teleports the car forward before
     * the recentring callback runs.
     */
    translatePose(dx, dz) {
      this.pos[0] += dx; this.pos[2] += dz;
      this.prevPos[0] += dx; this.prevPos[2] += dz;
      this.visPos[0] += dx; this.visPos[2] += dz;
    }

    /**
     * Shift the simulation pose AND the interpolation "from" endpoint together.
     * The floating-origin recentering callback must move both, otherwise the
     * interpolator would lerp across the origin jump and streak the car.
     */
    shiftOriginPose(dx, dz) {
      this.pos[0] -= dx; this.pos[2] -= dz;
      this.prevPos[0] -= dx; this.prevPos[2] -= dz;
      this.visPos[0] -= dx; this.visPos[2] -= dz;
    }

    /**
     * Compute the interpolated visual pose for rendering.
     * @param {number} alpha 0 = previous sim state, 1 = current sim state.
     */
    updateVisualPose(alpha) {
      const a = Math.max(0, Math.min(1, alpha));
      const p = this.prevPos, c = this.pos;
      this.visPos[0] = p[0] + (c[0] - p[0]) * a;
      this.visPos[1] = p[1] + (c[1] - p[1]) * a;
      this.visPos[2] = p[2] + (c[2] - p[2]) * a;
      // Shortest-arc yaw interpolation (yaw wraps at +/-PI).
      let dyaw = this.yaw - this.prevYaw;
      while (dyaw > Math.PI) dyaw -= Math.PI * 2;
      while (dyaw < -Math.PI) dyaw += Math.PI * 2;
      this.visYaw = this.prevYaw + dyaw * a;
      this.visPitch = this.prevPitch + (this.pitch - this.prevPitch) * a;
      this.visBank = this.prevBank + (this.bank - this.prevBank) * a;
      const susp = this.prevSuspBounce + (this.suspBounce - this.prevSuspBounce) * a;
      const bRoll = this.prevBodyRoll + (this.bodyRoll - this.prevBodyRoll) * a;
      const bPitch = this.prevBodyPitch + (this.bodyPitch - this.prevBodyPitch) * a;
      const cy = Math.cos(this.visYaw), sy = Math.sin(this.visYaw);
      this.visFwd[0] = sy; this.visFwd[1] = Math.sin(this.visPitch); this.visFwd[2] = cy;
      this.visRight[0] = -cy; this.visRight[1] = 0; this.visRight[2] = sy;
      PV.M4.fromTRS(
        this.visModelMat,
        [this.visPos[0], this.visPos[1] + susp, this.visPos[2]],
        this.visYaw, -this.visPitch + bPitch, this.visBank + bRoll, 1, 1, 1
      );
      // The ground contact shadow must follow the RENDERED car, not the raw
      // simulation pose, otherwise it slides up to one tick behind the body.
      this.visual.setContactShadow(
        this.visPos[0], this.visPos[1] + 0.01, this.visPos[2],
        this.visYaw, -this.visPitch, this.visBank
      );
    }

    step(dt, input, track) {
      const clampedDt = Math.min(0.05, Math.max(0.001, dt));
      const sp = track.sampleAtS(this.s);
      if (!sp) return;
      // Snapshot the PRE-step pose: this is the "from" end of the render
      // interpolation. Must happen before any physics mutates pos/yaw/roll.
      this.prevPos[0] = this.pos[0]; this.prevPos[1] = this.pos[1]; this.prevPos[2] = this.pos[2];
      this.prevYaw = this.yaw; this.prevPitch = this.pitch; this.prevBank = this.bank;
      this.prevSuspBounce = this.suspBounce;
      this.prevBodyRoll = this.bodyRoll; this.prevBodyPitch = this.bodyPitch;
      this.backfireEvent = false;
      this.perfectDriftEvent = false;

      // Sync internal longitudinal speed if external probe/reset modified this.speed directly
      if (!Number.isFinite(this.vLong) || Math.abs(this.speed - Math.hypot(this.vLong, this.vLat || 0)) > 2.5) {
        this.vLong = (this.gear === 'R') ? -Math.abs(this.speed || 0) : Math.max(0, this.speed || 0);
        this.vLat = 0.0;
      }
      if (!Number.isFinite(this.headingErr)) this.headingErr = 0.0;
      this.impactShake = Math.max(0, (this.impactShake || 0) - clampedDt * 3.8);

      const userActive = Math.abs(input.steer) > 0.05 || input.throttle > 0.05 || input.brake > 0.05 || input.handbrake || input.boost;
      if (userActive) this.autoDemo = false;

      // REVERSE GEAR: 'R' reverses the drivetrain, the accelerator then pushes the
      // car backwards along the stage. The gear can only be changed from a standstill.
      const reversing = (this.gear === 'R');
      if (this.gearLock > 0) this.gearLock = Math.max(0.0, this.gearLock - clampedDt);

      let throttle = input.throttle, brake = input.brake, steer = input.steer, handbrake = input.handbrake, wantBoost = input.boost;
      // The attract-mode autopilot never drives in reverse.
      if (reversing && this.autoDemo) { this.autoDemo = false; }

      // Sample upcoming curvature early for both autoDemo and Frenet dynamics
      const lookStep = Math.max(5.0, Math.abs(this.vLong) * 0.28);
      const spNext = track.sampleAtS(this.s + lookStep);
      let roadCurv = 0, dPitchDs = 0;
      if (spNext) {
        let dy = spNext.yaw - sp.yaw;
        while (dy > Math.PI) dy -= Math.PI * 2;
        while (dy < -Math.PI) dy += Math.PI * 2;
        roadCurv = dy / lookStep;
        dPitchDs = ((spNext.pitch || 0) - (sp.pitch || 0)) / lookStep;
      }
      const spFar = track.sampleAtS(this.s + Math.max(18.0, Math.abs(this.vLong) * 0.85));
      let farCurv = roadCurv;
      if (spFar && spNext) {
        let dyF = spFar.yaw - spNext.yaw;
        while (dyF > Math.PI) dyF -= Math.PI * 2;
        while (dyF < -Math.PI) dyF += Math.PI * 2;
        farCurv = dyF / Math.max(10.0, Math.max(18.0, Math.abs(this.vLong) * 0.85) - lookStep);
      }
      const crestG = Math.max(-1.4, Math.min(1.4, dPitchDs * this.vLong * this.vLong * 0.024));
      this.crestG = crestG;
      this.roadCurv = roadCurv;

      if (this.autoDemo) {
        // Stanley / lookahead path tracker driving the real Frenet bicycle physics smoothly
        const targetLat = Math.max(-1.4, Math.min(1.4, -roadCurv * 45.0));
        const latErr = this.lat - targetLat;
        const desiredHeading = Math.max(-0.42, Math.min(0.42, Math.atan2(latErr * 0.65, Math.max(9.0, this.vLong)) + roadCurv * 6.5));
        const headDiff = this.headingErr - desiredHeading;
        steer = Math.max(-0.92, Math.min(0.92, headDiff * 2.45 - roadCurv * 22.0));
        const cornerSpdCap = Math.max(17.5, 36.5 - Math.max(Math.abs(roadCurv), Math.abs(farCurv)) * 780.0);
        if (this.vLong > cornerSpdCap + 3.0) { throttle = 0.0; brake = Math.min(0.75, (this.vLong - cornerSpdCap) * 0.12); }
        else if (this.vLong < cornerSpdCap) { throttle = 0.88; brake = 0.0; }
        else { throttle = 0.35; brake = 0.0; }
        handbrake = false;
      }

      if (this.driftHoldTimer > 0) {
        this.driftHoldTimer = Math.max(0, this.driftHoldTimer - clampedDt);
        handbrake = true; steer = -0.85; throttle = 0.92;
      }

      if (this.prevThrottle > 0.6 && throttle < 0.2 && this.vLong > 20) this.backfireEvent = true;
      this.prevThrottle = throttle;
      this.isBraking = brake > 0.12 || handbrake;
      this.brakeGlow += ((this.isBraking ? 1.0 : 0.0) - this.brakeGlow) * Math.min(1, clampedDt * 12.0);
      if (this.backfireEvent) this.backfireTimer = 0.16;
      else this.backfireTimer = Math.max(0, this.backfireTimer - clampedDt);

      // 1. Weighted Mechanical Steering Actuator + Speed-Progressive Front Lock
      const steerResp = Math.abs(steer) > Math.abs(this.steerInput) ? 7.2 : 10.4;
      this.steerInput += (steer - this.steerInput) * Math.min(1, clampedDt * steerResp);

      // Boost Economy: Stage mode rewards skill driving with boost; Free Cruise stays unlimited
      if (this.gameMode === 'cruise') {
        this.boost = 100.0;
        this.boosting = !!wantBoost;
      } else {
        if (wantBoost && this.boost > 2.0 && !reversing) {
          this.boosting = true;
          this.boost = Math.max(0.0, this.boost - 28.0 * clampedDt);
        } else {
          this.boosting = false;
          if (!this.isBraking && this.vLong > 18.0) {
            this.boost = Math.min(100.0, this.boost + 1.8 * clampedDt);
          }
        }
      }

      // 2. Three-Zone Surface Model (Main Road -> Loose Gravel Verge -> Guardrail Barrier)
      const segWet = sp.seg ? sp.seg.wet : 0.44;
      const tId = sp.seg ? (sp.seg.themeId || 0) : 0;
      const isTarmac = !!(sp.seg && (sp.seg.surfMode === 1 || sp.seg.surfMode === 2));
      const baseMu = isTarmac ? 1.18 : (tId === 1 ? 0.78 : (tId === 2 || tId === 4 ? 0.92 : (tId === 5 ? 1.00 : 0.98)));
      const paceB  = isTarmac ? 6.8  : (tId === 1 ? 4.1  : 5.3); // Cornering stiffness shape (higher = crisper turn-in bite)
      const paceC  = isTarmac ? 1.38 : (tId === 1 ? 1.24 : 1.30);
      const vergeThreshold = PV.TRACK_CFG.ROAD_HALF_W - 0.95;
      const onShoulder = Math.abs(this.lat) > vergeThreshold;
      this.onVerge = onShoulder;
      const surfaceGrip = baseMu * (1.0 - segWet * 0.16) * (this.inPuddle ? 0.82 : 1.0) * (onShoulder ? 0.68 : 1.0);
      this.gripFactor = surfaceGrip;
      this.surfaceType = this.inPuddle ? 'water' : (onShoulder ? 'mud' : (isTarmac ? 'tarmac' : (tId === 1 ? 'snow' : 'gravel')));

      // 3. Longitudinal Weight Transfer (Braking / Lift-Off -> Front Load; Hard Throttle -> Rear Squat)
      const liftOff = Math.max(0.0, (this.prevThrottleSmooth || 0) - throttle);
      this.prevThrottleSmooth = (this.prevThrottleSmooth || 0) + (throttle - (this.prevThrottleSmooth || 0)) * Math.min(1, clampedDt * 5.0);
      const crestUnload = Math.max(0.0, -crestG * 0.34);
      const targetShift = Math.max(-1.0, Math.min(1.0,
        brake * 1.25 + (handbrake ? 0.45 : 0.0) + liftOff * 0.65 - throttle * 0.90 - Math.sin(sp.pitch || 0) * 0.85
      ));
      this.weightShift += (targetShift - this.weightShift) * Math.min(1, clampedDt * 8.2);

      // 4. TRUE FRENET-FRAME 2D BICYCLE + PACEJKA-LITE TIRE DYNAMICS
      //    (Zero crab-slide soap feel; real heading, tire slip, cornering drag & forgiving caster assist)
      const mass = 1280.0;
      const Iz = 1480.0;
      const Lf = 1.32, Lr = 1.32;
      const gAcc = 9.81;
      const vertScale = Math.max(0.55, 1.0 - crestUnload * 0.42);
      const staticLoad = mass * gAcc * 0.5 * vertScale;
      const loadTransfer = mass * gAcc * 0.18 * this.weightShift * vertScale;
      const loadF = Math.max(mass * 1.6, staticLoad + loadTransfer);
      const loadR = Math.max(mass * 1.4, staticLoad - loadTransfer);

      // Speed-sensitive front wheel steer angle delta (+delta = front wheels point LEFT in RH Y-Up)
      // Speed-sensitive lock. The old 1/(1+0.032v) curve still allowed 14 deg of front
      // wheel at 155 km/h (a real car uses 5-7), so a keyboard flick rotated the car at
      // 2 g and threw it at the barrier. 1/(1+0.085v) gives ~7 deg at 155 km/h and keeps
      // a full 34 deg of lock for hairpins.
      const maxSteer = 0.60 / (1.0 + Math.abs(this.vLong) * 0.085);
      const curSlip = Math.atan2(this.vLat, Math.max(4.0, Math.abs(this.vLong)));
      // Natural self-aligning pneumatic caster assist (helps keyboard drivers hold & catch slides smoothly)
      const casterAssist = (Math.abs(curSlip) > 0.08 && !this.autoDemo)
        ? Math.max(-0.24, Math.min(0.24, -curSlip * 0.42))
        : 0.0;
      const delta = -this.steerInput * maxSteer + casterAssist * (1.0 - Math.min(0.55, Math.abs(this.steerInput) * 0.55));
      const cosD = Math.cos(delta), sinD = Math.sin(delta);

      // Front & rear axle slip angles (RH Y-Up: yawRate > 0 rotates LEFT -> front moves -right, rear moves +right)
      // REVERSE GEAR: with vLong < 0 the tyres roll BACKWARDS, so the slip angle between a
      // wheel and its velocity flips sign - the classic bicycle model is only valid for a
      // positive longitudinal speed. The reverse case is therefore evaluated with the
      // physical slip angles directly instead of a mirrored frame: the steer term flips,
      // so wheels left make the nose swing RIGHT exactly like a real car backing up, and
      // the Coriolis term keeps the SIGNED longitudinal speed.
      const vDen = Math.max(4.5, Math.abs(this.vLong));
      const lowSpdBlend = Math.min(1.0, Math.abs(this.vLong) / 3.2);
      const vLatF = this.vLat - Lf * this.yawRate;
      const vLatR = this.vLat + Lr * this.yawRate;
      const steerTerm = reversing ? -delta : delta;
      const alphaF = Math.atan2(vLatF, vDen) + steerTerm;
      const alphaR = Math.atan2(vLatR, vDen);

      const pacejka = (a, B, C) => Math.sin(C * Math.atan(B * a));
      const muF = surfaceGrip * (brake > 0.7 && Math.abs(this.vLong) > 16 ? 0.90 : 1.02);
      const isCounterSteer = Math.abs(curSlip) > 0.10 && (this.steerInput * curSlip < -0.02);
      this.counterSteerActive = isCounterSteer;
      // Handbrake: the rear tyres lose grip over ~90 ms instead of instantly. The old
      // one-frame 75 % grip cut snapped the chassis into a 75 deg spin inside 1 s and
      // made the slide impossible to catch on a keyboard.
      this.handbrakeAmt = Math.min(1.0, Math.max(0.0, (this.handbrakeAmt || 0) + (handbrake ? 1 : -1) * clampedDt / 0.09));
      const hbGrip = 1.0 - 0.72 * this.handbrakeAmt;
      const rearMod = Math.max(0.24, hbGrip * (isCounterSteer ? 1.06 : (1.0 - throttle * 0.14 - Math.max(0, this.weightShift) * 0.16)));
      const muR = Math.max(0.20, surfaceGrip * rearMod);

      const FyF = -loadF * muF * pacejka(alphaF, paceB, paceC) * lowSpdBlend;
      const FyR = -loadR * muR * pacejka(alphaR, paceB * 0.96, paceC) * lowSpdBlend;

      // Measure front tire saturation (understeer telemetry)
      const peakAlpha = 0.24;
      this.understeer += (Math.max(0, Math.min(1, (Math.abs(alphaF) - peakAlpha) / 0.38)) - (this.understeer || 0)) * Math.min(1, clampedDt * 8.0);

      // Real longitudinal forces: AWD torque curve, genuine engine braking + rolling/aero/verge/puddle/cornering drag
      // REVERSE GEAR: the accelerator always pushes the car along the CURRENT gear direction and every
      // braking / drag term opposes the ACTUAL motion, so the very same equations also describe the car
      // rolling backwards down a hill.
      const maxSpeed = this.boosting ? 50.0 : 45.0;
      const revMaxSpeed = 6.5;
      // Drive force: a power-limited curve that falls off with speed, then hard-capped
      // by what the tyres can actually put down (mu * normal load). The old tune made
      // ~2.5 g of drive force - 0-100 km/h in 1.4 s, top speed in 2.5 s - which erased
      // every trace of throttle modulation. Target: 0-100 in ~4.5 s, Vmax ~150 km/h.
      const speedFracLong = Math.min(1.0, Math.abs(this.vLong) / maxSpeed);
      const torqueCurve = 1.0 - 0.40 * speedFracLong;
      const driveRaw = reversing
        ? throttle * 6.2 * (0.62 + 0.38 * surfaceGrip)
        : throttle * (this.boosting ? 12.2 : 9.9) * torqueCurve * (0.70 + 0.30 * surfaceGrip);
      const tractionCap = surfaceGrip * gAcc * 0.92;
      const driveMag = Math.min(driveRaw, tractionCap);
      const driveAccel = reversing ? -driveMag : driveMag;
      const brakeGripCap = surfaceGrip * gAcc * 1.15;
      const brakeMag = Math.min(brake * 13.5 + (handbrake ? 4.0 : 0.0), brakeGripCap);
      const engineBrakeMag = (throttle < 0.08 && Math.abs(this.vLong) > 1.5) ? (1.35 + Math.abs(this.vLong) * 0.028) : 0.0;
      const rollDrag = 0.48 + (onShoulder ? 4.4 : 0.0) + (this.inPuddle ? 1.3 * this.puddleIntensity : 0.0);
      const aeroDrag = 0.0022 * this.vLong * Math.abs(this.vLong);
      const gradeForce = gAcc * Math.sin(sp.pitch || 0) * 0.72;
      const cornerInducedDrag = (Math.abs(FyF * sinD) * 0.45 + Math.abs(FyR * Math.sin(curSlip)) * 0.26) / mass;
      // +1 = rolling forward, -1 = rolling backwards, 0 = standing still
      const motionSign = this.vLong > 0.05 ? 1 : (this.vLong < -0.05 ? -1 : 0);
      const rolling = motionSign !== 0;

      const aLong = driveAccel
        - (rolling ? brakeMag * motionSign : 0)
        - (rolling ? engineBrakeMag * motionSign : 0)
        - (rolling ? rollDrag * motionSign : 0)
        - aeroDrag
        - gradeForce
        - (rolling ? cornerInducedDrag * motionSign : 0)
        - this.vLat * this.yawRate * 0.35;
      const hydroTug = this.inPuddle ? Math.sin(this.s * 0.75) * 1.45 * this.puddleIntensity * lowSpdBlend : 0.0;
      const vergeTug = onShoulder ? Math.sign(this.lat) * 1.25 * lowSpdBlend : 0.0;
      // Body-frame lateral acceleration. NOTE: with e1=fwd, e2=right and omega=+r*up the
      // kinematics are a_lat = v_dot - u*r, so v_dot = F_lat/m + u*r. The PLUS sign is
      // correct here (a minus sign was measured to spin the car into the barrier).
      let aLat = (FyF * cosD + FyR) / mass + this.vLong * this.yawRate + hydroTug + vergeTug;
      // Reverse gear: light stability control (ESP). Backing up at low speed with a
      // skewed chassis would otherwise swing the tail out, so the lateral velocity is
      // gently pulled back to zero — exactly what a real ESP does when reversing.
      if (reversing && Math.abs(this.vLat) > 0.5) {
        aLat -= Math.sign(this.vLat) * Math.min(3.0, (Math.abs(this.vLat) - 0.5) * 2.4);
      }
      // Reverse gear: the car is slow and light on grip, so the yaw is damped much
      // harder than in forward driving — otherwise the chassis wanders while backing up.
      const yawDamp = -this.yawRate * (1.05 + (isCounterSteer ? 0.75 : 0.0)) * Iz * (reversing ? 3.0 : 1.0);
      const yawAccel = (-FyF * Lf * cosD + FyR * Lr + yawDamp) / Iz;

      this.vLong = Math.max(reversing ? -revMaxSpeed : 0.0, Math.min(reversing ? 0.0 : maxSpeed, this.vLong + aLong * clampedDt));
      this.vLat  = Math.max(-18.0, Math.min(18.0, this.vLat + aLat * clampedDt));
      const yawLimit = reversing ? 1.15 : 3.2;
      this.yawRate = Math.max(-yawLimit, Math.min(yawLimit, this.yawRate + yawAccel * clampedDt));
      if (Math.abs(this.vLong) < 0.8 && throttle < 0.05) {
        this.vLat *= Math.max(0, 1.0 - clampedDt * 8.0);
        this.yawRate *= Math.max(0, 1.0 - clampedDt * 8.0);
      }

      // Exact Frenet-frame integration along curved centerline
      const cosH = Math.cos(this.headingErr), sinH = Math.sin(this.headingErr);
      const denom = Math.max(0.42, 1.0 + roadCurv * this.lat);
      const dsDt = (this.vLong * cosH + this.vLat * sinH) / denom;
      const dLatDt = -this.vLong * sinH + this.vLat * cosH;

      // In reverse the stage distance is allowed to run backwards; forward driving
      // keeps the strict "never travel backwards" contract of the original model.
      const dsStep = reversing ? (dsDt * clampedDt) : Math.max(0.0, dsDt * clampedDt);
      this.s += dsStep;
      // The car may not reverse past the start line of the stage.
      if (this.s < 4.0) {
        this.s = 4.0;
        if (this.vLong < 0) this.vLong = 0;
      }
      this.lat += dLatDt * clampedDt;
      this.latVel = dLatDt;
      this.headingErr += this.yawRate * clampedDt - roadCurv * dsStep;
      // Keep the chassis inside a +/-83 deg envelope. The old 68 deg clamp fired during
      // ordinary handbrake slides and pinned the car sideways with a dead wheel.
      if (Math.abs(this.headingErr) > 1.45) {
        this.headingErr = Math.sign(this.headingErr) * 1.45;
        this.yawRate *= 0.55;
      }

      // 5. ZONE 3: TRUE OBB BARRIER COLLISION (Normal Impact Impulse, Scrape Friction & Heading Deflection)
      const absHeadObb = Math.abs(this.headingErr);
      const obbHalfLat = 1.14 * Math.cos(absHeadObb) + 2.24 * Math.sin(absHeadObb);
      const isBridgeSeg = sp.seg && sp.seg.surfMode === 1;
      const isTunnelSeg = sp.seg && sp.seg.surfMode === 2;
      const wallClearance = isBridgeSeg ? (PV.TRACK_CFG.ROAD_HALF_W + 0.50)
                          : isTunnelSeg ? (PV.TRACK_CFG.ROAD_HALF_W + 0.56)
                          : (PV.TRACK_CFG.ROAD_HALF_W + 0.42);
      const maxLat = Math.max(2.0, wallClearance - obbHalfLat - 0.14);
      this.maxLatAllowed = maxLat;
      this.obbHalfLat = obbHalfLat;
      if (Math.abs(this.lat) > maxLat) {
        const wallSide = Math.sign(this.lat); // +1 = right barrier, -1 = left barrier
        const pen = Math.abs(this.lat) - maxLat;
        this.lat = wallSide * maxLat;

        const vS = this.vLong * cosH + this.vLat * sinH;
        const vLatRoad = -this.vLong * sinH + this.vLat * cosH;
        const vNormal = vLatRoad * wallSide; // > 0 means impacting into barrier

        // Deflect nose smoothly back along barrier tangent when angled into the wall
        if (this.headingErr * wallSide < 0) {
          this.headingErr *= Math.max(0.35, 1.0 - clampedDt * 9.5);
        }
        const cosH2 = Math.cos(this.headingErr), sinH2 = Math.sin(this.headingErr);

        // Scrape friction always opposes the ACTUAL direction of travel (works in reverse too)
        const sSign = vS > 0.05 ? 1 : (vS < -0.05 ? -1 : 0);
        // Backing out along a barrier scrubs far less speed than charging into it.
        const scrapeBase = reversing ? 3.0 : 7.5;
        let vSNew = vS;
        if (sSign !== 0) {
          vSNew = vS - sSign * (scrapeBase + Math.max(0, vNormal) * 1.8) * clampedDt;
          vSNew = sSign > 0 ? Math.max(0.0, vSNew) : Math.min(0.0, vSNew);
        }
        let vLatNew = vLatRoad;
        if (vNormal > 0.25) {
          // Real impact energy dissipation (NO 14 m/s free wall-riding floor!)
          const lossFrac = Math.min(0.30, vNormal * 0.038);
          const along = Math.abs(vSNew) * (1.0 - lossFrac) - vNormal * 0.28;
          vSNew = sSign * Math.max(0.0, along);
          vLatNew = -wallSide * Math.min(4.2, vNormal * 0.28 + pen * 2.5);
          this.yawRate = wallSide * Math.min(1.6, vNormal * 0.18);
          this.suspVel += Math.min(0.35, 0.08 + vNormal * 0.04);
          this.bodyRollVel += -wallSide * Math.min(1.4, 0.35 + vNormal * 0.16);
          if (vNormal > 1.4 || pen > 0.06) {
            this.wallImpactVel = Math.max(this.wallImpactVel || 0, vNormal);
            this.impactShake = Math.min(1.0, (this.impactShake || 0) + Math.min(0.85, vNormal * 0.11));
            this.wallHitEvent = true;
            this.lostBankPts = Math.round(this.driftBank * this.driftCombo);
          }
        } else {
          // Grazing contact. While reversing, only the component that presses INTO
          // the barrier is removed so a skewed car can still back up along the wall;
          // forward driving keeps its original "stick to the wall" response.
          vLatNew = reversing
            ? (vLatRoad - wallSide * Math.max(0, vNormal))
            : (-wallSide * Math.min(1.2, pen * 2.0));
        }

        // Reconstruct body-frame velocity from post-collision road-frame velocity
        this.vLong = reversing ? (vSNew * cosH2 - vLatNew * sinH2) : Math.max(0.0, vSNew * cosH2 - vLatNew * sinH2);
        this.vLat  = vSNew * sinH2 + vLatNew * cosH2;
        this.latVel = vLatNew;
        this.driftCombo = 1.0; this.driftBank = 0; this._driftGrace = 0;
      }

      // Unified speed & true chassis slip angle
      this.speed = Math.hypot(this.vLong, this.vLat);
      this.slipAngle = Math.atan2(this.vLat, Math.max(4.0, Math.abs(this.vLong)));
      // driftAngle = true chassis slip angle (drives spray, audio tire roar & drift scoring authentically!)
      this.driftAngle = this.slipAngle;

      if (this.s >= this.nextCheckpointS) {
        this.checkpoints++; this.nextCheckpointS += 400.0;
        this.checkpointEvent = true;
        this.checkpointWarned = false;
      }

      const absDrift = Math.abs(this.driftAngle);
      if (absDrift > 0.14 && this.speed > 13.0) {
        const pts = absDrift * this.speed * 5.6 * clampedDt;
        const prevBank = this.driftBank;
        this.driftBank += pts;
        this._driftGrace = 0.50;
        if (prevBank < 450 && this.driftBank >= 450) this.perfectDriftEvent = true;
        this.driftCombo = Math.min(5.0, this.driftCombo + clampedDt * 0.45);
        this.boost = Math.min(100.0, this.boost + absDrift * clampedDt * 18.0);
      } else {
        if (this._driftGrace > 0) {
          this._driftGrace -= clampedDt;
        } else if (this.driftBank >= 35) {
          const banked = Math.round(this.driftBank * this.driftCombo);
          this.driftScore += banked;
          this.lastBankedPts = banked;
          this.driftBank = 0;
        } else {
          this.driftBank = 0;
          this.driftCombo = Math.max(1.0, this.driftCombo - clampedDt * 0.55);
        }
      }

      const spNow = track.sampleAtS(this.s);
      if (!spNow) return;
      const bankY = Math.sin(spNow.bank) * this.lat;
      // True 4-Wheel Exact Road Surface Grounding using true chassis headingErr!
      const halfWB = 1.32, halfTW = 0.88;
      const cHead = Math.cos(this.headingErr), sHead = Math.sin(this.headingErr);
      const sampleW = (lx, lz) => {
        const ds = lz * cHead - lx * sHead;
        const dLat = lx * cHead + lz * sHead;
        return track.sampleRoadSurfaceY ? track.sampleRoadSurfaceY(this.s + ds, this.lat + dLat) : (spNow.pos[1] + bankY);
      };
      const yFL = sampleW(-halfTW,  halfWB), yFR = sampleW(halfTW,  halfWB);
      const yRL = sampleW(-halfTW, -halfWB), yRR = sampleW(halfTW, -halfWB);
      const yWheelAvg = 0.25 * (yFL + yFR + yRL + yRR);
      const yCenterRoad = track.sampleRoadSurfaceY ? track.sampleRoadSurfaceY(this.s, this.lat) : (spNow.pos[1] + bankY);
      const groundedY = Math.max(yWheelAvg, yCenterRoad) + 0.022;
      const roadPitch = Math.atan2(((yFL + yFR) - (yRL + yRR)) * 0.5, halfWB * 2.0);
      const roadRoll  = Math.atan2(((yFR + yRR) - (yFL + yRL)) * 0.5, halfTW * 2.0);

      this.pos[0] = spNow.pos[0] + spNow.right[0] * this.lat;
      this.pos[1] = groundedY;
      this.pos[2] = spNow.pos[2] + spNow.right[2] * this.lat;
      this.yaw = spNow.yaw + this.headingErr;
      this.pitch = spNow.pitch * 0.55 + roadPitch * 0.45;
      this.bank  = spNow.bank  * 0.55 + roadRoll  * 0.45;

      // 6. Spring-Damper Body Roll, Weight-Transfer Pitch & 4-Wheel Independent Suspension Jounce
      const targetRoll = Math.max(-0.072, Math.min(0.072, (this.driftAngle * 0.14 + this.latVel * 0.009) * Math.min(1.0, this.speed / 14.0)));
      const rollAcc = 78.0 * (targetRoll - this.bodyRoll) - 11.5 * this.bodyRollVel;
      this.bodyRollVel += rollAcc * clampedDt;
      this.bodyRoll += this.bodyRollVel * clampedDt;
      this.bodyRoll = Math.max(-0.085, Math.min(0.085, this.bodyRoll));

      const targetPitch = Math.max(-0.045, Math.min(0.045, this.weightShift * 0.036 - (this.crestG || 0) * 0.022));
      const pitchAcc = 68.0 * (targetPitch - this.bodyPitch) - 10.5 * this.bodyPitchVel;
      this.bodyPitchVel += pitchAcc * clampedDt;
      this.bodyPitch += this.bodyPitchVel * clampedDt;
      this.bodyPitch = Math.max(-0.055, Math.min(0.055, this.bodyPitch));

      const crestLift = Math.max(-0.025, Math.min(0.055, -(this.crestG || 0) * 0.045));
      const roadBump = crestLift + (Math.sin(this.s * 1.85) * 0.012 + Math.sin(this.s * 4.7 + this.lat * 2.1) * 0.007) * Math.min(1.0, this.speed / 18.0) * (onShoulder ? 1.5 : 1.0);
      const suspAcc = 86.0 * (roadBump - this.suspBounce) - 12.2 * this.suspVel;
      this.suspVel += suspAcc * clampedDt;
      this.suspBounce += this.suspVel * clampedDt;
      this.suspBounce = Math.max(-0.025, Math.min(0.065, this.suspBounce));

      for (let wi = 0; wi < 4; wi++) {
        const phase = wi * 1.65 + (wi >= 2 ? 0.9 : 0.0);
        const wTarget = -crestLift * 0.45 + (Math.sin(this.s * 2.3 + phase) * 0.024 + Math.cos(this.s * 5.8 + phase) * 0.012) * Math.min(1.0, this.speed / 18.0) * (onShoulder ? 1.9 : 1.0);
        const wa = 110.0 * (wTarget - this.wheelJounce[wi]) - 15.0 * this.wheelJounceVel[wi];
        this.wheelJounceVel[wi] += wa * clampedDt;
        this.wheelJounce[wi] += this.wheelJounceVel[wi] * clampedDt;
      }
      this.gradePct = Math.round(Math.tan(this.pitch || 0) * 100);
      this.altitude = this.pos[1];
      // The wheels spin backwards while the car is in reverse gear.
      this.wheelSpin += ((reversing ? this.vLong : this.speed) / 0.375) * clampedDt;

      const rutWave = Math.sin(this.s * 0.22) * 0.5 + 0.5;
      // Puddles sit in the ruts near the road edges and cover ~8 % of the stage. The old
      // rutWave > 0.44 test flooded 54 % of the road, so the car was randomly losing 26 %
      // of its grip and 2 m/s2 to drag - the single biggest source of "the car feels
      // unpredictable".
      this.inPuddle = (spNow.seg.type === 'water_crossing') || (rutWave > 0.86 && Math.abs(this.lat) > 1.1 && Math.abs(this.lat) < 3.8);
      this.puddleIntensity += ((this.inPuddle ? (spNow.seg.type === 'water_crossing' ? 1.0 : 0.72) : 0.22) - this.puddleIntensity) * Math.min(1, clampedDt * 6.0);

      const cy = Math.cos(this.yaw), sy = Math.sin(this.yaw);
      this.fwd = [sy, Math.sin(this.pitch), cy];
      this.right = [-cy, 0, sy];
      this.rebuildMatrices();
    }

    rebuildMatrices() {
      PV.M4.fromTRS(this.modelMat, [this.pos[0], this.pos[1] + this.suspBounce, this.pos[2]], this.yaw, -this.pitch + this.bodyPitch, this.bank + this.bodyRoll, 1, 1, 1);
      this.visual.setContactShadow(this.pos[0], this.pos[1] + 0.01, this.pos[2], this.yaw, -this.pitch, this.bank);
    }

    getWheelWorldPos(idx) {
      const o = this.wheelOffsets[idx];
      const cy = Math.cos(this.visYaw), sy = Math.sin(this.visYaw);
      return [
        this.visPos[0] + o[0] * cy + o[2] * sy,
        this.visPos[1] + 0.08,
        this.visPos[2] - o[0] * sy + o[2] * cy,
      ];
    }

    drawShadow(renderer) {
      this.visual.drawShadow(renderer, this.visModelMat);
    }

    updateDashTex() {
      const ctx = this.dashCtx;
      if (!ctx) return;
      const W = 512, H = 256;
      ctx.fillStyle = '#070b10';
      ctx.fillRect(0, 0, W, H);
      const kmh = Math.round((this.speed || 0) * 3.6);
      const rpmNorm = Math.max(0.15, Math.min(1.0, (kmh % 55) / 55 * 0.55 + kmh / 160 * 0.45));
      const gear = kmh < 5 ? 'N' : String(Math.min(6, 1 + Math.floor(kmh / 32)));
      // Top LED shift bar
      for (let i = 0; i < 16; i++) {
        const on = (i / 15) <= rpmNorm;
        ctx.fillStyle = !on ? '#141d26' : (i < 10 ? '#22e67b' : (i < 13 ? '#ffaa22' : '#ff3322'));
        ctx.fillRect(28 + i * 29, 18, 22, 16);
      }
      // RPM Gauge Arc
      ctx.strokeStyle = '#1b2836'; ctx.lineWidth = 14;
      ctx.beginPath(); ctx.arc(130, 152, 74, Math.PI * 0.78, Math.PI * 2.22); ctx.stroke();
      ctx.strokeStyle = rpmNorm > 0.82 ? '#ff4422' : '#2ee6ff';
      ctx.beginPath(); ctx.arc(130, 152, 74, Math.PI * 0.78, Math.PI * (0.78 + 1.44 * rpmNorm)); ctx.stroke();
      // Gear Box
      ctx.fillStyle = '#f29b38'; ctx.font = 'bold 74px sans-serif'; ctx.textAlign = 'center';
      ctx.fillText(gear, 130, 178);
      // Digital Speed
      ctx.fillStyle = '#eef8ff'; ctx.font = 'bold 84px sans-serif'; ctx.textAlign = 'right';
      ctx.fillText(String(kmh), 462, 162);
      ctx.fillStyle = '#6ec8e8'; ctx.font = 'bold 24px sans-serif';
      ctx.fillText('KM/H', 462, 198);
      ctx.fillStyle = this.boosting ? '#ff5522' : '#22e67b'; ctx.textAlign = 'left';
      ctx.fillText(this.boosting ? 'BOOST ACTIVE' : 'WET • AWD', 240, 224);
      const gl = this.gl;
      gl.bindTexture(gl.TEXTURE_2D, this.dashTex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, this.dashCanvas);
    }

    draw(renderer, time, inCockpit, sectorCount) {
      if (!inCockpit && !this._dashInit) {
        this.updateDashTex();
        this._dashInit = true;
      }
      // The visual layer owns every VAO / program / draw call; the physics layer
      // only hands over the interpolated pose and the wheel state.
      this.visual.draw(renderer, time, {
        modelMat: this.visModelMat,
        steerInput: this.steerInput,
        driftAngle: this.driftAngle,
        wheelSpin: this.wheelSpin,
        wheelJounce: this.wheelJounce,
        brakeGlow: this.brakeGlow,
        backfireTimer: this.backfireTimer,
        speed: this.speed,
        inCockpit: !!inCockpit,
        dashTex: this.dashTex,
      });
      // First-Person Cockpit View: render full high-detail V4 RALLY Rally Cockpit (zero clipping, live telemetry!)
      if (inCockpit && this.cockpitV4) {
        this.cockpitV4.draw(renderer, this, time, sectorCount);
      }
    }
  };
})(window);
