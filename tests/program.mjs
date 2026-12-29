// Starts the whole program in folders of its own and opens its window in a test browser.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { audit } from "./audit.mjs";
import { openBrowser, wait } from "./browser.mjs";

const PYTHON = process.env.STUDIO_PYTHON || "python";

export async function openProgram({ pretended = false, small = false, model = false, empty = false } = {}) {
  const folder = mkdtempSync(join(tmpdir(), "studio-window-")), browser = openBrowser();
  const it = {
    folder,
    async start() {
      const env = { ...process.env, PYTHONDONTWRITEBYTECODE: "1", ...(pretended && { PRETEND_ARM: folder }), ...((small || model) && { SMALL_MODEL: "1", OMP_NUM_THREADS: "4" }), ...(model && { TINY_MODEL: "1" }) };
      it.server = spawn(PYTHON, [fileURLToPath(new URL("serve.py", import.meta.url)), folder, ...(empty ? ["empty"] : [])], { stdio: ["ignore", "pipe", "ignore"], env });
      it.printed = "";
      it.server.stdout.on("data", (d) => { it.printed += d; });
      while (!it.printed.includes("\n")) await wait(20);
      it.url = it.printed.trim();
      it.browser = await browser;
      it.page = await it.browser.page(it.url);
      await it.page.until(empty ? "Link.program" : "Link.live && Link.program.arm_running", "the program is ready", 60000);
    },
    // Clicks the first button with this name. Like a person, it waits until the button can be pressed, and it cannot reach behind a dialog.
    async press(text) {
      const button = `[...(document.querySelector(".dialog") || document).querySelectorAll("button")].find((x) => x.textContent.trim().startsWith(${JSON.stringify(text)}) && !x.disabled)`;
      await it.page.until(button, `the button ${text}`, 3000);
      await it.page.click(button);
    },
    clean() {
      assert.deepEqual(it.page.errors, []);
      assert.deepEqual(it.page.outside.filter((u) => !/^(http|ws):\/\/127\.0\.0\.1:/.test(u)), []);
    },
    async close() {
      await it.browser?.close();
      it.server?.kill();
      await wait(1200);
      for (let i = 0; i < 20; i++) { try { rmSync(folder, { recursive: true, force: true }); break; } catch { await wait(400); } }      // the process of the arm leaves a little later
    },
  };
  await it.start();
  return it;
}

// Looks at the present view in both languages and three window sizes. A dialog keeps the language it was opened in, so it needs a way to open it again.
export const looksRight = (page, words = []) => async (name, open = "") => {
  for (const lang of ["ru", "en"]) {
    await page.run(`setLanguage("${lang}"); ${open}`);
    for (const [width, height] of [[1440, 820], [1280, 700], [1920, 1000]]) {
      await page.resize(width, height);
      await wait(120);
      await page.run("await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))");      // a busy computer lays the page out later
      assert.deepEqual(await page.run(`return (${audit})(${JSON.stringify(["logs", "arm", "log", "A1", "B2", "C3", ...words])})`), [], `${name}, ${lang}, ${width}x${height}`);
    }
  }
  await page.resize(1440, 820);
};

export async function startVirtual(page) {
  await page.run("await tell('use', { arm: 'virtual' })");
  await page.until("Link.live.arm === 'virtual' && Link.live.simulation && Link.live.episodes === 2 && Link.live.gripper && !Link.live.problems.length", "the virtual arm is ready", 25000);
}
