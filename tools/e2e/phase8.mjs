// The app as it runs on a server: HTTPS through a proxy, a setup code, and several people at once.  APM_TEST_PG=… also uses PostgreSQL.
import { execFileSync } from "node:child_process";
import http from "node:http";
import https from "node:https";
import { PY, run } from "./run.mjs";

const PG = process.env.APM_TEST_PG;
const py = (code, ...a) => execFileSync(PY, ["-c", code, ...a], { encoding: "utf8" });
const CERT = JSON.parse(py(`
import datetime as d, json
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as s
from cryptography.hazmat.primitives.asymmetric import ec
k = ec.generate_private_key(ec.SECP256R1()); n = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "labels.test")]); t = d.datetime.now(d.timezone.utc)
c = x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(1).not_valid_before(t - d.timedelta(1)).not_valid_after(t + d.timedelta(1)).add_extension(x509.SubjectAlternativeName([x509.DNSName("labels.test")]), False).sign(k, hashes.SHA256())
print(json.dumps({"key": k.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()).decode(), "cert": c.public_bytes(s.Encoding.PEM).decode()}))`));
const db = "apm_e2e_" + process.pid, sql = (q) => PG && py("import sys; from sqlalchemy import create_engine, text\nwith create_engine(sys.argv[1] + '/postgres', isolation_level='AUTOCOMMIT').connect() as c: c.execute(text(sys.argv[2]))", PG, q);
sql(`CREATE DATABASE ${db}`);

await run("phase8-server", async (t) => {
  const { ok, eq, shot } = t, up = new URL(t.url), state = { down: false, log: [] };
  // stands in for Caddy, which does the same on the real server
  const proxy = https.createServer(CERT, (q, r) => {
    if (state.down) return q.socket.destroy();
    const out = http.request({ host: up.hostname, port: up.port, path: q.url, method: q.method, headers: { ...q.headers, "x-forwarded-for": q.socket.remoteAddress, "x-forwarded-proto": "https" } }, (a) => { state.log.push([q.url, a.statusCode]); r.writeHead(a.statusCode, a.headers); a.pipe(r); });
    out.on("error", () => r.destroy()); q.pipe(out);
  });
  await new Promise((go) => proxy.listen(0, "127.0.0.1", go)); const site = { baseURL: `https://labels.test:${proxy.address().port}`, ignoreHTTPSErrors: true }, p = await t.open(site);
  const signin = async (q, n) => { await q.goto("/"); await q.getByLabel("Name").fill(n); await q.getByLabel("Password").fill(n.toLowerCase() + "-test-1"); await q.getByRole("button", { name: "Sign in" }).click(); await q.getByText("Welcome back").waitFor(); };

  await p.goto("/"); await p.getByLabel("Setup code").fill("wrong"); await p.getByLabel("Your name").fill("Sara"); await p.getByLabel("Password", { exact: true }).fill("sara-test-1"); await p.getByLabel("Password again").fill("sara-test-1"); await p.getByRole("button", { name: "Start" }).click(); await p.getByText("The setup code is not right.").waitFor(); ok("a stranger cannot take over a new server", true); await shot("setup", p);
  await p.getByLabel("Setup code").fill("ab12cd34ef"); await p.getByRole("button", { name: "Start" }).click(); await p.getByTestId("code").waitFor(); await p.getByText("I have kept it somewhere safe").click(); await p.getByRole("button", { name: "Continue" }).click(); await p.getByText("Your files stay on the server.").waitFor(); ok("the owner account is made with the code", true);
  const c = (await p.context().cookies()).find((x) => x.name === "apm_session"); ok("the sign-in only travels over HTTPS", c.secure && c.httpOnly && c.sameSite === "Strict");
  await t.api(p, "/people", { name: "Omar", role: "reviewer", password: "omar-test-1" }); const pid = (await t.api(p, "/sample", { kind: "image" })).id, vid = (await t.api(p, "/sample", { kind: "voice" })).id, items = (await t.api(p, `/projects/${pid}/items`)).items;

  const q = await t.open(site); await q.goto("/"); await q.getByRole("heading", { name: "Who’s labelling?" }).waitFor(); ok("names are not shown to strangers", !(await q.content()).includes("Sara")); await shot("sign-in", q);
  await q.getByLabel("Name").fill("Omar"); await q.getByLabel("Password").fill("nope-nope-1"); await q.getByRole("button", { name: "Sign in" }).click(); await q.getByText("That name or password is not right.").waitFor(); await signin(q, "Omar"); ok("a second person signs in from somewhere else", true);

  // both at the same moment, on different files
  const draw = async (g, id, x) => { await g.goto(`/p/${pid}/f/${id}`); await g.locator('.stage[data-ready="true"]').waitFor(); await g.keyboard.press("b"); const b = await g.locator(".stage img").boundingBox(); await t.drag(g, b.x + b.width * x, b.y + b.height * 0.3, b.x + b.width * (x + 0.2), b.y + b.height * 0.6); await g.getByText("Saved", { exact: true }).waitFor(); };
  const count = async (id) => (await t.api(p, `/items/${id}/work`)).anns.length;
  await Promise.all([draw(p, items[0].id, 0.1), draw(q, items[1].id, 0.5)]); await p.waitForTimeout(900); eq("two people save at the same time", [await count(items[0].id), await count(items[1].id)], [1, 1]);
  // the connection drops while someone draws
  await p.goto(`/p/${pid}/f/${items[2].id}`); await p.locator('.stage[data-ready="true"]').waitFor(); await p.keyboard.press("b"); state.down = true; const b = await p.locator(".stage img").boundingBox(); await t.drag(p, b.x + b.width * 0.2, b.y + b.height * 0.2, b.x + b.width * 0.5, b.y + b.height * 0.5); await p.getByText(/Not saved|Trying again|not answering/i).first().waitFor(); await shot("offline", p); state.down = false;
  for (let k = 0; k < 60 && (await count(items[2].id).catch(() => 0)) !== 1; k++) await p.waitForTimeout(250); eq("work done without a connection is saved when it comes back", await count(items[2].id), 1); await p.getByText("Saved", { exact: true }).waitFor();
  for (let k = t.problems.length; k--;) if (/ERR_EMPTY_RESPONSE|ERR_CONNECTION/.test(t.problems[k])) t.problems.splice(k, 1); // the connection was cut on purpose
  // recordings play in pieces through the proxy
  const s = (await t.api(p, `/projects/${vid}/items`)).items[0]; await p.goto(`/p/${vid}/f/${s.id}`); await p.locator(".tl-wave, .timeline, canvas").first().waitFor(); await p.keyboard.press("Space"); await p.waitForTimeout(700); ok("sound plays over HTTPS", await p.evaluate(() => [...document.querySelectorAll("audio")].some((a) => a.currentTime > 0.1)) || state.log.some(([u, n]) => /sound|file/.test(u) && n === 206)); await p.keyboard.press("Space");
  await p.goto("/smart"); await p.getByText("These run on the server.").waitFor(); ok("texts speak of the server", true);
  eq("the server had no errors", state.log.filter(([, n]) => n >= 500).length, 0); proxy.close(); proxy.closeAllConnections();
}, { APM_LOCAL: "0", APM_SETUP_CODE: "ab12cd34ef", APM_ALLOWED_HOSTS: "labels.test,127.0.0.1", ...(PG ? { APM_DATABASE_URL: `${PG}/${db}` } : {}) });
sql(`DROP DATABASE ${db} WITH (FORCE)`);
