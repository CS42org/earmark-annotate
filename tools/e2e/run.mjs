// Shared set-up for the browser tests: a fresh server with its own empty data folder, and the installed Chrome.
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
// The working folder, kept out of the project: its path is in tools/home.txt, or it is .home
const said = ROOT + "/tools/home.txt", HOME = process.env.APM_HOME || (fs.existsSync(said) ? fs.readFileSync(said, "utf8").trim() : ROOT + "/.home");
export const PY = process.env.APM_PYTHON || [HOME + "/venv/Scripts/python.exe", HOME + "/venv/bin/python"].find((f) => fs.existsSync(f)) || "python";
export const REAL_MODELS = process.env.APM_REAL_MODELS || HOME + "/models"; // only read here
const { chromium } = createRequire(HOME + "/web-build/package.json")("playwright-core");
const freePort = () => new Promise((ok) => { const s = net.createServer().listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => ok(p)); }); });

export async function run(name, fn, env = {}) {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "apm-e2e-")), port = await freePort(), url = `http://127.0.0.1:${port}`;
  const shots = path.join(HOME, "test-shots", name); fs.rmSync(shots, { recursive: true, force: true }); fs.mkdirSync(shots, { recursive: true });
  let out = "";
  let srv;
  const start = async () => {
    srv = spawn(PY, ["-m", "apm"], { cwd: ROOT + "/server", env: { ...process.env, APM_DATA: data + "/data", APM_PORT: String(port), PYTHONDONTWRITEBYTECODE: "1", PYTHONUNBUFFERED: "1", ...env } });
    srv.stdout.on("data", (d) => (out += d)); srv.stderr.on("data", (d) => (out += d));
    for (let i = 0; ; i++) { try { if ((await fetch(url + "/api/health")).ok) break; } catch { if (i > 120) throw new Error("Server did not start\n" + out); await new Promise((r) => setTimeout(r, 250)); } }
  };
  const stop = async () => {
    const gone = new Promise((r) => { srv.once("exit", r); setTimeout(r, 3000); });
    if (process.platform === "win32") spawnSync("taskkill", ["/pid", String(srv.pid), "/t", "/f"]); else srv.kill("SIGKILL");
    await gone;
  };
  const browser = await chromium.launch({ channel: "chrome", headless: true, args: ["--host-resolver-rules=MAP labels.test 127.0.0.1"] });
  const problems = [], passed = [];
  let code = 0, page;
  try {
    await start();
    const open = async (opts = {}) => {
      const ctx = await browser.newContext({ baseURL: url, viewport: { width: 1440, height: 900 }, acceptDownloads: true, ...opts });
      const p = await ctx.newPage(); p.setDefaultTimeout(5000);
      p.on("pageerror", (e) => problems.push("page error: " + (e.stack || e))); 
      p.on("console", (m) => { if (m.type() === "error" && !/status of (4\d\d|503)/.test(m.text())) problems.push("console: " + m.text()); });
      p.on("response", (r) => { if (r.status() >= 500 && r.status() !== 503) problems.push(`${r.status()} ${r.url()}`); });
      return p;
    };
    page = await open();
    const t = {
      page, open, url, data, shots, browser, problems, start, stop, log: () => out,
      forgive: (re) => { for (let k = problems.length; k--;) if (re.test(problems[k])) problems.splice(k, 1); }, // for faults caused on purpose
      ok(what, cond) { if (!cond) throw new Error("FAILED: " + what); passed.push(what); },
      eq(what, a, b) { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`FAILED: ${what}\n  got  ${JSON.stringify(a)}\n  want ${JSON.stringify(b)}`); passed.push(what); },
      shot: (n, p = page) => p.screenshot({ path: path.join(shots, n + ".png") }),
      api: (p, path_, body, method) => p.evaluate(async ([a, b, m]) => { const r = await fetch("/api" + a, { method: m || (b === undefined || b === null ? "GET" : "POST"), headers: { "x-apm": "1", ...(b != null ? { "content-type": "application/json" } : {}) }, body: b != null ? JSON.stringify(b) : undefined }); const d = await r.json(); if (!r.ok) throw new Error(r.status + " " + d.detail); return d; }, [path_, body, method]),
      theme: (p, th) => t.api(p, "/me", { theme: th, match_system: false }, "PATCH"),
      async setup(p = page) { await p.goto("/"); await p.getByLabel("Your name").fill("Sara"); await p.getByLabel("Password", { exact: true }).fill("sara-test-1"); await p.getByLabel("Password again").fill("sara-test-1"); await p.getByRole("button", { name: "Start", exact: true }).click(); const c = await p.getByTestId("code").innerText(); await p.getByText("I have kept it somewhere safe").click(); await p.getByRole("button", { name: "Continue" }).click(); await p.getByRole("heading", { name: "What are you annotating today?" }).waitFor(); return c; },
      async signin(p, who, pw) { await p.goto("/"); await p.getByRole("radio", { name: new RegExp(who) }).click(); await p.getByLabel(`Password for ${who}`).fill(pw); await p.getByRole("button", { name: "Sign in" }).click(); await p.getByRole("heading", { name: "What are you annotating today?" }).waitFor(); },
      async drag(p, x1, y1, x2, y2, steps = 8) { await p.mouse.move(x1, y1); await p.mouse.down(); await p.mouse.move(x2, y2, { steps }); await p.mouse.up(); },
    };
    await fn(t);
    if (problems.length) throw new Error("Problems in the browser:\n" + [...new Set(problems)].join("\n"));
    console.log(`${name}: ${passed.length} checks passed`);
  } catch (e) {
    code = 1;
    console.log(`${name}: failed after ${passed.length} checks (last: ${passed.at(-1)})\n${e.message}\n${(e.stack || "").split("\n").filter((l) => l.includes("e2e/")).join("\n")}`);
    if (problems.length) console.log([...new Set(problems)].slice(0, 5).join("\n"));
    if (/Traceback/.test(out)) console.log(out.slice(-3000));
    await page?.screenshot({ path: path.join(shots, "failed.png") }).catch(() => {});
  }
  await browser.close();
  await stop();
  await new Promise((r) => setTimeout(r, 300));
  try { fs.rmSync(data, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }); } catch (e) { console.log("Could not remove " + data); }
  if (code) process.exitCode = 1;
}
