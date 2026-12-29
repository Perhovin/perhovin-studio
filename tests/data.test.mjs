// From recorded episodes to a new version in the real window, with the virtual arm.
// Run: node --test tests/data.test.mjs
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { wait } from "./browser.mjs";
import { looksRight, openProgram, startVirtual } from "./program.mjs";

let program, page, press, clean, looks;
const step = (n) => page.run(`update({ dataStep: ${n}, toast: null })`);

before(async () => {
  program = await openProgram();
  ({ page, press, clean } = program);
  looks = looksRight(page, ["import", "json", "meta", "info"]);
  await startVirtual(page);
});
after(() => program?.close());

test("one virtual episode is recorded and kept", async () => {
  await page.run("await tell('power', { on: true })");
  await page.until("canStart()", "power");
  await page.run("await tell('follow')");
  await page.until("Link.live.leader && Link.live.leader.seconds !== null && canStart()", "follows", 20000);
  await page.run("S.cell = 'tilted'; await Rec.start()");
  await page.until("Link.live.recording && Link.live.recording.second > 2", "recording", 15000);
  await page.run("Rec.finish()");
  await page.until("S.review", "saved", 15000);
  await page.run("await Rec.keep()");
});

test("the recordings are looked through and a virtual episode comes only after a question", async () => {
  await page.run("go('data')");
  await page.until("document.querySelector('.eplist .on') && document.querySelector('.lanes')", "the episodes", 40000);
  assert.equal(await page.run("return document.querySelectorAll('.eplist button').length"), 2);
  assert.equal(await page.run("return document.querySelector('[data-count=missed]').textContent"), "not visible");
  await looks("cleaning");
  await press("Add…");
  await looks("a question about the virtual arm", "update({ dialog: null }); await new Promise((r) => setTimeout(r, 50)); document.querySelector('.note.row .btn').click()");
  assert.equal(await page.run("return draftOf().episodes.length"), 2);
  await press("Add them");
  await page.until("draftOf().episodes.length === 3", "added", 8000);
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; })");
  await looks("cleaning, all settings");
  clean();
});

test("a cut by the handle, by a key, by a click and back", async () => {
  await page.run(`const h = document.querySelector('[data-side=end]'), o = document.querySelector('.over').getBoundingClientRect(), at = (part) => ({ bubbles: true, clientX: o.left + o.width * part, clientY: o.top + 5 });
    h.dispatchEvent(new PointerEvent('pointerdown', at(1))); window.dispatchEvent(new PointerEvent('pointermove', at(.8))); window.dispatchEvent(new PointerEvent('pointerup', at(.8)));`);
  await page.until("Math.abs(draftOf().episodes[0].end - 18) <= 1", "a fifth of 90 frames is cut", 5000);
  await page.run("document.querySelector('[data-side=end]').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))");
  await page.until("Math.abs(draftOf().episodes[0].end - 15) <= 1", "three frames back", 5000);
  await press("Return the whole length");
  await page.until("draftOf().episodes[0].end === 0", "the whole length", 5000);
  await page.run("changeDraft([[0, { start: 5, end: 10 }]], 'cut')");
  await press("Undo");
  await page.until("draftOf().episodes[0].end === 0 && draftOf().episodes[0].start === 0", "undone", 5000);
  await press("Exclude the episode");
  await page.until("!draftOf().episodes[0].use", "excluded", 5000);
  await press("Take it back");
  await page.until("draftOf().episodes[0].use", "back", 5000);
  await page.run("changeDraft([[0, { start: 5, end: 10 }]])");
  clean();
});

test("the arrow keys go to the next episode, but not while a number is changed", async () => {
  const arrow = (key, at = "document.body") => page.run(`${at}.dispatchEvent(new KeyboardEvent("keydown", { key: "${key}", bubbles: true, cancelable: true })); return S.number`);
  assert.equal(await page.run("return draftOf().episodes.length"), 3);
  assert.deepEqual([await arrow("ArrowDown"), await arrow("ArrowDown"), await arrow("ArrowDown")], [1, 2, 2]);
  assert.equal(await arrow("ArrowUp", "document.querySelector('.body input[type=number]')"), 2);
  assert.deepEqual([await arrow("ArrowUp"), await arrow("ArrowUp"), await arrow("ArrowUp")], [1, 0, 0]);
  await page.until("document.querySelector('.lanes')", "the first episode again", 8000);
  await press("Next: coverage");
  await page.second();
  await wait(200);
  assert.equal(await page.run("return S.dataStep"), 2, "a double click goes one step, not two");
  clean();
});

test("a condition that does not fit to the picture is corrected with one press", async () => {
  await step(2);
  const other = "Link.data.looked['datasets/1.0'][0].cap = [393, 440]; update();", first = "return draftOf().episodes[0].label";
  await page.run(other);
  assert.match(await page.run("return document.querySelector('.note.warn').innerText"), /The object lies nearer to the place of another condition: 1 episode/);
  await looks("a condition that does not fit", other);
  await press("Correct");
  await page.until("draftOf().episodes[0].label === 'cap_right'", "corrected", 5000);
  await press("Undo");
  await page.until("draftOf().episodes[0].label === 'usual'", "as before", 5000);
  await page.until("!document.querySelector('.note.warn')", "the program sends what the picture itself shows: the cap on the left", 5000);
  assert.equal(await page.run(first), "usual");
  clean();
});

test("coverage, split and normalization", async () => {
  await step(2);
  await looks("coverage");
  const cell = (id) => page.run(`return document.querySelector("[data-cell=${id}]").innerText.replace(/\\s+/g, " ")`), said = () => page.run("return document.querySelector('.body').innerText.replace(/\\s+/g, ' ')");
  assert.match(await cell("tilted"), / 1 of 10 in progress$/);
  assert.match(await said(), /1 of 40 planned.*Fewer than planned:.* cap on the left, tilted, usual place \(1 of 10\)/, "a plan with one episode is not covered");
  const wanted = await page.run("return Link.program.settings.plan.wanted");
  await page.run("await tell('plan_change', { plan: { wanted: [] } })");
  await page.until("document.querySelector('.body').innerText.includes('Everything in your plan is recorded')", "nothing is missing", 5000);
  assert.match(await cell("tilted"), / 1 not planned$/, "one episode is not enough");
  await page.run(`await tell('plan_change', { plan: { wanted: ${JSON.stringify(wanted)} } })`);
  await page.until("document.querySelector('.body').innerText.includes('Fewer than planned')", "the plan is back", 5000);
  await step(3);
  await looks("split");
  await page.run("document.querySelector('[aria-label=\"Episode 1\"]').click()");
  await page.until("draftOf().episodes[1].validation", "for validation", 5000);
  await step(4);
  await page.until("document.querySelector('.record table')", "the numbers", 20000);
  await looks("normalization");
  clean();
});

test("augmentation shows before and after, then the version is built, chosen and thrown away", async () => {
  await step(5);
  await page.until("document.querySelectorAll('.photo img').length === 6", "examples", 45000);
  await page.run("Augment.set({ on: true, brightness: 30 })");
  await looks("augmentation");
  await press("Save as a new version");
  await page.until("Link.data.building", "is being built", 8000);
  await looks("a build");
  await page.until("S.dataStep === 6 && Link.program.records['datasets/2.0']", "the new version", 60000);
  const { facts, recipe } = await page.run("return Link.program.records['datasets/2.0']");
  assert.deepEqual([facts.episodes, facts.training, facts.validation, facts.virtual], [3, 2, 1, 1]);
  assert.deepEqual([recipe.augmentation.on, recipe.augmentation.brightness, recipe.episodes[0].start], [true, 30, 5]);
  await looks("versions");
  const labels = () => page.run("return recipeOf('datasets/2.0').map((one) => one.label)"), was = await labels(), take = recipe.episodes.findIndex((one) => one.source.startsWith("takes/"));
  await page.run(`await tell("take_label", { take: "${recipe.episodes[take].source}", label: "right_new" })`);
  await page.until("recipeOf('datasets/2.0').some((one) => one.label === 'right_new')", "a correction counts for the version too", 5000);
  await page.run(`await tell("take_label", { take: "${recipe.episodes[take].source}", label: "${was[take]}" })`);
  await page.until(`recipeOf('datasets/2.0').every((one) => one.label !== 'right_new')`, "and back", 5000);
  await press("Use 2.0 for training");
  await page.until("Link.program.settings.dataset === 'datasets/2.0'", "chosen", 5000);
  await press("To the trash");
  await press("Move to the trash");
  const away = () => page.until("!Link.program.records['datasets/2.0'] && Link.program.settings.dataset === 'datasets/1.0'", "in the trash", 8000);
  await away();
  await press("Undo");
  await page.until("Link.program.records['datasets/2.0'] && Link.program.settings.dataset === 'datasets/2.0'", "back and chosen again", 8000);
  await press("To the trash");
  await press("Move to the trash");
  await away();
  assert.deepEqual(await page.run("return [draftOf().from, draftOf().episodes.length, draftOf().episodes[0].start]"), ["datasets/1.0", 3, 5], "the work on the next version is still there");
  clean();
});

test("a dataset from outside is checked before it is copied", async () => {
  await step(1);
  await page.run("askDataset(); Outside.folder = 'C:/Windows'");
  await press("Check the folder");
  await page.until("document.querySelector('.dialog .note.bad')", "refused", 15000);
  await looks("a folder without a dataset", "showDataset()");
  const trash = join(program.folder, "data/trash"), version = join(trash, readdirSync(trash).find((name) => name.startsWith("datasets-")));      // the version that was thrown away is a complete dataset
  await page.run(`Outside.folder = ${JSON.stringify(version)}`);
  await press("Check the folder");
  await page.until("document.querySelector('.dialog table')", "the ranges", 15000);
  await looks("the ranges of the angles", "showDataset()");
  await press("The units are the same");
  await page.until("Link.program.records['datasets/import-1'] && draftOf().episodes.length === 6", "copied and added", 30000);
  await page.until("document.querySelectorAll('.eplist button').length === 6", "both datasets", 30000);
  await looks("two datasets together");
  clean();
});
