// Runs inside the page and returns a list of what is wrong with the current view.
export function audit(words = []) {
  const bad = [], ru = S.lang === "ru", all = (q, root = document) => [...root.querySelectorAll(q)];
  const box = (e) => e.getBoundingClientRect(), seen = (e) => { const r = box(e); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== "hidden"; };
  const inside = (e) => { const r = box(e); return r.top >= -1 && r.left >= -1 && r.right <= innerWidth + 1 && r.bottom <= innerHeight + 1; };
  const say = (e) => (e.innerText || e.value || e.className || e.tagName).toString().trim().replace(/\s+/g, " ").slice(0, 60);
  const stop = document.querySelector(".stop"), s = stop && box(stop), top = stop && document.elementFromPoint(s.left + s.width / 2, s.top + s.height / 2);
  if (stop ? !inside(stop) || !stop.contains(top) : Link.program.arm_running) bad.push("STOP is hidden or covered");      // without a project no process holds the arm
  for (const e of all(".dock .cam, .dock .state, .dock .which, .dock .btn, .bar, .nav .lang")) if (!inside(e)) bad.push(`needs scrolling: ${e.className} ${say(e)}`);
  const root = document.querySelector(".dialog") || document.querySelector(".screen"), mains = all(".btn.primary", root).filter(seen);
  if (mains.length > 1) bad.push(`${mains.length} main buttons`);
  const body = document.querySelector(".body");
  if (body.scrollWidth > body.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth) bad.push("the page scrolls sideways");
  for (const e of all(".card, .note, .trouble")) if (e.scrollHeight > e.clientHeight + 3) bad.push(`cut in height: ${say(e)}`);
  for (const card of all(".card, .dialog, .explain, .bar, .menu-pop")) { const r = box(card); for (const e of all("*", card)) { if (e.closest("svg, video, .range")) continue; const b = box(e); if (b.width && b.right > r.right + 1) { bad.push(`sticks out of its card: ${say(e)}`); break; } } }
  for (const e of all("button, input[type=text]:not(.mono), select, .tag, .stat .v, kbd, th, h1, h2")) if (seen(e) && e.scrollWidth > e.clientWidth + 2) bad.push(`cut text: ${say(e)}`);
  for (const e of all("input, select")) if (!e.labels?.length && !e.getAttribute("aria-label") && !e.title) bad.push(`no label: ${e.outerHTML.slice(0, 80)}`);
  for (const e of all("button")) if (!e.textContent.trim() && !e.getAttribute("aria-label")) bad.push(`button without a name: ${e.outerHTML.slice(0, 80)}`);

  for (const e of all("button:disabled", document.querySelector(".frame"))) if (seen(e) && !e.closest(".cover") && !e.title && !(e.closest(".bar") && e.classList.contains("primary") && document.querySelector(".bar .hint").innerText.trim())) bad.push(`switched off without a reason: ${say(e)}`);

  const known = /^(front|gripper|leader|follower|act|batch|learning|rate|seed|loss|training|validation|lerobot|hugging|face|github|git|windows|winerror|last|sensecraft|robotics|usb|com\d+|esc|enter|mujoco|diffusion|smolvla|perhovin|studio|perhovinprojects|english|sim|to|real|gap|rollback|action|chunk|data|leakage|overfitting|resnet\d*|shoulder|pan|lift|elbow|flex|wrist|roll|p99|\d*e|x|y|z|v|r|c|e|p|perhovindata|model|safetensors|json|config|readme|md|train|policy|pre|postprocessor|preprocessor|step|un|normalizer|processor|unnormalizer|id|on)$/i;
  const rgb = (c) => { const m = c.match(/[\d.]+/g).map(Number); return { c: m.slice(0, 3), a: m[3] ?? 1 }; };
  const light = (c) => { const [r, g, b] = c.map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * g + .0722 * b; };
  const walk = document.createTreeWalker(document.getElementById("app"), NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const text = n.data.trim(), e = n.parentElement;
    if (!text || !seen(e) || e.closest("details:not([open]) > :not(summary)")) continue;
    if (/undefined|NaN|null|\[object|Infinity|function|=>/.test(text)) bad.push(`broken text: ${text.slice(0, 80)}`);
    if (text !== "Язык · Language" && !e.closest("[translate=no], .mono, .which-language, .lang, .seg, input, option")) {
      if (ru) { const left = (text.match(/[A-Za-z][A-Za-z\d]*/g) || []).filter((w) => !known.test(w) && !words.includes(w)); if (left.length && !/^(mm|°)$/.test(text)) bad.push(`English left: ${left.slice(0, 4).join(" ")} in "${text.slice(0, 60)}"`); }
      else if (/[А-Яа-яЁё]/.test(text)) bad.push(`Russian left: ${text.slice(0, 60)}`);
    }
    const st = getComputedStyle(e), size = parseFloat(st.fontSize);
    if (size < 13) bad.push(`text is ${size}px: ${text.slice(0, 40)}`);
    if (e.closest("svg, video, :disabled, .cam, option")) continue;
    let back = e; while (back && rgb(getComputedStyle(back).backgroundColor).a < .9) back = back.parentElement;
    const [a, b] = [light(rgb(st.color).c), light(back ? rgb(getComputedStyle(back).backgroundColor).c : [255, 255, 255])], ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    if (ratio < (size >= 24 || (size >= 18.6 && st.fontWeight >= 700) ? 3 : 4.5)) bad.push(`weak contrast ${ratio.toFixed(1)}: ${text.slice(0, 40)}`);
  }
  return [...new Set(bad)];
}
