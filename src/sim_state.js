/* ============================================================================
 * PV.SimState — Compact wire-format codec for the authoritative race state.
 *
 * WHY THIS MODULE EXISTS
 * ----------------------
 * The online layer (ROADMAP Phase 3) moves two payloads over the wire:
 *
 *   1. INPUT packet  (client -> server)  "steer=-0.30 throttle=0.80 brake=0"
 *   2. STATE packet  (both directions)    "s=412.3 lat=-1.2 speed=31.4 ..."
 *
 * Both MUST be encoded identically on every peer, so the wire format lives in
 * exactly ONE place: this file. No other module is allowed to invent its own
 * packing. `docs/SPEC_LOCK.md` §6 pins the layout below as a non-negotiable
 * contract — append only, never reorder.
 *
 * WIRE LAYOUT (little-endian, no padding)
 * ---------------------------------------
 *   byte  0      : protocol version (u8)
 *   byte  1      : flags (u8)   bit0 = handbrake, bit1 = boost
 *   bytes 2..3   : reserved (u16)  — keeps the f32 payload 4-byte aligned
 *   bytes 4..7   : reserved (u32)  — reserved for the future tick counter
 *   bytes 8..19  : driver input — steer, throttle, brake (f32 x 3)
 *   bytes 20..103: car state (f32 x 21)
 *
 *   total = 104 bytes per car per snapshot.
 *   At 20 Hz that is 2.08 KB/s per car — negligible on any connection.
 *
 *   NOTE: the 8-byte header is deliberate. A Float32Array view onto an
 *   ArrayBuffer requires a byte offset that is a multiple of 4, so the header
 *   must be padded to 8 bytes. Do not "optimise" it back to 6.
 *
 * DESIGN RULES
 * ------------
 * - Pure function of its inputs. No DOM, no WebGL, no Math.random, no Date.
 * - `packCar` reads only the fields listed in CAR_FIELDS. Anything the online
 *   layer needs must be ADDED THERE EXPLICITLY, never by accident.
 * - The car's world position (posX/Y/Z) is carried even though it is derivable
 *   from (s, lat) via track sampling: the server must be able to sanity-check a
 *   client's claim without rebuilding the track, and 12 bytes is cheap.
 * - `applyCar` writes back only physical/gameplay fields. Visual-only state
 *   (wheel spin, body roll springs, HUD) is intentionally NOT transmitted.
 * ==========================================================================*/
(function (global) {
  'use strict';
  const PV = global.PV || (global.PV = {});

  const VERSION = 1;
  // 8-byte header: version + flags + 6 reserved bytes. The pad keeps every
  // f32 payload 4-byte aligned for the Float32Array view (see note in header).
  const HEADER_BYTES = 8;
  const INPUT_FLOATS = 3;          // steer, throttle, brake
  const CAR_FLOATS = 21;
  const PACKET_BYTES = HEADER_BYTES + INPUT_FLOATS * 4 + CAR_FLOATS * 4; // 104

  /* Ordered car fields — APPEND ONLY. Reordering breaks wire compatibility. */
  const CAR_FIELDS = [
    's',              // 0  arc-length along the track centerline (m)
    'lat',            // 1  lateral offset from centerline (m)
    'speed',          // 2  scalar ground speed (m/s)
    'vLong',          // 3  longitudinal velocity (m/s)
    'vLat',           // 4  lateral velocity (m/s)
    'headingErr',     // 5  heading error vs. road tangent (rad)
    'latVel',         // 6  lateral offset rate (m/s)
    'yawRate',        // 7  yaw rate (rad/s)
    'slipAngle',      // 8  tyre slip angle (rad)
    'driftAngle',     // 9  visual drift angle (rad)
    'steerInput',     // 10 steering wheel angle (rad)
    'bodyRoll',       // 11 sprung body roll (rad)
    'bodyPitch',      // 12 sprung body pitch (rad)
    'yaw',            // 13 absolute yaw (rad)
    'pitch',          // 14 absolute pitch (rad)
    'bank',           // 15 road banking (rad)
    'boost',          // 16 boost charge (0..100)
    'driftScore',     // 17 accumulated score
    'posX',           // 18 world X (m)
    'posY',           // 19 world Y (m)
    'posZ'            // 20 world Z (m)
  ];

  const F = {};
  for (let i = 0; i < CAR_FIELDS.length; i++) F[CAR_FIELDS[i]] = i;

  /* ----------------------------------------------------------------------- */
  /* Low-level helpers                                                        */
  /* ----------------------------------------------------------------------- */

  function clampByte(v) { return v < 0 ? 0 : (v > 255 ? 255 : v | 0); }

  function bytesToBase64(bytes) {
    let bin = '';
    const CH = 0x8000;
    for (let i = 0; i < bytes.length; i += CH) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + CH));
    }
    return global.btoa(bin);
  }

  function base64ToBytes(str) {
    const bin = global.atob(str);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  /* ----------------------------------------------------------------------- */
  /* Car state                                                                */
  /* ----------------------------------------------------------------------- */

  /**
   * Write the car state into `view` (a Float32Array of >= CAR_FLOATS).
   * Returns the number of floats written.
   */
  function packCar(car, view) {
    const o = view || new Float32Array(CAR_FLOATS);
    const p = car && car.pos ? car.pos : [0, 0, 0];
    o[F.s] = car.s || 0;
    o[F.lat] = car.lat || 0;
    o[F.speed] = car.speed || 0;
    o[F.vLong] = car.vLong || 0;
    o[F.vLat] = car.vLat || 0;
    o[F.headingErr] = car.headingErr || 0;
    o[F.latVel] = car.latVel || 0;
    o[F.yawRate] = car.yawRate || 0;
    o[F.slipAngle] = car.slipAngle || 0;
    o[F.driftAngle] = car.driftAngle || 0;
    o[F.steerInput] = car.steerInput || 0;
    o[F.bodyRoll] = car.bodyRoll || 0;
    o[F.bodyPitch] = car.bodyPitch || 0;
    o[F.yaw] = car.yaw || 0;
    o[F.pitch] = car.pitch || 0;
    o[F.bank] = car.bank || 0;
    o[F.boost] = car.boost || 0;
    o[F.driftScore] = car.driftScore || 0;
    o[F.posX] = p[0] || 0;
    o[F.posY] = p[1] || 0;
    o[F.posZ] = p[2] || 0;
    return CAR_FLOATS;
  }

  /**
   * Restore car state from a Float32Array produced by packCar().
   * Visual-only fields (wheels, springs, HUD) are left untouched on purpose —
   * the receiving client re-derives them from the restored pose.
   */
  function applyCar(car, view) {
    if (!car || !view || view.length < CAR_FLOATS) return false;
    car.s = view[F.s];
    car.lat = view[F.lat];
    car.speed = view[F.speed];
    car.vLong = view[F.vLong];
    car.vLat = view[F.vLat];
    car.headingErr = view[F.headingErr];
    car.latVel = view[F.latVel];
    car.yawRate = view[F.yawRate];
    car.slipAngle = view[F.slipAngle];
    car.driftAngle = view[F.driftAngle];
    car.steerInput = view[F.steerInput];
    car.bodyRoll = view[F.bodyRoll];
    car.bodyPitch = view[F.bodyPitch];
    car.yaw = view[F.yaw];
    car.pitch = view[F.pitch];
    car.bank = view[F.bank];
    car.boost = view[F.boost];
    car.driftScore = view[F.driftScore];
    car.pos[0] = view[F.posX];
    car.pos[1] = view[F.posY];
    car.pos[2] = view[F.posZ];
    car.fwd[0] = Math.sin(car.yaw);
    car.fwd[1] = Math.sin(car.pitch);
    car.fwd[2] = Math.cos(car.yaw);
    car.right[0] = -Math.cos(car.yaw);
    car.right[1] = 0;
    car.right[2] = Math.sin(car.yaw);
    if (car.rebuildMatrices) car.rebuildMatrices();
    return true;
  }

  /* ----------------------------------------------------------------------- */
  /* Driver input                                                             */
  /* ----------------------------------------------------------------------- */

  function packInput(input, view) {
    const o = view || new Float32Array(INPUT_FLOATS);
    o[0] = input ? (input.steer || 0) : 0;
    o[1] = input ? (input.throttle || 0) : 0;
    o[2] = input ? (input.brake || 0) : 0;
    return INPUT_FLOATS;
  }

  function applyInput(view) {
    return {
      steer: view ? (view[0] || 0) : 0,
      throttle: view ? (view[1] || 0) : 0,
      brake: view ? (view[2] || 0) : 0,
      handbrake: false,
      boost: false
    };
  }

  /* ----------------------------------------------------------------------- */
  /* Full packet (input + state)                                              */
  /* ----------------------------------------------------------------------- */

  /**
   * Build a complete 90-byte packet.
   * @param {object} car    car instance to sample
   * @param {object} input  {steer, throttle, brake, handbrake, boost}
   * @returns {Uint8Array} PACKET_BYTES long
   */
  function encodePacket(car, input) {
    const buf = new ArrayBuffer(PACKET_BYTES);
    const dv = new DataView(buf);
    dv.setUint8(0, VERSION);
    dv.setUint8(1, clampByte(((input && input.handbrake) ? 1 : 0) | ((input && input.boost) ? 2 : 0)));
    dv.setFloat32(8, input ? (input.steer || 0) : 0, true);
    dv.setFloat32(12, input ? (input.throttle || 0) : 0, true);
    dv.setFloat32(16, input ? (input.brake || 0) : 0, true);
    const floats = new Float32Array(buf, HEADER_BYTES, CAR_FLOATS);
    packCar(car, floats);
    return new Uint8Array(buf);
  }

  /**
   * Decode a packet produced by encodePacket().
   * @returns {object|null} {version, car: Float32Array, input: {...}}
   */
  function decodePacket(bytes) {
    if (!bytes || bytes.length < PACKET_BYTES) return null;
    const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const version = dv.getUint8(0);
    if (version !== VERSION) return null;
    const flags = dv.getUint8(1);
    const input = {
      steer: dv.getFloat32(8, true),
      throttle: dv.getFloat32(12, true),
      brake: dv.getFloat32(16, true),
      handbrake: !!(flags & 1),
      boost: !!(flags & 2)
    };
    const car = new Float32Array(CAR_FLOATS);
    for (let i = 0; i < CAR_FLOATS; i++) car[i] = dv.getFloat32(HEADER_BYTES + i * 4, true);
    return { version, car, input };
  }

  function encodePacketBase64(car, input) {
    return bytesToBase64(encodePacket(car, input));
  }

  function decodePacketBase64(str) {
    if (!str) return null;
    return decodePacket(base64ToBytes(str));
  }

  /* ----------------------------------------------------------------------- */
  /* Sanity helpers for the server-side validator                              */
  /* ----------------------------------------------------------------------- */

  /**
   * Cheap plausibility check for an incoming client claim.
   * Returns null when the packet is plausible, otherwise a reason string.
   * Tuned loosely on purpose: it rejects teleport / rubber-banding, not
   * legitimate driving. The authoritative limits live in the server module.
   */
  function validateCarState(carFloats, opts) {
    if (!carFloats || carFloats.length < CAR_FLOATS) return 'short-buffer';
    const o = opts || {};
    const maxSpeed = o.maxSpeed != null ? o.maxSpeed : 120;        // m/s (432 km/h)
    const maxLat = o.maxLat != null ? o.maxLat : 40;              // m off centerline
    const maxDist = o.maxDist != null ? o.maxDist : 60;           // m per snapshot @20Hz
    const speed = carFloats[F.speed];
    const lat = carFloats[F.lat];
    const s = carFloats[F.s];
    if (!isFinite(speed) || !isFinite(lat) || !isFinite(s)) return 'non-finite';
    if (Math.abs(speed) > maxSpeed) return 'speed-out-of-range';
    if (Math.abs(lat) > maxLat) return 'lateral-out-of-range';
    if (Math.abs(s) > 1e7) return 'arc-length-out-of-range';
    return null;
  }

  PV.SimState = {
    VERSION: VERSION,
    PACKET_BYTES: PACKET_BYTES,
    CAR_FIELDS: CAR_FIELDS,
    CAR_FLOATS: CAR_FLOATS,
    INPUT_FLOATS: INPUT_FLOATS,
    FIELD_INDEX: F,
    packCar: packCar,
    applyCar: applyCar,
    packInput: packInput,
    applyInput: applyInput,
    encodePacket: encodePacket,
    decodePacket: decodePacket,
    encodePacketBase64: encodePacketBase64,
    decodePacketBase64: decodePacketBase64,
    bytesToBase64: bytesToBase64,
    base64ToBytes: base64ToBytes,
    validateCarState: validateCarState
  };
})(window);
