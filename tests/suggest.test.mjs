// What the window finds in recorded episodes and what it suggests.
// Run: node --test tests/suggest.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

new Function(fs.readFileSync(new URL("../studio/web/js/logic.js", import.meta.url), "utf8")).call(globalThis);
const { Logic } = globalThis;
const facts = (patch) => ({ frames: 600, moves: true, head: 10, tail: 20, speed: 100, jerk: 1, gap: 34, same: { front: 1, gripper: 2 }, ...patch });
const codes = (...params) => Logic.findings(...params).map(([code]) => code);

test("a trim leaves a short still part at both ends", () => {
  assert.deepEqual(Logic.trimFor(facts({ head: 60, tail: 300 }), .5, 1), { start: 45, end: 270 });
  assert.deepEqual(Logic.trimFor(facts({ head: 10, tail: 20 }), .5, 1), { start: 0, end: 0 });
  assert.deepEqual(Logic.trimFor(facts({ head: 60, tail: 300 }), 0, 0), { start: 60, end: 300 });
});

test("a trim never makes an episode shorter than a second and never touches one without movement", () => {
  assert.deepEqual(Logic.trimFor(facts({ frames: 100, head: 40, tail: 40 }), 0, 0), { start: 0, end: 0 });
  assert.deepEqual(Logic.trimFor(facts({ moves: false, head: 600, tail: 600 }), .5, 1), { start: 0, end: 0 });
});

test("every finding appears for its reason and only for it", () => {
  assert.deepEqual(codes(facts()), []);
  assert.deepEqual(codes(facts({ tail: 60 })), ["still_end"]);
  assert.deepEqual(codes(facts({ head: 60 })), ["still_start"]);
  assert.deepEqual(codes(facts({ jerk: 3.5 })), ["jerk"]);
  assert.deepEqual(codes(facts({ gap: 80 })), ["missed"]);
  assert.deepEqual(codes(facts({ missed: 2 })), ["missed"]);
  assert.deepEqual(codes(facts({ same: { front: 9, gripper: 1 } })), ["frozen"]);
  assert.deepEqual(codes(facts({ moves: false })), ["motionless"]);
  assert.deepEqual(codes(facts({ ended: "longest", tail: 3 })), ["cut_off"]);
  assert.deepEqual(codes(facts({ ended: "longest", tail: 20 })), [], "the arm had already come to rest");
  assert.deepEqual(codes(facts({ ended: "you", tail: 3 })), []);
  assert.deepEqual(codes(facts(), undefined, [700, 900]), ["short"]);
  assert.deepEqual(codes(facts(), undefined, [100, 500]), ["long"]);
  assert.deepEqual(codes(facts(), undefined, undefined, "Episode 3"), ["repeat"]);
});

test("a still part that is already cut is not found again, unknown times are not called missed", () => {
  assert.deepEqual(codes(facts({ head: 60, tail: 300 }), { start: 45, end: 270 }), []);
  assert.deepEqual(codes(facts({ gap: null })), []);
});

test("unusual lengths need enough episodes to compare", () => {
  assert.deepEqual(Logic.usualLengths([100, 900]), [0, Infinity]);
  const [low, high] = Logic.usualLengths([600, 610, 620, 630, 640, 650, 660, 670, 1500]);
  assert.ok(low < 600 && low > 500 && high > 670 && high < 800, `${low} ${high}`);
});

test("validation is chosen by conditions, evenly and without excluded episodes", () => {
  const episodes = (label, n) => Array.from({ length: n }, () => ({ label, use: true }));
  const all = [...episodes("usual", 30), ...episodes("tilted", 10), ...episodes("new_place", 3)];
  const chosen = Logic.suggestSplit(all, .1);
  assert.deepEqual(chosen.map((i) => all[i].label), ["usual", "usual", "usual", "tilted"]);
  assert.deepEqual(chosen.slice(0, 3), [5, 15, 25]);
  assert.deepEqual(Logic.suggestSplit(all, .1), chosen);
  all[5].use = false;
  assert.ok(!Logic.suggestSplit(all, .1).includes(5));
  for (const share of [.05, .3]) for (const label of ["usual", "tilted"]) {
    const part = Logic.suggestSplit(all, share).filter((i) => all[i].label === label).length, whole = all.filter((e) => e.use && e.label === label).length;
    assert.ok(part >= 1 && part < whole, `${label} ${share}: ${part} of ${whole}`);
  }
});

test("an object that lies nearer to the place of another condition is found, and only then", () => {
  const at = (id, x, y) => ({ id, at: [x, y] }), conditions = [at("usual", 247, 450), at("tilted", 247, 450), at("near_wall", 238, 350), at("right", 393, 442), at("right_tilted", 373, 377), { id: "light", at: null }];
  const other = (label, ...seen) => Logic.nearer(conditions, label, seen);
  for (const seen of [[237, 462], [260, 463], [241, 406]]) assert.deepEqual(other("usual", ...seen), [], `usual ${seen}`);
  assert.deepEqual(other("near_wall", 244, 380), []);
  assert.deepEqual(other("usual", 390, 440), ["right"]);
  assert.deepEqual(other("right", 250, 448), ["usual", "tilted"], "two conditions have the same place, the picture cannot tell them apart");
  assert.deepEqual(other("usual", 320, 446), [], "between two places nothing is sure");
  assert.deepEqual(other("light", 390, 440), [], "the place of this condition is not known");
  for (const nothing of [null, undefined]) assert.deepEqual(Logic.nearer(conditions, "usual", nothing), [], "an object that was not seen says nothing");
});
