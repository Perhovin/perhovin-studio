// Run: node --test tests/logic.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

new Function(fs.readFileSync(new URL("../studio/web/js/logic.js", import.meta.url), "utf8")).call(globalThis);
const { Logic } = globalThis;
const near = (a, b, tolerance) => assert.ok(Math.abs(a - b) <= tolerance, `${a} is not within ${tolerance} of ${b}`);

test("success interval matches known values", () => {
  const [low, high] = Logic.wilson(8, 10);
  near(low, 0.490, 0.001); near(high, 0.943, 0.001);
  near(Logic.wilson(4, 4)[0], 0.510, 0.001);
  assert.deepEqual(Logic.wilson(0, 0), [0, 1]);
});

test("Fisher test matches known values", () => {
  near(Logic.fisher(3, 4, 1, 4), 0.4857, 0.0001);
  near(Logic.fisher(1, 10, 11, 14), 0.002759, 0.00001);
  near(Logic.fisher(5, 5, 5, 5), 1, 1e-9);
});

test("attempts needed for two rates", () => {
  assert.equal(Logic.attemptsNeeded(0.5, 0.75), 58);
  assert.equal(Logic.attemptsNeeded(0.5, 0.5), Infinity);
});
