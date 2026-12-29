// Arm geometry from SO-ARM100 Simulation/SO101/so101_new_calib.urdf (Apache-2.0). Metres and radians inside, millimetres and degrees outside.
(function (root) {
  const PI = Math.PI, DEG = PI / 180;
  const CHAIN = [
    { xyz: [0.0388353, 0, 0.0624], rpy: [PI, 0, -PI] },
    { xyz: [-0.0303992, -0.0182778, -0.0542], rpy: [-PI / 2, -PI / 2, 0] },
    { xyz: [-0.11257, -0.028, 0], rpy: [0, 0, PI / 2] },
    { xyz: [-0.1349, 0.0052, 0], rpy: [0, 0, -PI / 2] },
    { xyz: [0, -0.0611, 0.0181], rpy: [PI / 2, 0.0486795, PI] },
  ];
  const TIP = { xyz: [-0.0079, 0, -0.1044], rpy: [0, PI, 0] };
  const JAW = { xyz: [0.0202, 0.0188, -0.0234], rpy: [PI / 2, 0, 0] };
  const JAW_CLOSED = -10, JAW_END = [0, -0.082, 0.019];
  const arm = { zero: [0, 0, 0, 0, 0], jaw: 110 };      // the same as in kinematics.py, set by the program

  function rotation([r, p, y]) {
    const [cr, sr, cp, sp, cy, sy] = [Math.cos(r), Math.sin(r), Math.cos(p), Math.sin(p), Math.cos(y), Math.sin(y)];
    return [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr,
            sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr,
            -sp, cp * sr, cp * cr];
  }
  const mul = (a, b) => {
    const out = new Array(9);
    for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) out[3 * i + j] = a[3 * i] * b[j] + a[3 * i + 1] * b[3 + j] + a[3 * i + 2] * b[6 + j];
    return out;
  };
  const apply = (m, v) => [0, 1, 2].map((i) => m[3 * i] * v[0] + m[3 * i + 1] * v[1] + m[3 * i + 2] * v[2]);
  const add = (a, b) => a.map((x, i) => x + b[i]);

  function step(frame, link, angle) {
    const p = add(frame.p, apply(frame.r, link.xyz));
    let r = mul(frame.r, link.rot || (link.rot = rotation(link.rpy)));
    if (angle !== undefined) r = mul(r, rotation([0, 0, angle]));
    return { p, r };
  }

  // Joint angles in degrees, gripper in percent. Returns every joint centre and the gripper tip.
  function forward(q) {
    let frame = { p: [0, 0, 0], r: [1, 0, 0, 0, 1, 0, 0, 0, 1] };
    const points = [frame.p];
    CHAIN.forEach((link, i) => { frame = step(frame, link, (q[i] + arm.zero[i]) * DEG); points.push(frame.p); });
    const hand = frame;
    const tip = step(hand, TIP);
    const open = JAW_CLOSED + arm.jaw * (q[5] ?? 0) / 100;
    const jaw = step(hand, JAW, open * DEG);
    const jawTip = add(jaw.p, apply(jaw.r, JAW_END));
    const mm = (p) => p.map((v) => v * 1000);
    return {
      points: points.map(mm), tip: mm(tip.p), jaw: mm(jaw.p), jawTip: mm(jawTip), hand: mm(hand.p),
    };
  }

  root.Kin = { forward, arm };
})(typeof window === "undefined" ? globalThis : window);
