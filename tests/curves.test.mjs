// What is said about two error curves and about two runs. Run: node --test tests/curves.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

new Function(fs.readFileSync(new URL("../studio/web/js/logic.js", import.meta.url), "utf8")).call(globalThis);
const { readCurves, changes, chartTable } = globalThis.Logic;
const curve = (count, every, f) => Array.from({ length: count }, (_, i) => [(i + 1) * every, f((i + 1) / count)]);
const jumps = (i) => .02 * Math.sin(i * 991);      // single points jump, as in a real log
const falls = curve(100, 100, (t) => .1 + .6 * Math.exp(-4 * t) + jumps(t) * .1);

test("nothing is said from a few points", () => {
  assert.equal(readCurves(falls.slice(0, 5), [], false).state, "early");
  assert.equal(readCurves(falls, curve(3, 1250, () => .3), true).state, "early");
  assert.equal(readCurves([], [], true).state, "early");
});

test("without validation episodes only the training loss is described", () => {
  const r = readCurves(falls, [], false);
  assert.equal(r.state, "noValidation");
  assert.ok(r.trainChange < 0);
});

test("learning, stuck, no easier for new episodes, memorizing", () => {
  const steady = curve(100, 100, (t) => .5 * Math.exp(-3 * t));
  assert.equal(readCurves(steady, curve(8, 1250, (t) => .7 * Math.exp(-2 * t)), true).state, "learning");
  assert.equal(readCurves(curve(100, 100, () => .4), curve(8, 1250, () => .5), true).state, "flat");
  assert.equal(readCurves(steady, curve(8, 1250, () => .3), true).state, "gap");
  const over = readCurves(steady, curve(8, 1250, (t) => .3 + (t - .5) ** 2), true);
  assert.equal(over.state, "overfit");
  assert.equal(over.best[0], 5000);
  assert.ok(over.rise > .8);
});

test("a growing training loss is not called memorizing", () => {
  assert.notEqual(readCurves(curve(100, 100, (t) => .1 + t), curve(8, 1250, (t) => .2 + t), true).state, "overfit");
});

test("a number in the table of a chart stands only at the step it was measured at", () => {
  const rows = chartTable([curve(100, 100, (t) => t), [[1250, .3], [2500, .2]]]);
  assert.deepEqual(rows.filter((row) => row[2] !== undefined), [[1250, .13, .3], [2500, .25, .2]], "training loss is the mean up to its step");
  assert.deepEqual([rows[0], rows.at(-1)], [[100, .01, undefined], [10000, 1, undefined]]);
  assert.ok(rows.length < 30 && rows.every((row, i) => !i || row[0] > rows[i - 1][0]));
  assert.deepEqual(chartTable([[[100, .5]], [[1250, .3]]]), [[100, .5, undefined], [1250, undefined, .3]]);
});

test("only the settings that differ are named", () => {
  const a = { dataset: "datasets/1.0", model: "act", steps: 10000, batch: 8, rate: 1e-5, seed: 1000 };
  assert.deepEqual(changes(a, { ...a }), []);
  assert.deepEqual(changes(a, { ...a, dataset: "datasets/1.1", seed: 1 }), ["dataset", "seed"]);
});
