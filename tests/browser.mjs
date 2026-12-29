// Drives a hidden Edge with a temporary profile over the DevTools protocol. No extra packages.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const EDGE = ["C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "C:/Program Files/Microsoft/Edge/Application/msedge.exe"].find(existsSync);
export const wait = (ms) => new Promise((r) => setTimeout(r, ms));

export async function openBrowser() {
  const profile = mkdtempSync(join(tmpdir(), "studio-ui-"));
  const child = spawn(EDGE, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run", "--no-default-browser-check", "--disable-extensions",
    "--disable-background-networking", "--disable-component-update", "--disable-sync", "--mute-audio", "--autoplay-policy=no-user-gesture-required",
    "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", "about:blank"], { stdio: "ignore" });
  const file = join(profile, "DevToolsActivePort");
  for (let i = 0; i < 100 && !(existsSync(file) && readFileSync(file, "utf8").includes("\n")); i++) await wait(100);
  const [port, path] = readFileSync(file, "utf8").trim().split("\n");
  const browser = await connect(`ws://127.0.0.1:${port}${path.trim()}`);
  return {
    async page(url, options) { const { targetId } = await browser.send("Target.createTarget", { url: "about:blank", newWindow: true }); return openPage(`ws://127.0.0.1:${port}/devtools/page/${targetId}`, url, options); },
    async close() {
      const gone = new Promise((r) => child.once("exit", r));
      await browser.send("Browser.close").catch(() => {});
      await Promise.race([gone, wait(5000)]);
      for (let i = 0; i < 10; i++) { try { rmSync(profile, { recursive: true, force: true }); break; } catch { await wait(300); } }
    },
  };
}

async function connect(url) {
  const socket = new WebSocket(url), waiting = new Map(), handlers = [];
  await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = () => fail(new Error(`no connection to ${url}`)); });
  let id = 0;
  socket.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id) { const w = waiting.get(d.id); waiting.delete(d.id); d.error ? w.fail(new Error(d.error.message)) : w.ok(d.result); } else handlers.forEach((h) => h(d.method, d.params));
  };
  socket.onclose = () => waiting.forEach((w) => w.ok({}));
  return { send: (method, params = {}) => new Promise((ok, fail) => { waiting.set(++id, { ok, fail }); socket.send(JSON.stringify({ id, method, params })); }), on: (h) => handlers.push(h) };
}

async function openPage(socketUrl, url, { width = 1440, height = 820, first = ".screen" } = {}) {
  const cdp = await connect(socketUrl), errors = [], outside = [];
  cdp.on((method, p) => {
    if (method === "Fetch.requestPaused") setTimeout(() => cdp.send("Fetch.continueRequest", { requestId: p.requestId }), page.lateBy);
    if (method === "Runtime.exceptionThrown") errors.push(p.exceptionDetails.exception?.description || p.exceptionDetails.text);
    if (method === "Runtime.consoleAPICalled" && p.type === "error") errors.push(p.args.map((a) => a.value ?? a.description).join(" "));
    if (method === "Log.entryAdded" && p.entry.level === "error") errors.push(`${p.entry.text} ${p.entry.url || ""}`);
    if (method === "Network.requestWillBeSent" && !/^(file|data|blob|about):/.test(p.request.url)) outside.push(p.request.url);
  });
  for (const domain of ["Runtime", "Log", "Page", "Network"]) await cdp.send(`${domain}.enable`);
  const page = {
    errors, outside, clicks: 0,
    resize: (w, h) => cdp.send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: false }),
    async run(expression) {
      const r = await cdp.send("Runtime.evaluate", { expression: `(async () => { ${expression} })()`, awaitPromise: true, returnByValue: true, userGesture: true });
      if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      return r.result.value;
    },
    async until(condition, what = condition, ms = 8000) {
      const end = Date.now() + ms;
      while (Date.now() < end) { if (await page.run(`return !!(${condition})`)) return; await wait(60); }
      const seen = await page.run("return document.body?.innerText.slice(0, 300)");
      throw new Error(`waited ${ms} ms for: ${what}\n${[...errors, seen].join("\n")}`);
    },
    // A click of the mouse, like by a person: scrolls to the element, and what lies above it gets the click.
    async click(element) {
      const at = await page.run(`const e = ${element}; e.scrollIntoView({ block: "nearest" }); const b = e.getBoundingClientRect(), x = b.x + b.width / 2, y = b.y + b.height / 2, top = document.elementFromPoint(x, y);
        return { x, y, above: e.contains(top) ? "" : top ? top.outerHTML.slice(0, 200) : "outside of the window" }`);
      if (at.above) throw new Error(`the mouse cannot reach ${element}: ${at.above}`);
      page.at = at;
      await page.press(1);
      page.clicks++;
    },
    async press(clickCount) { for (const type of ["mousePressed", "mouseReleased"]) await cdp.send("Input.dispatchMouseEvent", { type, x: page.at.x, y: page.at.y, button: "left", clickCount }); },
    // From now on this file comes late, as from a busy computer. window.connectedAt says how much of the page was there when it connected.
    async late(file, ms) {
      page.lateBy = ms;
      await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source: "window.WebSocket = class extends WebSocket { constructor(url) { super(url); window.connectedAt = document.readyState; } };" });
      await cdp.send("Fetch.enable", { patterns: [{ urlPattern: `*${file}*` }] });
    },
    // The second click of a double click: at the same place, whatever is there now.
    second: () => page.press(2),
    async key(key, code = key, text) {
      const virtual = { Escape: 27, Enter: 13, Pause: 19, " ": 32 }[key] || key.toUpperCase().charCodeAt(0);
      await cdp.send("Input.dispatchKeyEvent", { type: text ? "keyDown" : "rawKeyDown", key, code, text, windowsVirtualKeyCode: virtual });
      await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key, code, windowsVirtualKeyCode: virtual });
    },
    async shot(file) { const { data } = await cdp.send("Page.captureScreenshot", { format: "png" }); writeFileSync(file, Buffer.from(data, "base64")); },
    close: () => cdp.send("Page.close").catch(() => {}),
  };
  await page.resize(width, height);
  // --mute-audio does not reach the voices of Windows: they would speak from the loudspeakers in the middle of real work.
  await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source: "{ const speak = speechSynthesis.speak.bind(speechSynthesis); speechSynthesis.speak = (one) => { one.volume = window.LOUD || 0; speak(one); }; }" });
  await cdp.send("Page.navigate", { url });
  await page.until(`document.readyState === 'complete' && document.querySelector('${first}')`, "the first screen");
  return page;
}
