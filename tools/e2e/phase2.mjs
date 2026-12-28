import fs from "node:fs";
import path from "node:path";
import { run } from "./run.mjs";

/** A project with four empty pictures, opened in the workspace, and helpers that use picture coordinates. */
async function start(t) {
  const { page: p } = t;
  await t.setup();
  for (const [n, r] of [["Omar", "reviewer"], ["Lina", "annotator"]]) await t.api(p, "/people", { name: n, role: r, password: n.toLowerCase() + "-test-1" });
  const pr = await t.api(p, "/sample", { kind: "image" }), pid = pr.id;
  const order = await t.api(p, `/projects/${pid}/order`), item = await t.api(p, `/items/${order[0]}`);
  // start from empty files, so every count below is known
  for (const id of order) { const w = await t.api(p, `/items/${id}/work`); if (w.anns.length) await t.api(p, `/items/${id}/labels`, { rev: w.rev, anns: [] }, "PUT"); }
  const L = (await t.api(p, `/projects/${pid}`)).labels, got = async (id = order[0]) => (await t.api(p, `/items/${id}/work`)).anns;
  const saved = async (f = p) => { await f.waitForTimeout(450); await f.getByText("Saved", { exact: true }).waitFor(); };
  await p.goto(`/p/${pid}/f/${order[0]}`); await p.locator('.stage[data-ready="true"]').waitFor();
  // where the picture is on the screen
  const box = async (f = p) => f.locator(".stage img").boundingBox(), at = async (x, y, f = p) => { const b = await box(f); return [b.x + (x / item.width) * b.width, b.y + (y / item.height) * b.height]; };
  const W = item.width, H = item.height, near = (a, b, by = 3) => Math.abs(a - b) <= by;
  const drag = async (x1, y1, x2, y2, f = p) => t.drag(f, ...(await at(x1, y1, f)), ...(await at(x2, y2, f))), click = async (x, y, o) => p.mouse.click(...(await at(x, y)), o);

  return { pid, order, item, L, got, saved, box, at, W, H, near, drag, click };
}
const all = [run("phase2-draw", async (t) => {
  const { page: p, ok, eq, shot } = t, { pid, order, item, L, got, saved, box, at, W, H, near, drag, click } = await start(t);
  // box, by key, then its label by number
  await p.keyboard.press("b"); await drag(W * 0.1, H * 0.2, W * 0.3, H * 0.5); await saved(); let a = await got();
  ok("a drawn box is saved where it was drawn", a.length === 1 && a[0].kind === "box" && near(a[0].data.x, W * 0.1) && near(a[0].data.w, W * 0.2) && near(a[0].data.h, H * 0.3)); eq("with the active label", a[0].label_id, L[0].id);
  await p.keyboard.press("2"); await saved(); eq("a number key changes the chosen shape", (await got())[0].label_id, L[1].id);
  await p.keyboard.press("Escape"); await drag(W * 0.6, H * 0.1, W * 0.8, H * 0.3); await saved(); eq("and the next box keeps that label", (await got())[1].label_id, L[1].id);
  // undo, redo, delete, copy
  await p.keyboard.press("Control+z"); await saved(); eq("undo takes it away", (await got()).length, 1); await p.keyboard.press("Control+Shift+Z"); await saved(); eq("redo brings it back", (await got()).length, 2);
  await p.keyboard.press("v"); await click(W * 0.2, H * 0.35); await p.keyboard.press("Control+d"); await saved(); eq("copy adds one", (await got()).length, 3); await p.keyboard.press("Delete"); await saved(); eq("delete removes the copy", (await got()).length, 2);
  // move and resize
  await click(W * 0.2, H * 0.35); await drag(W * 0.2, H * 0.35, W * 0.25, H * 0.4); await saved(); a = await got(); ok("dragging moves a box", near(a[0].data.x, W * 0.15) && near(a[0].data.y, H * 0.25) && near(a[0].data.w, W * 0.2));
  await drag(W * 0.35, H * 0.55, W * 0.4, H * 0.6); await saved(); a = await got(); ok("dragging a corner resizes it", near(a[0].data.w, W * 0.25) && near(a[0].data.x, W * 0.15));
  await p.keyboard.press("ArrowRight"); await p.keyboard.press("Shift+ArrowDown"); await saved(); const b = await got(); ok("arrow keys nudge it", near(b[0].data.x - a[0].data.x, 1, 0.01) && near(b[0].data.y - a[0].data.y, 10, 0.01)); await shot("box");
  // polygon, line, points
  await p.keyboard.press("p"); for (const [x, y] of [[0.5, 0.5], [0.7, 0.5], [0.75, 0.7], [0.6, 0.85]]) await click(W * x, H * y); await p.mouse.move(...(await at(W * 0.5, H * 0.75))); await shot("polygon"); await p.keyboard.press("Enter"); await saved(); a = await got(); ok("Enter closes a polygon", a[2].kind === "poly" && a[2].data.pts.length === 4);
  await p.keyboard.press("v"); await p.keyboard.down("Alt"); await click(W * 0.75, H * 0.7); await p.keyboard.up("Alt"); await saved(); eq("Alt click removes a corner", (await got())[2].data.pts.length, 3);
  await drag(W * 0.6, H * 0.5, W * 0.6, H * 0.4); await saved(); eq("dragging the middle of an edge adds one", (await got())[2].data.pts.length, 4);
  await p.keyboard.press("l"); await click(W * 0.05, H * 0.9); await click(W * 0.2, H * 0.95); await p.mouse.dblclick(...(await at(W * 0.4, H * 0.9))); await saved(); a = await got(); ok("a double click ends a line", a[3].kind === "line" && a[3].data.pts.length === 3);
  await p.keyboard.press("k"); await p.getByRole("button", { name: "Name the points" }).click(); await p.getByRole("dialog").waitFor(); await p.waitForTimeout(250); await shot("points-dialog"); await p.getByRole("button", { name: "Save" }).click(); await p.getByText("Next: Left ear, 1 of 5").waitFor();
  await click(W * 0.45, H * 0.15); await click(W * 0.55, H * 0.15); await click(W * 0.5, H * 0.25, { button: "right" }); await p.getByText("Next: Left paw, 4 of 5").waitFor(); await p.getByRole("button", { name: "Not in the picture" }).click(); await click(W * 0.55, H * 0.4); await saved(); a = await got();
  eq("five named points, one hidden, one missing", a[4].data.pts.map((q) => q[2]), [2, 2, 1, 0, 2]); await shot("points");
  // brush
  await p.keyboard.press("m"); await p.keyboard.press("Escape"); await p.keyboard.press("Escape"); await drag(W * 0.8, H * 0.6, W * 0.95, H * 0.6); await saved(); a = await got(); const m1 = a[5]; ok("painting makes one mask", a.length === 6 && m1.kind === "mask"); await drag(W * 0.87, H * 0.5, W * 0.87, H * 0.7); await saved(); a = await got(); const area = (d) => d.rle.reduce((s, r, i) => s + (i % 2 ? r : 0), 0);
  ok("a second stroke joins the same mask", a.length === 6 && a[5].uid === m1.uid && area(a[5].data) > area(m1.data)); await p.keyboard.press("e"); await shot("brush"); await drag(W * 0.87, H * 0.5, W * 0.87, H * 0.7); await saved(); a = await got(); ok("the eraser trims it", area(a[5].data) < area(m1.data));
  // tags, hide, zoom
  await p.keyboard.press("c"); await p.keyboard.type("Night"); await p.keyboard.press("Enter"); await p.keyboard.press("Escape"); await saved(); a = await got(); ok("a tag for the whole image", a.some((x) => x.kind === "tag" && x.text === "Night"));
  const shapes = () => p.locator(".stage svg g rect").count(); const n = await shapes(); ok("labels are drawn", n > 0); await p.keyboard.press("h"); eq("H hides the labels", await shapes(), 0); await p.keyboard.press("h");
  const w0 = (await box()).width; await p.mouse.move(...(await at(W * 0.5, H * 0.5))); await p.mouse.wheel(0, -300); await p.waitForTimeout(80); ok("the wheel zooms", (await box()).width > w0 * 1.2); await p.keyboard.press("0"); await p.waitForTimeout(80); ok("0 fits the image again", near((await box()).width, w0, 1));
  const x0 = (await box()).x; await p.keyboard.down("Space"); await drag(W * 0.5, H * 0.5, W * 0.6, H * 0.5); await p.keyboard.up("Space"); ok("Space and drag moves the image", (await box()).x > x0 + 20); await p.keyboard.press("0");
  // choosing in the list brings the shape into view
  { const w = await t.api(p, `/items/${order[0]}/work`), keep = w.anns, put = (rev, anns) => t.api(p, `/items/${order[0]}/labels`, { rev, anns: anns.map(({ uid, kind, label_id, data, text, source }) => ({ uid, kind, label_id, data, text, source })) }, "PUT");
    await put(w.rev, [{ uid: "tiny000000000001", kind: "box", label_id: L[0].id, data: { x: W * 0.7, y: H * 0.7, w: 8, h: 8 }, text: null, source: "person" }, { uid: "large00000000001", kind: "box", label_id: L[1].id, data: { x: W * 0.1, y: H * 0.1, w: W * 0.8, h: H * 0.8 }, text: null, source: "person" }]);
    await p.reload(); await p.locator('.stage[data-ready="true"]').waitFor(); const rows = p.locator("aside ul li button:first-child"), fit = (await box()).width, frame = await p.locator(".stage").boundingBox();
    await rows.nth(0).click(); await p.waitForTimeout(100); const near1 = (await box()).width / W; ok("a tiny shape comes closer, but not too close", 8 * near1 >= 24 && 8 * near1 <= 100);
    await rows.nth(1).click(); await p.waitForTimeout(100); const [ax, ay] = await at(W * 0.1, H * 0.1), [bx, by] = await at(W * 0.9, H * 0.9); ok("a large shape is shown whole, also when zoomed in", ax >= frame.x && ay >= frame.y && bx <= frame.x + frame.width && by <= frame.y + frame.height && (await box()).width >= fit * 0.8);
    const now = await t.api(p, `/items/${order[0]}/work`); await put(now.rev, keep); await p.reload(); await p.locator('.stage[data-ready="true"]').waitFor(); }
  // hover card
  await p.keyboard.press("v"); await p.locator(".tools button").nth(2).hover(); await p.waitForTimeout(1200); await p.getByRole("tooltip").waitFor(); ok("resting on a tool explains it", await p.getByRole("tooltip").getByText("Click around the object. Enter closes it.").isVisible()); await shot("tool-story"); await p.mouse.move(700, 80);
  // comment on the image
  await p.keyboard.press("n"); await click(W * 0.3, H * 0.1); await p.getByLabel("Your comment").fill("Is this a cat?"); await p.keyboard.press("Enter"); await p.locator("button.pin.on").waitFor(); ok("a comment is pinned", await p.getByText("Is this a cat?").first().isVisible());
  await p.keyboard.press("Control+k"); await p.getByRole("textbox", { name: "Search commands" }).fill("fit"); ok("Ctrl K finds commands", await p.getByRole("option", { name: /Fit the image/ }).isVisible()); await p.keyboard.press("Escape");
  await p.waitForTimeout(200); await shot("workspace");

}),
run("phase2-files", async (t) => {
  const { page: p, ok, eq, shot } = t, { pid, order, item, L, got, saved, box, at, W, H, near, drag, click } = await start(t);
  // three shapes, a points figure and a mask to start from
  const seed = [["box", 1, { x: W * 0.15, y: H * 0.25, w: W * 0.25, h: H * 0.35 }], ["box", 1, { x: W * 0.6, y: H * 0.1, w: W * 0.2, h: H * 0.2 }], ["poly", 1, { pts: [[W * 0.5, H * 0.5], [W * 0.6, H * 0.4], [W * 0.7, H * 0.5], [W * 0.6, H * 0.85]] }], ["line", 0, { pts: [[W * 0.05, H * 0.9], [W * 0.2, H * 0.95], [W * 0.4, H * 0.9]] }], ["key", 0, { pts: [[W * 0.45, H * 0.15, 2], [W * 0.55, H * 0.15, 2], [W * 0.5, H * 0.25, 1], [0, 0, 0], [W * 0.55, H * 0.4, 2]] }], ["mask", 2, { x: 900, y: 400, w: 60, h: 40, rle: [0, 2400] }], ["tag", null, {}, "Night"]].map(([kind, l, data, text], i) => ({ uid: "00000000000000a" + i, kind, label_id: l === null ? null : L[l].id, data, text: text ?? null, source: "person" }));
  let a = seed; const rev = (await t.api(p, `/items/${order[0]}/work`)).rev; await t.api(p, `/items/${order[0]}/labels`, { rev, anns: seed }, "PUT"); await p.reload(); await p.locator('.stage[data-ready="true"]').waitFor(); await p.waitForTimeout(300);
  // next file, repeat, quick leaving keeps the last change
  await p.keyboard.press("Control+Enter"); await p.waitForURL(`**/f/${order[1]}`); await p.locator('.stage[data-ready="true"]').waitFor(); eq("finishing moves on, and asks for a review", (await t.api(p, `/items/${order[0]}`)).status, "review");
  await p.keyboard.press("r"); await p.getByText(/labels repeated/).waitFor(); await saved(); eq("R repeats the labels from before", (await got(order[1])).length, a.length);
  await p.keyboard.press("b"); await p.keyboard.press("Escape"); await drag(W * 0.02, H * 0.02, W * 0.08, H * 0.08); await p.keyboard.press("f"); await p.waitForURL(`**/f/${order[2]}`); await p.waitForTimeout(700); eq("leaving at once still saves the last box", (await got(order[1])).length, a.length + 1);
  // the same file in two windows
  await p.keyboard.press("d"); await p.waitForURL(`**/f/${order[1]}`); await p.locator('.stage[data-ready="true"]').waitFor(); await p.waitForTimeout(300); const w = await t.api(p, `/items/${order[1]}/work`); await t.api(p, `/items/${order[1]}/labels`, { rev: w.rev, anns: w.anns.slice(0, 2).map(({ uid, kind, label_id, data, text, source }) => ({ uid, kind, label_id, data, text, source })) }, "PUT");
  await p.keyboard.press("b"); await drag(W * 0.02, H * 0.52, W * 0.08, H * 0.58); await p.getByText(/This file changed somewhere else/).waitFor(); await p.waitForTimeout(400); eq("a newer version is never overwritten", (await got(order[1])).length, 2);
  await t.theme(p, "night"); await p.goto(`/p/${pid}/f/${order[0]}`); await p.locator('.stage[data-ready="true"]').waitFor(); await p.waitForTimeout(300); await shot("workspace-night"); await t.theme(p, "orange");

  await p.setViewportSize({ width: 390, height: 844 }); await p.goto(`/p/${pid}/f/${order[0]}`); await p.locator('.stage[data-ready="true"]').waitFor(); await p.waitForTimeout(300); await shot("phone-work"); ok("no sideways scrolling on a phone", await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
}),
run("phase2-team", async (t) => {
  const { page: p, ok, eq, shot } = t, { pid, order, item, L, got, saved, box, at, W, H, near, drag, click } = await start(t);
  await p.keyboard.press("Control+Enter"); await p.waitForURL(`**/f/${order[1]}`);
  // Lina labels, Omar checks
  const g = (await t.api(p, `/projects/${pid}`)).groups[0]; const lina = (await t.api(p, "/auth/state")).people.find((x) => x.name === "Lina"); await t.api(p, `/groups/${g.id}`, { assignee_id: lina.id }, "PATCH");
  const q = await t.open(); await t.signin(q, "Lina", "lina-test-1"); await q.goto(`/p/${pid}/f/${order[2]}`); await q.locator('.stage[data-ready="true"]').waitFor(); await drag(W * 0.2, H * 0.2, W * 0.5, H * 0.6, q); await saved(q); await q.keyboard.press("Control+Enter"); await q.waitForURL(`**/f/${order[3]}`);
  const o = await t.open(); await t.signin(o, "Omar", "omar-test-1"); await o.goto(`/p/${pid}`); await o.getByRole("link", { name: /Review/ }).click(); await o.locator(".qlist button").first().waitFor(); eq("two files wait for review", await o.locator(".qlist button").count(), 2);
  await o.getByRole("button", { name: "Lina", exact: true }).click(); await o.locator('.stage[data-ready="true"]').waitFor(); eq("the list can show one person", await o.locator(".qlist button").count(), 1); await o.waitForTimeout(300);
  await o.mouse.click(...(await at(W * 0.7, H * 0.3, o))); await o.locator(".notebox textarea").fill("Please add the moon"); await o.keyboard.press("Enter"); await o.locator("button.pin.on").waitFor(); await shot("review", o);
  await o.getByRole("button", { name: "Send back to Lina" }).click(); await o.getByText(/sent back/).first().waitFor(); eq("sending back reopens the file", (await t.api(o, `/items/${order[2]}`)).status, "progress");
  await q.goto(`/p/${pid}/f/${order[2]}`); await q.locator('.stage[data-ready="true"]').waitFor(); ok("Lina sees the comment on the image", await q.getByText("Please add the moon").isVisible()); await shot("sent-back", q); await q.keyboard.press("b"); await drag(W * 0.65, H * 0.2, W * 0.75, H * 0.35, q); await saved(q); await q.keyboard.press("Control+Enter"); await q.waitForURL(`**/f/${order[3]}`);
  await o.reload(); await o.getByRole("button", { name: "Lina", exact: true }).click(); await o.locator('.stage[data-ready="true"]').waitFor(); await o.waitForTimeout(300); await o.keyboard.press("a"); await o.getByText(/approved/).first().waitFor(); eq("A approves it", (await t.api(o, `/items/${order[2]}`)).status, "done");

  // two people, the same files
  await p.goto(`/p/${pid}/team`); await p.getByRole("button", { name: "Set it up" }).click(); await p.getByRole("radio", { name: /Omar/ }).check(); await p.getByRole("button", { name: "All files" }).click(); await p.getByRole("button", { name: "Give files" }).click(); await p.getByText(/will be labelled a second time/).waitFor();
  await o.goto(`/p/${pid}/f/${order[2]}`); await o.locator('.stage[data-ready="true"]').waitFor(); await o.waitForTimeout(300); eq("the second person starts from nothing", await o.locator(".shapes li").count(), 0); await o.keyboard.press("b"); await drag(W * 0.2, H * 0.2, W * 0.5, H * 0.6, o); await saved(o); await o.keyboard.press("Control+Enter"); await o.waitForTimeout(500);
  await p.reload(); await p.getByText("50% of labels match").waitFor(); ok("agreement is measured", true); await shot("team-agree"); await p.getByRole("link", { name: /1 of 2 match/ }).click(); await p.locator('.stage[data-ready="true"]').waitFor(); await p.getByRole("button", { name: "Omar", exact: true }).click(); await p.waitForTimeout(400); eq("both sets can be compared", await p.locator(".verdict .shapes li").count(), 1); await shot("compare");

}),
run("phase2-export", async (t) => {
  const { page: p, ok, eq, shot } = t, { pid, order, item, L, got, saved, box, at, W, H, near, drag, click } = await start(t);
  // three shapes, a points figure and a mask to start from
  const seed = [["box", 1, { x: W * 0.15, y: H * 0.25, w: W * 0.25, h: H * 0.35 }], ["box", 1, { x: W * 0.6, y: H * 0.1, w: W * 0.2, h: H * 0.2 }], ["poly", 1, { pts: [[W * 0.5, H * 0.5], [W * 0.6, H * 0.4], [W * 0.7, H * 0.5], [W * 0.6, H * 0.85]] }], ["line", 0, { pts: [[W * 0.05, H * 0.9], [W * 0.2, H * 0.95], [W * 0.4, H * 0.9]] }], ["key", 0, { pts: [[W * 0.45, H * 0.15, 2], [W * 0.55, H * 0.15, 2], [W * 0.5, H * 0.25, 1], [0, 0, 0], [W * 0.55, H * 0.4, 2]] }], ["mask", 2, { x: 900, y: 400, w: 60, h: 40, rle: [0, 2400] }], ["tag", null, {}, "Night"]].map(([kind, l, data, text], i) => ({ uid: "00000000000000a" + i, kind, label_id: l === null ? null : L[l].id, data, text: text ?? null, source: "person" }));
  let a = seed; const rev = (await t.api(p, `/items/${order[0]}/work`)).rev; await t.api(p, `/items/${order[0]}/labels`, { rev, anns: seed }, "PUT"); await p.reload(); await p.locator('.stage[data-ready="true"]').waitFor(); await p.waitForTimeout(300);
  // export, then bring the same labels into a new project
  await p.goto(`/p/${pid}`); await p.getByRole("button", { name: "Export" }).click(); await p.getByRole("radio", { name: /^YOLO boxes/ }).click(); await p.getByText(/cannot be stored in YOLO boxes/).waitFor(); ok("says what a format leaves out", true); await p.getByRole("switch", { name: "Divide into parts" }).click(); await p.getByRole("button", { name: "Divide", exact: true }).click(); await p.getByRole("button", { name: "Divide again" }).waitFor(); await p.waitForTimeout(200); await shot("export");
  await p.getByRole("switch", { name: "Divide into parts" }).click(); await p.getByRole("radio", { name: /^COCO/ }).click(); await p.getByRole("button", { name: /^All,/ }).click(); await p.getByRole("switch", { name: "Include the files" }).click();
  const [dl] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Export COCO" }).click()]); const zip = path.join(t.data, "coco.zip"); await dl.saveAs(zip); ok("the ZIP downloads with its images", fs.statSync(zip).size > 50000 && dl.suggestedFilename().endsWith("coco.zip"));
  await p.goto("/new/image"); await p.locator('input[aria-label="Choose files"]').setInputFiles(zip); await p.getByText("1 label file found").waitFor(); await shot("import-new"); await p.getByRole("button", { name: "Create project" }).click(); await p.getByRole("heading", { name: /labels? added/ }).waitFor(); await p.waitForTimeout(200); await shot("import-done"); await p.getByRole("button", { name: "OK" }).click();
  const id2 = Number(p.url().split("/p/")[1]), p2 = await t.api(p, `/projects/${id2}`); eq("label names come back, and the example ones do not", p2.labels.map((x) => x.name).sort(), L.map((x) => x.name).sort()); const o2 = await t.api(p, `/projects/${id2}/order`); const back = await got(o2[0]);
  eq("shapes come back (COCO holds a painted area without holes as an outline)", back.map((x) => x.kind).sort(), ["box", "box", "key", "poly", "poly"]);
})];
await Promise.all(all);
