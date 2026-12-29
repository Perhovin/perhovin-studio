// Recording by voice on the screen Record. The motors and the cameras are pretended, the speech comes from sound files.
// Run: node --test tests/byvoice.test.mjs
import assert from "node:assert/strict";
import { copyFileSync, existsSync, readdirSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { wait } from "./browser.mjs";
import { looksRight, openProgram } from "./program.mjs";

if (!existsSync(new URL("speech", import.meta.url))) { console.log("skipped: needs the spoken commands, see README.md"); process.exit(0); }
let program, page, press, clean, looks, first;
const text = (place = ".body") => page.run(`return document.querySelector(${JSON.stringify(place)}).innerText`);
const place = (from, to) => { renameSync(`${from}.part`, to || from); };
const play = (name, lang) => { const file = join(program.folder, "sounds", `${Date.now()}`); copyFileSync(fileURLToPath(new URL(`speech/${lang}/${name}-1.wav`, import.meta.url)), `${file}.part`); place(file, `${file}.wav`); };
const spoken = async () => { while (readdirSync(join(program.folder, "sounds")).length) await wait(50); };
const key = (type) => page.run(`document.body.dispatchEvent(new KeyboardEvent("${type}", { code: "KeyV", bubbles: true }))`);
const records = async (second = 1) => page.until(`Link.live.recording?.second > ${second}`, "it records", 10000);
const checks = () => page.until(`!Link.live.recording && S.review && S.review !== ${JSON.stringify(first || null)} && Link.program.records[S.review]`, "the check", 15000);
const away = "go('home'); S.cell = null; S.review = null;";      // as after a start of the program

before(async () => {
  program = await openProgram({ pretended: true });
  ({ page, press, clean } = program);
  looks = looksRight(page, ["save", "record", "again", "start", "finish", "recording", "act", "leader"]);
  await page.until("Link.live.arm === 'real' && ['leader', 'follower'].every((r) => Link.live.arms[r].state === 'ok') && ['front', 'gripper'].every((r) => Link.live.cameras[r].rate > 25)", "everything is found", 30000);
  await page.run("go('record')");
  await press("Turn the motors on");
  await press("Ready, turn the motors on");
  const hands = join(program.folder, "hands.json");
  writeFileSync(`${hands}.part`, JSON.stringify({ leader: "wave" }));
  place(hands);
  await press("Follow the leader");
  await page.until("Link.live.leader?.seconds >= 1 && canStart()", "it repeats", 20000);
});
after(() => program?.close());

test("the button turns the voice on and says what to say", async () => {
  await page.run("await tell('voice_set', { language: 'en' })");      // otherwise it changes with the language of the window
  assert.equal(await page.run("return Link.program.settings.voice.on"), false);
  await looks("both buttons");
  await press("Start by voice");
  await page.until("Link.program.settings.voice.on && Link.voice.watching", "it listens", 20000);
  assert.match(await text(), /Say “start recording”, and at the end “finish recording”[\s\S]*Listening, without the key\./);
  await looks("it listens for the start");
  clean();
});

const said = () => page.run("return Aloud.last");
const quiet = () => page.until("Aloud.waiting === 0", "it has spoken", 20000);

test("nothing but recording is done without the key", async () => {
  for (const name of ["talk", "model", "rest", "finish"]) play(name, "en"), await spoken();
  await wait(2500);
  assert.deepEqual(await page.run("return [Link.live.recording, Link.live.source, S.page, S.dialog]"), [null, "leader", "record", null]);
  clean();
});

test("an episode by voice comes into the table when it is kept", async () => {
  await page.run(away);
  await quiet();
  play("record", "en");
  await records();
  assert.equal(await page.run("return S.page"), "record", "also from another screen");
  assert.equal(await said(), "Recording started.");
  await looks("it listens for the end");
  await quiet();
  play("finish", "en");
  await checks();
  first = await page.run("return S.review");
  assert.deepEqual(await page.run("const { label, facts, kept, virtual } = Link.program.records[S.review]; return [label, facts.ended, kept, virtual]"), ["cap_right", "you", false, false]);
  await page.until("Aloud.last === 'Recording finished. Save recording, or record again?'", "the question", 5000);
  assert.equal(await said(), "Recording finished. Save recording, or record again?");
  await looks("the check while it listens");
  await quiet();
  play("record", "en");
  await records();
  await quiet();
  play("finish", "en");
  await checks();
  assert.equal(await page.run("return recordedCount('cap_right')"), 0);
  await press("Keep");
  await page.until("!S.review && recordedCount('cap_right') === 1", "kept and counted", 5000);
  assert.match(await text(".body"), /not decided yet:\s+1 episode/, "the first one still waits");
  assert.match(await text("[data-cell=cap_right]"), /\n1 of 10/);
  clean();
});

test("the question is answered by voice: again, then save", async () => {
  first = null;
  const count = await page.run("return recordedCount('cap_right')");
  await quiet();
  play("record", "en");
  await records();
  await quiet();
  play("finish", "en");
  await checks();
  await page.until("Aloud.last === 'Recording finished. Save recording, or record again?'", "the question", 5000);      // it begins a moment after the check is there
  await quiet();
  play("again", "en");
  await page.until("!S.review && Aloud.last.startsWith('Deleted')", "thrown away", 10000);
  assert.equal(await page.run("return recordedCount('cap_right')"), count);
  assert.equal(await said(), "Deleted.");
  await quiet();
  play("record", "en");
  await records();
  await quiet();
  await page.run("document.querySelector('.stop').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))");
  await checks();
  await page.until("Aloud.last === 'Recording finished. Save recording, or record again?'", "the question after STOP", 5000);
  await quiet();
  await page.until("Link.voice.watching && !Link.live.source", "it listens although the arm stands", 5000);
  await looks("a question while the arm stands");
  await quiet();
  play("keep", "en");
  await page.until("!S.review && Aloud.last.startsWith('Saved')", "saved", 10000);
  assert.equal(await said(), "Saved.");
  await quiet();
  await page.until("!Link.voice.watching", "the microphone is closed", 5000);
  await press("Continue");
  await page.until("!Link.live.stopped", "goes on");
  await press("Follow the leader");
  await page.until("Link.live.leader?.seconds >= 1 && canStart()", "it repeats again", 20000);
  clean();
});

test("in Russian too, and the space bar works beside it", async () => {
  await page.run("await tell('voice_set', { language: 'ru' })");
  await page.until("Link.voice.ready && Link.voice.watching", "it listens in Russian", 20000);
  await quiet();
  play("record", "ru");
  await records();
  await page.run("document.body.dispatchEvent(new KeyboardEvent('keydown', { code: 'Space', bubbles: true }))");
  first = null;
  await checks();
  await page.run("S.review = null; update()");
  await quiet();
  play("record", "ru");
  await records();
  await quiet();
  play("finish", "ru");
  await checks();
  await page.run("S.review = null; update(); await tell('voice_set', { language: 'en' })");
  await page.until("Link.voice.ready && Link.voice.watching", "English again", 20000);
  clean();
});

test("without the button only the key counts, also before the screen Record was ever open", async () => {
  await press("Do not listen");
  await page.until("!Link.voice.free", "off");
  play("record", "en");
  await spoken();
  await wait(2500);
  assert.equal(await page.run("return Link.live.recording"), null);
  await page.run(away);
  await key("keydown");
  await page.until("Link.level && Link.level.on", "the microphone is open", 5000);
  play("record", "en");
  await spoken();
  await wait(1500);
  await key("keyup");
  await records();
  await page.run("Rec.finish()");
  await checks();
  clean();
});
