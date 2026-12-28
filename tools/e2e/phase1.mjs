import fs from "node:fs";
import path from "node:path";
import { ROOT, run } from "./run.mjs";

const all = [run("phase1", async (t) => {
  const { page: p, ok, eq, shot } = t;
  const code = await t.setup();
  ok("recovery code is shown once", /^([A-Z0-9]{5}-){3}[A-Z0-9]{5}$/.test(code));
  eq("opens in Orange Cat", await p.evaluate(() => document.documentElement.dataset.theme), "orange");
  await p.locator(".pick.image").hover(); await p.waitForTimeout(1500);
  ok("the cat card plays while pointed at", (await p.evaluate(() => getComputedStyle(document.querySelector(".a-line")).animationName)) === "a-draw");
  await p.mouse.move(720, 90); await shot("landing-empty");

  // themes, from the one menu
  await p.getByRole("button", { name: "You and your theme" }).click(); await p.waitForTimeout(200); await shot("theme-menu");
  await p.getByRole("menuitemradio", { name: "Night Owl" }).click();
  eq("theme changes at once", await p.evaluate(() => document.documentElement.dataset.theme), "night");
  await p.keyboard.press("Escape"); await p.waitForTimeout(400); await p.reload(); await p.getByRole("heading", { name: "What are you annotating today?" }).waitFor();
  eq("theme is remembered", await p.evaluate(() => document.documentElement.dataset.theme), "night");
  await shot("landing-night"); await t.theme(p, "orange"); await p.reload();

  // people
  await p.getByRole("link", { name: "People" }).click();
  for (const [n, r] of [["Omar", "Reviewer"], ["Lina", "Annotator"], ["Yusuf", "Annotator"]]) {
    await p.getByRole("button", { name: "Add a person" }).click(); await p.getByLabel("Name", { exact: true }).fill(n);
    await p.getByRole("button", { name: r, exact: true }).click(); await p.getByLabel("First password").fill(n.toLowerCase() + "-test-1");
    await p.getByRole("button", { name: "Add", exact: true }).click(); await p.locator("tr", { hasText: n }).waitFor();
  }
  eq("four people", await p.locator("tbody tr").count(), 4);

  // a new project from a folder of real files
  const dir = path.join(t.data, "Garden camera"); const src = path.join(ROOT, "server/apm/sample");
  for (const [g, list] of [["North", ["garden_01.jpg", "garden_02.jpg"]], ["Pond", ["garden_03.jpg", "garden_04.jpg"]]]) { fs.mkdirSync(path.join(dir, g), { recursive: true }); for (const f of list) fs.copyFileSync(path.join(src, f), path.join(dir, g, f)); }
  fs.copyFileSync(path.join(src, "garden_01.jpg"), path.join(dir, "Pond", "again.jpg")); fs.writeFileSync(path.join(dir, "notes.doc"), "x");
  await p.goto("/"); await p.getByRole("button", { name: "Start with images" }).click();
  await p.locator('input[type=file][webkitdirectory]').setInputFiles(dir);
  await p.getByText("4 images added").waitFor(); await p.waitForTimeout(400);
  eq("folders become groups", await p.locator(".step:nth-child(2) input").evaluateAll((l) => l.map((x) => x.value)), ["North", "Pond"]);
  ok("a repeated file is skipped", await p.getByText("1 copy of the same file skipped").isVisible());
  ok("a file it cannot use is reported", await p.getByText("1 file could not be used").isVisible());
  eq("named after the folder", await p.getByLabel("Project name").inputValue(), "Garden camera");
  await p.getByRole("button", { name: "Add a label" }).click(); await p.keyboard.type("Moon"); await shot("new-project");
  await p.getByRole("button", { name: "Create project" }).click(); await p.getByRole("heading", { name: "Garden camera" }).waitFor();
  await p.locator(".file").nth(3).waitFor(); eq("library shows four files", await p.locator(".file").count(), 4);

  // library: filter, select, move, status
  await p.getByRole("button", { name: /^Pond/ }).first().click(); await p.waitForTimeout(400); eq("a group filters", await p.locator(".file").count(), 2);
  await p.getByRole("button", { name: /^All images/ }).click(); await p.waitForTimeout(400);
  await p.locator(".file").first().hover(); await p.locator(".pickbox").first().click(); await p.locator(".pickbox").nth(1).click();
  await shot("library-selected");
  await p.getByRole("button", { name: "Move to group" }).click(); await p.getByRole("menuitem", { name: "Pond" }).click(); await p.getByText("Moved 2 files to Pond.").waitFor();
  ok("moving updates the counts", /Pond\s*4/.test(await p.locator(".side").innerText()));
  await p.keyboard.press("Control+a"); await p.getByText("4 selected").waitFor(); await p.keyboard.press("Escape"); eq("Escape clears the selection", await p.locator(".pickbar").count(), 0);
  await p.keyboard.press("/"); await p.keyboard.type("03"); await p.waitForTimeout(700); eq("search finds one file", await p.locator(".file").count(), 1);
  await p.keyboard.press("Escape"); await p.waitForTimeout(600);
  await p.getByRole("button", { name: "New group" }).click(); await p.getByLabel("Name").fill("Best shots"); await p.getByRole("button", { name: "Save" }).click(); await p.getByRole("button", { name: /^Best shots/ }).waitFor();
  await p.locator(".file").first().dragTo(p.getByRole("button", { name: /^Best shots/ }).first()); await p.getByText("Moved 1 file to Best shots.").waitFor(); ok("dragging a card moves it", true);

  // team
  const pid = Number(p.url().split("/p/")[1]);
  await p.getByRole("link", { name: "Team" }).click(); await p.getByRole("button", { name: "Who labels Pond" }).click(); await p.getByRole("menuitemradio", { name: "Lina" }).click();
  await p.locator("tr", { hasText: "Lina" }).getByText("Pond").waitFor(); await shot("team"); ok("a group is given to a person", true);
  await p.getByRole("button", { name: "Share them out evenly" }).click(); await p.getByRole("button", { name: "Share out", exact: true }).click(); await p.getByText(/files shared between 2 people/).waitFor(); ok("shares out evenly", true);

  // shortcuts, tools
  await p.goto("/"); await p.getByRole("heading", { name: "Recent projects" }).waitFor(); await p.keyboard.press("?"); await p.getByRole("dialog").waitFor(); await p.waitForTimeout(250); await shot("shortcuts");
  await p.getByRole("button", { name: "Change the key for Polygon" }).click(); await p.keyboard.press("b"); await p.locator(".toast").filter({ hasText: /That key is used for/ }).waitFor(); ok("a key in use cannot be taken", true);
  await p.getByRole("button", { name: "Change the key for Polygon" }).click(); await p.keyboard.press("w"); await p.waitForTimeout(500);
  eq("a changed key is saved", (await t.api(p, "/auth/state")).me.keys, { "i.poly": "W" }); await p.getByRole("button", { name: "Reset all keys" }).click(); await p.waitForTimeout(300); await p.keyboard.press("Escape");
  await p.goto("/tools"); await p.getByRole("heading", { name: "Tools" }).waitFor(); eq("sixteen tools explained", await p.locator(".card svg[viewBox='0 0 320 200']").count(), 16); await p.waitForTimeout(300); await p.screenshot({ path: path.join(t.shots, "tools.png"), fullPage: true });
  await p.locator(".card").nth(1).hover(); await p.waitForTimeout(900); const a = await p.locator(".card svg[viewBox='0 0 320 200']").nth(1).innerHTML(); await p.waitForTimeout(300); ok("a story moves while pointed at", a !== (await p.locator(".card svg[viewBox='0 0 320 200']").nth(1).innerHTML()));

  // samples
  await p.goto("/"); await p.locator(".pick.voice").getByRole("button", { name: "Try a sample project" }).click(); await p.getByRole("menuitem", { name: "Two people talking" }).click(); await p.getByRole("heading", { name: "Night talk (sample)" }).waitFor(); await p.locator(".file").nth(2).waitFor(); await shot("library-voice"); eq("sample recordings", await p.locator(".file").count(), 3);

  // switch person, each sees their own
  await p.getByRole("button", { name: "You and your theme" }).click(); await p.getByRole("menuitem", { name: "Switch person" }).click(); await p.getByRole("heading", { name: "Who’s labelling?" }).waitFor(); await p.waitForTimeout(200); await shot("sign-in");
  await t.signin(p, "Lina", "lina-test-1"); await shot("landing-annotator");
  eq("an annotator only sees projects with their files", await p.locator(".proj").count(), 1); eq("and cannot manage people", await p.getByRole("link", { name: "People" }).count(), 0);
  await p.goto(`/p/${pid}`); await p.locator(".file").first().waitFor(); eq("an annotator sees only their own files", await p.locator(".file").count(), 2);
  await p.goto(`/p/${pid}/team`); await p.getByText("Only the owner can share out files").waitFor(); ok("the team page is closed to annotators", true);

  // wrong password, then recovery
  await p.goto("/"); await p.getByRole("button", { name: "You and your theme" }).click(); await p.getByRole("menuitem", { name: "Switch person" }).click(); await p.getByRole("radio", { name: /Sara/ }).click();
  await p.getByLabel("Password for Sara").fill("wrong-one"); await p.getByRole("button", { name: "Sign in" }).click(); await p.getByRole("alert").waitFor(); ok("a wrong password is refused", true);
  await p.getByRole("button", { name: "Use your recovery code" }).click(); await p.getByLabel("Recovery code").fill(code.toLowerCase()); await p.getByLabel(/New password/).fill("sara-test-2"); await p.getByRole("button", { name: "Set password and sign in" }).click();
  await p.getByTestId("code").waitFor(); ok("recovery works and gives a new code", (await p.getByTestId("code").innerText()) !== code);
  await p.getByText("I have kept it somewhere safe").click(); await p.getByRole("button", { name: "Continue" }).click();

  // phone and tablet widths
  await p.setViewportSize({ width: 390, height: 844 }); await p.goto("/"); await p.waitForTimeout(500); await shot("phone-landing");
  ok("no sideways scrolling on a phone", await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); await p.goto(`/p/${pid}`); await p.waitForTimeout(600); ok("nor in the library", await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
}),
run("lock", async (t) => {
  await t.setup(); await t.page.getByRole("heading", { name: "Who’s labelling?" }).waitFor({ timeout: 25000 });
  t.ok("an unused screen locks itself", await t.page.getByText("The app locked itself").isVisible());
  t.eq("and the server refuses the old session", await t.page.evaluate(async () => (await fetch("/api/projects")).status), 401);
}, { APM_IDLE_MINUTES: "0.2" })];
await Promise.all(all);
