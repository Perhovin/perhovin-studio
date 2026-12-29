// What the program concludes from the records of a failure, and which step comes next. Without a browser.
// Run: node --test tests/causes.test.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";

new Function(fs.readFileSync(new URL("../studio/web/js/logic.js", import.meta.url), "utf8")).call(globalThis);
const { causeOf, nextStep, nextTrial } = globalThis.Logic;

const EPISODES = [4, 8, 11, 13, 2, 16];
const RUN = { ended: "longest", late: 0, answers: { usual: 95, worst: 211 }, same: { front: 1, gripper: 2 }, beyond: {} };
const FOUND = { pictures: [{ state: "good", code: "light_ok" }], usual: [5, 9.6], looks: [{ pose: 1, answer: 4 }, { pose: 2, answer: 5 }], lag: { now: EPISODES, episodes: EPISODES } };
const facts = (more = {}) => ({ changed: [], here: [3, 5], others: [2, 5], known: 30, run: RUN, found: FOUND, later: 0, ...more });
const end = (more) => causeOf(facts(more)).end;
const step = (code, more) => causeOf(facts(more)).steps.find((s) => s.code === code);

test("nothing unusual: the program does not make up a cause", () => {
  assert.equal(end({}), "unknown");
  assert.deepEqual(causeOf(facts()).steps.map((s) => s.state), ["good", "good", "good", "good", "good", "good"]);
});

test("attempt 6 of version 1: another position that is in no episode, the arm worked right after", () => {
  const found = causeOf({ changed: ["condition"], here: [0, 1], others: [11, 14], known: 0, run: null, found: null, later: 3 });
  assert.equal(found.end, "gap");
  assert.deepEqual(found.steps.map((s) => s.state), ["good", "good", "bad", "none", "none", "good"]);
  assert.equal(found.steps[1].answer, "one");
  assert.ok(found.steps[1].few);
});

test("every kind of cause, and the cheapest one wins", () => {
  assert.equal(end({ run: { ...RUN, late: 2 }, known: 0 }), "late");
  assert.equal(end({ run: { ...RUN, ended: "model_late" } }), "late");
  assert.equal(end({ run: { ...RUN, ended: "hot" }, known: 0 }), "arm");
  assert.equal(end({ found: { ...FOUND, lag: { now: [4, 30, 11, 13, 2, 16], episodes: EPISODES } } }), "arm");
  assert.equal(end({ found: { ...FOUND, pictures: [{ state: "warn", code: "view_moved" }] }, known: 0 }), "view");
  assert.equal(end({ run: { ...RUN, ended: "camera_silent" } }), "view");
  assert.equal(end({ changed: ["condition", "speed"], known: 0 }), "settings");
  assert.equal(end({ known: 0 }), "gap");
  assert.equal(end({ found: { ...FOUND, looks: [{ pose: 1, answer: 20 }] } }), "unlike");
  assert.equal(end({ found: { ...FOUND, looks: [{ pose: 9, answer: 2 }] } }), "unlike");
});

test("a STOP of a person is not a fault of the arm, a small lag neither", () => {
  assert.equal(step("arm", { run: { ...RUN, ended: "you_button" } }).state, "good");
  assert.equal(step("arm", { found: { ...FOUND, lag: { now: [4, 8, 11, 13, 6, 16], episodes: EPISODES } } }).state, "good");
});

test("what cannot be checked is said so", () => {
  const none = causeOf({ changed: null, here: [0, 0], others: [0, 0], known: null, run: null, found: null, later: 0 });
  assert.deepEqual(none.steps.map((s) => s.state), ["none", "none", "none", "none", "none", "none"]);
  assert.equal(none.end, "unknown");
  assert.equal(step("input", { found: { ...FOUND, pictures: null } }).state, "good", "drawn pictures are not compared, but the condition is known");
  assert.equal(step("answer", { found: { ...FOUND, usual: null } }).state, "none", "one episode says nothing about what is usual");
});

test("one condition, sometimes or everywhere", () => {
  const answer = (here, others) => step("conditions", { here, others }).answer;
  assert.deepEqual([answer([0, 5], [4, 5]), answer([2, 5], [4, 5]), answer([0, 5], [1, 5]), answer([0, 5], [0, 0])], ["one", "sometimes", "all", "only"]);
});

test("the next step on the way to a model", () => {
  const way = [["setup", "setup"], ["check", "check"], ["record", "record"], ["review", "review"], ["prepare", "prepare"], ["train", "train"], ["training", "training"], ["choose", "choose"], ["trial", "trial"], ["decide", "decide"], ["cause", "cause"]];
  for (const [fact, name] of way) assert.equal(nextStep({ [fact]: true }), name);
  assert.equal(nextStep({ record: true, prepare: true, cause: true }), "record", "all missing conditions are recorded before one version is built");
  assert.equal(nextStep({ trial: true, record: true, check: true }), "trial");
  assert.equal(nextStep({ training: "runs/run-2", trial: true, cause: true }), "training", "nothing can lead the arm while a model is trained");
  assert.equal(nextStep({ choose: "runs/run-2", check: true, cause: true }), "choose", "a finished training is not forgotten");
  assert.equal(nextStep({ started: "trials/3", trial: true, record: true }), "started", "neither is a trial that is not over yet");
  assert.equal(nextStep({ training: "runs/run-2", started: "trials/3" }), "training");
  assert.equal(nextStep({ setup: true, check: true, record: true }), "setup", "a new project first gets its camera view and its conditions");
  assert.equal(nextStep({}), "done");
});

test("which models meet next: two checkpoints of one training, then the better one and the working one", () => {
  const one = { id: "m1", run: "r1" }, two = { id: "m2", run: "r2" }, three = { id: "m3", run: "r2" }, four = { id: "m4", run: "r3" };
  const trial = (a, b, first = [4, 5], second = [4, 5], whole = true) => ({ models: [a, b], whole, counts: { [a]: first, [b]: second } });
  const next = (models, ...trials) => nextTrial(models, "m1", trials);
  assert.equal(next([one]), null, "there is only the working one");
  assert.deepEqual(next([two, one]), ["m2", "m1"]);
  assert.deepEqual(next([three, two, one]), ["m3", "m2"], "both come from one training");
  assert.deepEqual(next([four, two, one]), ["m4", "m1"], "they come from two trainings");
  assert.deepEqual(next([three, two, one], trial("m2", "m1")), ["m3", "m1"], "Model 2 has been tried already");
  assert.deepEqual(next([three, two, one], trial("m2", "m3", [5, 5], [3, 5])), ["m2", "m1"], "the better one");
  assert.deepEqual(next([three, two, one], trial("m2", "m3", [3, 5], [5, 5])), ["m3", "m1"]);
  assert.equal(next([three, two, one], trial("m2", "m1"), trial("m2", "m3", [5, 5], [3, 5])), null, "it has met the working one since");
  assert.equal(next([three, two, one], trial("m2", "m3", [1, 1], [0, 1], false)), null, "a trial that was ended early decides nothing");
  assert.equal(nextTrial([four, three, two, one], "m4", [trial("m2", "m3")]), null, "a newer model works already");
});
