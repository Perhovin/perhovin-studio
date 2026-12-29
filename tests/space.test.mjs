// Coordinates and simulation in the real window, with the virtual arm.
// Run: node --test tests/space.test.mjs
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { wait } from "./browser.mjs";
import { looksRight, openProgram, startVirtual } from "./program.mjs";

let program, page, press, clean, looks;
const type = (id, value) => page.run(`const e = document.getElementById("${id}"); e.value = "${value}"; e.dispatchEvent(new Event("change", { bubbles: true }))`);

before(async () => {
  program = await openProgram();
  ({ page, press, clean } = program);
  looks = looksRight(page, ["sim", "real", "gap"]);
  await startVirtual(page);
});
after(() => program?.close());

test("a point: the way, a refusal, the movement, a saved point", async () => {
  await page.run("go('coordinates')");
  await page.until("S.plan && S.plan.plan", "a way above the tube", 10000);
  assert.equal(await page.run("return Link.live.source"), null, "looking for a way must not move the arm");
  await looks("coordinates");
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; })");
  await looks("coordinates, all settings");
  await page.run("update({ explain: true })");
  await looks("explanation of coordinates");
  await page.run("update({ explain: false })");

  await type("axis-x", 420);
  await page.until("S.plan && S.plan.no", "refused", 8000);
  await page.until("document.querySelector('.note.bad')", "says why");
  await looks("a point out of reach");
  await press("Turn the motors on");
  await page.until("Link.live.power", "power");
  assert.ok(await page.run("return [...document.querySelectorAll('.bar .primary')].at(-1).disabled"), "the arm must not go to a point that was refused");

  await press("Above the object");
  await page.until("S.plan && S.plan.plan", "a way", 8000);
  await page.run("await tell('speed', { value: 90 })");
  await press("Go to the point");
  await page.until("Link.live.source === 'point'", "goes");
  await page.until("!Link.live.source", "arrived", 20000);
  assert.ok(await page.run("return AXES.every((k) => Math.abs(toPerson(Link.live.gripper)[k] - S.point[k]) < 1.5)"), "missed the point");

  await page.until("S.plan && S.plan.plan", "a way from here", 8000);
  const x = await page.run("return S.point.x");
  await page.run("document.querySelector('.axis button:last-child').click()");
  await wait(600);
  assert.equal(await page.run("return Link.live.source"), null, "the buttons move the arm only when it is switched on");
  assert.equal(await page.run("return S.point.x"), Math.round((x + 10) * 10) / 10);
  await page.run("update({ atOnce: true })");
  await page.run("document.querySelector('.axis button:last-child').click()");
  await page.until("Link.live.source === 'point'", "goes at once", 5000);
  await page.until("!Link.live.source", "arrived", 20000);
  await page.run("update({ atOnce: false })");

  await page.until("S.plan && S.plan.plan", "a way", 8000);
  await press("Save the point");
  await page.run("const e = document.querySelector('.dialog input'); e.value = 'A1'; e.dispatchEvent(new Event('input', { bubbles: true }))");
  await press("Save");
  await page.until("savedPoints().length === 1", "saved");
  await looks("a saved point");
  clean();
});

test("the ruler is only a rehearsal with the virtual arm", async () => {
  await press("Choose");
  await page.until("S.plan && S.plan.plan", "a way", 8000);
  await press("Go to the point");
  await page.until("Link.live.source", "goes"); await page.until("!Link.live.source", "arrived", 20000);
  await press("Write down");
  await page.run("for (const [i, v] of [83, 4, 5].entries()) { const e = document.querySelectorAll('.tight input[type=number]')[i]; e.value = v; e.dispatchEvent(new Event('input', { bubbles: true })); await new Promise((r) => setTimeout(r, 60)); }");
  await looks("writing down");
  await page.run("[...document.querySelectorAll('.tight button')].find((b) => b.textContent === 'Save').click()");
  await page.until("Object.values(Link.program.library.rulers).length === 1", "kept");
  const kept = await page.run("return Object.values(Link.program.library.rulers)[0]");
  assert.deepEqual([kept.points[0].mm, kept.virtual], [5, true]);
  assert.ok(await page.run("return document.body.innerText.includes('say nothing about the real one')"));
  await looks("one measured place");
  clean();
});

test("the zero is moved under the gripper and back, the point stays where it is", async () => {
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; })");
  const before = await page.run("return toArm(S.point)");
  await press("Put the zero under the gripper");
  await page.until("Math.abs(toPerson(Link.live.gripper).x) < 1 && Math.abs(toPerson(Link.live.gripper).y) < 1", "the numbers count from the gripper");
  const same = () => page.until(`AXES.every((k) => Math.abs(toArm(S.point)[k] - (${JSON.stringify(before)})[k]) < 0.2)`, "the point has not moved");
  await same();
  await page.until("S.plan && S.plan.plan", "a way", 8000);
  await press("Zero at the arm");
  await page.until("Math.abs(placeNow().origin[0] - Link.program.table.start.place.origin[0]) < 0.01", "back");
  await same();
  clean();
});

test("the simulation: pictures, an episode, a scene", async () => {
  await page.run("go('simulation')");
  await page.until("[...document.querySelectorAll('.stage canvas')].length === 3", "three pictures");
  await looks("simulation");
  await page.run("document.querySelectorAll('details').forEach((d) => { d.open = true; })");
  await looks("simulation, all settings");
  for (const way of ["Movement", "Leader", "Sliders", "Coordinates"]) {
    await page.run(`[...document.querySelectorAll('.body .seg button')].find((b) => b.textContent === '${way}').click()`);
    await looks(`simulation, ${way}`);
  }
  await page.run("[...document.querySelectorAll('.body .seg button')].find((b) => b.textContent === 'Episode').click(); update({ episode: 1, simulated: null })");
  await press("Repeat the episode");
  await page.until("Link.live.episode", "repeats", 20000);
  assert.ok(await page.run("return [...document.querySelectorAll('.stage span')].some((s) => s.textContent.startsWith('recorded'))"), "the recorded picture is named");
  await page.until("S.simulated", "compared", 20000);
  await looks("a compared episode");

  await press("Change");
  await looks("one thing");
  await page.run("const e = [...document.querySelectorAll('.thing-form .setting')].find((s) => s.textContent.includes('Forward from the arm')).querySelector('input[type=number]'); e.value = 150; e.dispatchEvent(new Event('change', { bubbles: true }))");
  await page.until("Link.program.settings.scene.things[0].x === 150 && Math.abs(Link.live.simulation.places.tube[0] - 150) < 8", "the tube was moved", 5000);
  await press("Save this scene");
  await page.run("const e = document.querySelector('.dialog input'); e.value = 'B2'; e.dispatchEvent(new Event('input', { bubbles: true }))");
  await press("Save");
  await page.until("Object.keys(Link.program.library.scenes).length === 1", "saved");
  await press("The scene of the beginning");
  await page.until("Link.program.settings.scene.things[0].x === 223", "back");
  await press("B2");
  await page.until("Link.program.settings.scene.things[0].x === 150", "the saved one again");
  await looks("a saved scene");
  await page.run("await tell('power', { on: false })");
  clean();
});

test("every reason why a point is refused is complete in both languages", async () => {
  const left = await page.run(`const params = { mm: 12, reach: 310, side: "ahead", joint: "elbow_flex", needs: 104, limit: 97, low: -120, high: 90, thing: "box", tilts: [-70, -20], step: 2 }, found = [];
    for (const lang of ["en", "ru"]) { S.lang = lang; for (const code of Object.keys(Link.texts.ways)) { const text = refusedText({ refused: "way_not_free", params: { why: { code, params } } }); if (/[{}]|undefined/.test(text) || text.length < 40) found.push(lang + " " + code + " " + text); } } S.lang = "en"; return found;`);
  assert.deepEqual(left, []);
});
