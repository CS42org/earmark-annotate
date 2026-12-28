// Clicks, drags, types and presses keys at random on every page, as a cat on the keyboard would.
// A run can be repeated with its number:  node tools/e2e/random.mjs 7    (SECONDS=40 sets how long each window goes on)
// With "bad" after the number, one request in eight fails, answers nonsense or takes long, as on a bad connection.
import { run } from "./run.mjs";

const seed = Number(process.argv[2]) || 1, seconds = Number(process.env.SECONDS) || 40, bad = process.argv[3] === "bad";
const KEYS = "a b c d e f g h i j k l m n o p q r s t u v w x y z 0 1 2 3 9 [ ] , . ? / Enter Escape Tab Space Delete Backspace ArrowLeft ArrowRight ArrowUp ArrowDown Home End PageDown Shift+ArrowRight Alt+ArrowUp Shift+Space Shift+Tab Control+z Control+Shift+Z Control+d Control+k Control+a Control+Enter Alt+ArrowDown".split(" ");
const JUNK = ["", " ", "0", "-1", "1e400", "abc", "0:01.5", "99999999999", "Fox", "🦉🦉", "é".repeat(300), "<img src=x onerror=alert(1)>", "'; DROP TABLE items; --", "../../..", "عربي", "\u202Eabc", "\ud83e", "null", "%00", "a\nb\nc"];

await run(`random-${seed}${bad ? "-bad" : ""}`, async (t) => {
  await t.setup(); const own = t.page;
  for (const [n, r] of [["Omar", "reviewer"], ["Lina", "annotator"]]) await t.api(own, "/people", { name: n, role: r, password: n.toLowerCase() + "-test-1" });
  const make = async () => { const a = (await t.api(own, "/sample", { kind: "image" })).id, b = (await t.api(own, "/sample", { kind: "voice" })).id, c = (await t.api(own, "/sample", { kind: "voice", voice_type: "health" })).id; const files = {}; for (const p of [a, b, c]) files[p] = await t.api(own, `/projects/${p}/order`); return { a, b, c, files }; };
  const w = await make(), done = []; let blank = 0;
  for (const p of [w.a, w.b, w.c]) await t.api(own, `/projects/${p}`, { review: true }, "PATCH");
  const work = (p) => w.files[p].map((i) => `/p/${p}/f/${i}`), pages = (p) => [`/p/${p}`, `/p/${p}/team`, `/p/${p}/augment`, `/p/${p}/review`, `/p/${p}/ai`];
  const windows = [
    ["pictures", "Sara", work(w.a)], ["recordings", "Sara", [...work(w.b), ...work(w.c)]], ["pages", "Sara", [...pages(w.a), ...pages(w.b), "/", "/people", "/new/image", "/new/voice", "/tools", "/shortcuts", "/smart", "/ai"]],
    ["reviewer", "Omar", [...pages(w.a), ...pages(w.c), ...work(w.a), ...work(w.b)]], ["annotator", "Lina", ["/", `/p/${w.a}`, `/p/${w.b}`, ...work(w.a), ...work(w.c)]], ["phone", "Sara", [...work(w.a), ...work(w.b), `/p/${w.a}`, "/", "/new/image", `/p/${w.c}/review`]],
  ];
  const until = Date.now() + seconds * 1000;
  await Promise.all(windows.map(async ([name, who, urls], k) => {
    let s = (seed * 7919 + k * 104729) >>> 0; const rnd = () => { s = (s + 0x6d2b79f5) >>> 0; let x = Math.imul(s ^ (s >>> 15), 1 | s); x = (x + Math.imul(x ^ (x >>> 7), 61 | x)) ^ x; return ((x ^ (x >>> 14)) >>> 0) / 4294967296; }, any = (l) => l[Math.floor(rnd() * l.length)];
    const size = name === "phone" ? { width: 390, height: 780 } : { width: 1360, height: 820 }, p = await t.open({ viewport: size }), log = [], pw = who.toLowerCase() + "-test-1";
    p.setDefaultTimeout(700); p.on("dialog", (d) => d.accept().catch(() => {})); p.on("pageerror", () => console.log(`  ${name}: ${log.slice(-12).join(" | ")}`));
    // nothing may leave this computer: no downloads of models and no calls to the services
    for (const u of ["**/api/smart/models/**", "**/api/ai/**"]) await p.route(u, (r) => (r.request().method() === "GET" ? r.continue() : r.fulfill({ status: 409, contentType: "application/json", body: '{"detail":"Not in this test."}' })));
    await p.route("**/api/me/password", (r) => r.fulfill({ status: 422, contentType: "application/json", body: '{"detail":"Not in this test."}' })); await p.route("**/api/people/*", (r) => (r.request().method() === "GET" ? r.continue() : r.fulfill({ status: 409, contentType: "application/json", body: '{"detail":"Not in this test."}' }))); await p.route(/\/api\/projects\/\d+\/delete$/, (r) => r.fulfill({ status: 409, contentType: "application/json", body: '{"detail":"Not in this test."}' }));
    p.setDefaultTimeout(5000); await t.signin(p, who, pw); p.setDefaultTimeout(700); let n = 0;
    if (bad) await p.route("**/api/**", async (r) => {
      const x = rnd(), html = { contentType: "text/html", body: "<html><body>Bad gateway</body></html>" };
      if (x > 0.125 || Date.now() > until) return r.fallback(); if (x < 0.03) return r.abort("connectionreset"); if (x < 0.05) return r.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"The database is busy or not answering. Try again in a moment."}' });
      if (x < 0.07) return r.fulfill({ status: 503, ...html }); if (x < 0.08) return r.fulfill({ status: 200, ...html }); if (x < 0.09) return r.fulfill({ status: 404, contentType: "application/json", body: '{"detail":"This does not exist, or it was removed."}' }); if (x < 0.095) return r.fulfill({ status: 422, contentType: "application/json", body: "{}" });
      await new Promise((ok) => setTimeout(ok, 1500)); return r.fallback().catch(() => {});
    });
    const act = async () => {
      const r = rnd(), x = Math.round(rnd() * size.width), y = Math.round(rnd() * size.height);
      if (r < 0.06) { const u = any(urls); log.push("go " + u); await p.goto(u, { timeout: 5000 }); await p.waitForTimeout(150); }
      else if (r < 0.34) { const l = p.locator("button:visible, a:visible, input:visible, textarea:visible, summary:visible, [role=menuitem]:visible, [role=radio]:visible"), c = await l.count(); if (!c) return; const e = l.nth(Math.floor(rnd() * c)), b = await e.boundingBox(); if (!b) return; log.push("click " + (await e.evaluate((q) => (q.getAttribute("aria-label") || q.textContent || q.tagName).slice(0, 30)).catch(() => "?"))); await p.mouse.click(b.x + b.width / 2, b.y + b.height / 2, { clickCount: rnd() < 0.15 ? 2 : 1 }); }
      else if (r < 0.44) { log.push(`click ${x},${y}`); await p.mouse.click(x, y, { button: rnd() < 0.15 ? "right" : "left" }); }
      else if (r < 0.62) { log.push(`drag ${x},${y}`); const m = rnd() < 0.2 ? any(["Shift", "Alt", "Control"]) : null; if (m) await p.keyboard.down(m); await p.mouse.move(x, y); await p.mouse.down(); await p.mouse.move(Math.round(rnd() * size.width), Math.round(rnd() * size.height), { steps: 4 }); if (rnd() < 0.15) await p.keyboard.press(any(KEYS)); await p.mouse.up(); if (m) await p.keyboard.up(m); }
      else if (r < 0.88) { const q = any(KEYS); log.push(q); await p.keyboard.press(q); }
      else if (r < 0.95) { const v = any(JUNK); log.push("type " + JSON.stringify(v.slice(0, 12))); const f = p.locator("input:visible:not([type=file]):not([type=range]):not([type=checkbox]):not([type=radio]), textarea:visible"), c = await f.count(); if (c && rnd() < 0.7) await f.nth(Math.floor(rnd() * c)).fill(v); else await p.keyboard.insertText(v); }
      else if (r < 0.97) { log.push("wheel"); await p.mouse.move(x, y); await p.mouse.wheel(0, (rnd() - 0.5) * 1800); }
      else if (r < 0.985) { log.push("back"); await p.goBack({ timeout: 3000 }); }
      else { log.push("reload"); await p.reload({ timeout: 5000 }); }
    };
    while (Date.now() < until) {
      await act().catch(() => {}); n++;
      if (n % 5) continue;
      const text = await p.evaluate(() => document.getElementById("root")?.innerText ?? "").catch(() => null);
      if (text === null) continue; // between two pages
      if ((bad ? /This page ran into a problem/ : /This page ran into a problem|Something went wrong/).test(text)) { await t.shot(name, p); throw new Error(`FAILED: ${name} broke after ${n} steps: ${log.slice(-15).join(" | ")}`); }
      if (!text.trim()) { await p.waitForTimeout(1500); if (!(await p.evaluate(() => document.getElementById("root")?.innerText ?? "x").catch(() => "x")).trim()) { blank++; await t.shot(name, p); throw new Error(`FAILED: ${name} is blank after ${n} steps: ${log.slice(-15).join(" | ")}`); } }
      if (/Who’s labelling\?/.test(text)) { p.setDefaultTimeout(5000); await t.signin(p, who, pw).catch(() => {}); p.setDefaultTimeout(700); }
    }
    done.push(`${name} ${n}`); await t.shot(name, p);
  }));
  if (bad) t.forgive(/Failed to load resource|ERR_|status of/);
  console.log("  steps: " + done.join(", ")); t.ok("no page went blank", blank === 0); t.ok("no page broke", true);
  // whatever was done, everything can still be opened, saved and exported
  for (const pid of [w.a, w.b, w.c]) { for (const i of await t.api(own, `/projects/${pid}/order`)) { const d = await t.api(own, `/items/${i}/work`); await t.api(own, `/items/${i}/labels`, { rev: d.rev, anns: d.anns.map(({ uid, kind, label_id, data, text, source }) => ({ uid, kind, label_id, data, text, source })) }, "PUT"); } for (const f of ["json", "csv"]) await t.api(own, `/projects/${pid}/export?format=${f}&only=all&ready=true`); } t.ok("everything can be opened, saved and exported afterwards", true);
  t.ok("the server had no errors", !/Traceback/.test(t.log()));
});
