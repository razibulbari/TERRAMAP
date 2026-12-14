/**
 * Synthetic GIS demonstration browser check (Mission 015).
 *
 * Signs in as the demonstration curator, opens the demonstration workspace,
 * waits for MapLibre, verifies the warning, the nine backend layers, toggles,
 * opacity, feature inspection and provenance, scans with axe, and records
 * screenshots. Any request to a host other than 127.0.0.1 is a failure.
 *
 * Prerequisites: the API on 127.0.0.1:8000 and the dev server on 127.0.0.1:5173,
 * with the Aster Vale demonstration built by scripts/mission015_demo.py.
 *
 * Run: node scripts/check-demo.mjs
 */

import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium, firefox, webkit } from "playwright";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BASE = process.env.TERRAMAP_WEB_URL ?? "http://127.0.0.1:5173";
const EMAIL = process.env.TERRAMAP_DEMO_EMAIL ?? "demo.curator@terramap.local";
// No built-in password: the demonstration builder prints one, or reads
// TERRAMAP_DEMO_PASSWORD. Nothing is committed to the repository.
const PASSWORD = process.env.TERRAMAP_DEMO_PASSWORD;
if (!PASSWORD) {
  console.error(
    "TERRAMAP_DEMO_PASSWORD is not set. Export the password created by " +
      "`python -m scripts.mission016_demo`.",
  );
  process.exit(2);
}
const QUALITY = path.join(HERE, "..", "..", "docs", "quality");

const axeSource = await readFile(
  path.join(HERE, "..", "node_modules", "axe-core", "axe.min.js"),
  "utf8",
);

const log = (...args) => console.log(new Date().toISOString().slice(11, 19), ...args);

const allEngines = { chromium, firefox, webkit };
const only = (process.env.TERRAMAP_ENGINES ?? "chromium")
  .split(",")
  .map((name) => name.trim())
  .filter(Boolean);
const engines = Object.fromEntries(
  Object.entries(allEngines).filter(([name]) => only.includes(name)),
);

async function shot(page, file) {
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      await page.screenshot({ path: file });
      return true;
    } catch {
      await page.waitForTimeout(800);
    }
  }
  return false;
}

async function elementShot(page, selector, file) {
  try {
    await page.locator(selector).first().screenshot({ path: file });
    return true;
  } catch {
    return false;
  }
}

async function signIn(page) {
  await page.goto(`${BASE}/#overview`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("heading", { name: "Overview" }).waitFor();
}

async function axe(page) {
  await page.addScriptTag({ content: axeSource });
  return page.evaluate(async () => {
    const result = await window.axe.run(document, { resultTypes: ["violations"] });
    return result.violations.map((violation) => ({
      id: violation.id,
      impact: violation.impact,
      nodes: violation.nodes.length,
    }));
  });
}

async function runEngine(name) {
  const browser = await engines[name].launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  log(name, "page ready");
  const consoleErrors = [];
  const consoleMessages = [];
  page.on("console", (message) => {
    if (message.type() === "log" || message.type() === "debug") return;
    const text = message.text().slice(0, 240);
    if (consoleMessages.length < 40) consoleMessages.push(`${message.type()}: ${text}`);
    if (message.type() !== "error") return;
    if (text.includes("401") && text.includes("Unauthorized")) return;
    consoleErrors.push(text);
  });
  page.on("pageerror", (error) => consoleErrors.push(String(error).slice(0, 240)));

  const external = new Set();
  page.on("request", (request) => {
    const target = new URL(request.url());
    if (target.protocol !== "http:" && target.protocol !== "https:") return;
    if (target.hostname !== "127.0.0.1" && target.hostname !== "localhost") {
      external.add(request.url().slice(0, 140));
    }
  });

  const report = {
    engine: name,
    browserVersion: browser.version(),
    failures: [],
    consoleErrors,
    consoleMessages,
  };

  await signIn(page);
  log(name, "signed in");
  await page.evaluate(() => {
    window.location.hash = "#demo";
  });
  await page.getByRole("heading", { name: /Synthetic GIS Demonstration/ }).waitFor();

  try {
    await page.getByText("map ready").waitFor({ timeout: 25000 });
    report.mapReady = true;
  } catch {
    report.mapReady = false;
    report.failures.push("map engine did not report ready");
  }

  log(name, "demo open");
  report.warningVisible = (await page.getByTestId("synthetic-warning").count()) === 1;
  if (!report.warningVisible) report.failures.push("synthetic warning is missing");
  report.warningText = report.warningVisible
    ? await page.getByTestId("synthetic-warning").innerText()
    : "";

  // The registry is fetched after the engine starts; wait for the panel.
  await page.locator(".layer-item").first().waitFor({ timeout: 20000 });
  const toggles = page.getByRole("checkbox");
  report.layerCount = await toggles.count();
  if (report.layerCount !== 12) {
    report.failures.push(`expected 12 layers, found ${report.layerCount}`);
  }
  report.visibleByDefault = await page.locator(".layer-item input:checked").count();
  const provenance = page.locator("section:has(#provenance-heading) .provenance-item");
  report.provenanceItems = await provenance.count();
  report.derivedItems = await page
    .locator("section:has(#provenance-heading) .provenance-item .badge", { hasText: "derived" })
    .count();
  if (report.provenanceItems !== 12) {
    report.failures.push(`expected 12 provenance rows, found ${report.provenanceItems}`);
  }

  const canvas = page.locator(".maplibregl-canvas");
  report.canvas = await canvas.count();
  if (report.canvas === 0) report.failures.push("no WebGL canvas");
  await page.waitForTimeout(2500);

  // Toggle one source layer off and back on, and set opacity to 40%.
  log(name, "canvas present");
  const parcels = page.getByRole("checkbox", { name: /Land parcels/ });
  await parcels.uncheck();
  await page.waitForTimeout(400);
  report.toggledOff = !(await parcels.isChecked());
  await parcels.check();
  await page.waitForTimeout(400);
  const opacity = page.getByLabel(/Opacity for Land parcels/);
  await opacity.fill("40");
  await page.waitForTimeout(300);
  report.opacityValue = await page
    .locator(".layer-item", { hasText: "Land parcels" })
    .locator(".layer-item__opacity-value")
    .innerText();
  if (report.opacityValue !== "40%") report.failures.push("opacity did not update");

  // Reorder: move the zones layer up.
  const zonesItem = page.locator(".layer-item", { hasText: "Zones (staged source)" });
  await zonesItem.getByRole("button", { name: /Move .* up/ }).click();
  await page.waitForTimeout(300);
  report.reordered = true;

  // Feature inspection: click a few positions over the synthetic area until the
  // inspector shows attribute values. Re-read the box: the sidebar controls may
  // have scrolled the page.
  await page.locator(".maplibregl-canvas").scrollIntoViewIfNeeded();
  const box = await page.locator(".maplibregl-canvas").boundingBox();
  if (box) {
    let rows = 0;
    for (const [dx, dy] of [
      [100, 60],
      [0, 0],
      [-100, -60],
      [150, 80],
      [-60, 120],
      [200, -40],
      [0, 150],
    ]) {
      await page.mouse.click(box.x + box.width / 2 + dx, box.y + box.height / 2 + dy);
      await page.waitForTimeout(700);
      rows = await page.locator(".fact-row").count();
      if (rows > 0) break;
    }
    report.inspectorRows = rows;
    if (rows === 0) report.failures.push("feature inspector stayed empty");
    report.inspectorText = rows > 0
      ? (await page.locator("#feature-inspector-heading").locator("..").innerText()).slice(0, 400)
      : "";
    if (rows > 0) {
      report.inspectorShot = await elementShot(
        page,
        "section:has(#feature-inspector-heading)",
        path.join(QUALITY, "mission-016-feature-inspector.png"),
      );
    }
  }

  // Mission 016: the text alternative to the map. Select a layer in the feature
  // list, pick the first feature, and read its authoritative record.
  await page.locator("#feature-list-heading").scrollIntoViewIfNeeded();
  const featureButtons = page.locator(".feature-list__item");
  report.featureListCount = await featureButtons.count();
  if (report.featureListCount === 0) report.failures.push("feature list stayed empty");
  if (report.featureListCount > 0) {
    await featureButtons.first().focus();
    await featureButtons.first().click();
    await page.waitForTimeout(1200);
    report.keyboardSelection = await page
      .locator(".badge", { hasText: "authoritative record" })
      .count();
    if (report.keyboardSelection === 0) {
      report.failures.push("feature list did not open an authoritative record");
    }
    report.featureListShot = await elementShot(
      page,
      "section:has(#feature-list-heading)",
      path.join(QUALITY, "mission-016-feature-list.png"),
    );
  }

  // Mission 016: the delivery panel must report real tile activity.
  await page.locator("#delivery-heading").scrollIntoViewIfNeeded();
  await page.getByRole("checkbox", { name: /Survey samples/ }).check();
  try {
    await page.waitForFunction(
      () => document.querySelectorAll('[data-testid="delivery-tiles"] li').length > 0,
      undefined,
      { timeout: 20000 },
    );
  } catch {
    // recorded below as a failure
  }
  report.deliveryPanel = await page.locator("#delivery-heading").locator("..").innerText();
  report.deliveryTiles = await page.locator('[data-testid="delivery-tiles"] li').count();
  report.deliveryText = await page
    .locator('[data-testid="delivery-tiles"]')
    .innerText()
    .catch(() => "");
  if (report.deliveryTiles === 0) report.failures.push("delivery panel shows no tile activity");
  report.deliveryShot = await elementShot(
    page,
    "section:has(#delivery-heading)",
    path.join(QUALITY, "mission-016-delivery.png"),
  );

  // Reset view.
  await page.getByRole("button", { name: /Reset view/ }).click();
  await page.waitForTimeout(500);

  // Hide every derived layer to show the source-only state, then restore.
  const derivedTitles = [
    "Derived: dissolved zones",
    "Derived: parcels clipped to zone B",
    "Derived: parcels outside zone A",
    "Derived: 300 m observation buffers",
    "Derived: repaired geometry",
  ];
  for (const title of derivedTitles) {
    await page.getByRole("checkbox", { name: new RegExp(title) }).uncheck();
  }
  await page.waitForTimeout(600);
  await mkdir(QUALITY, { recursive: true });
  const sourceShot = path.join(QUALITY, "mission-016-demo-source-only.png");
  report.sourceOnlyShot = await shot(page, sourceShot);
  for (const title of derivedTitles) {
    await page.getByRole("checkbox", { name: new RegExp(title) }).check();
  }
  await page.waitForTimeout(800);

  log(name, "inspector done");
  report.violations = await axe(page);
  log(name, "axe done");
  if (report.violations.length) {
    report.failures.push(`axe violations: ${report.violations.length}`);
  }

  const shots = {
    map: "mission-016-demo-map.png",
    panel: "mission-016-layer-panel.png",
    inspector: "mission-016-feature-inspector.png",
    provenance: "mission-016-provenance.png",
  };
  report.mapShot = await shot(page, path.join(QUALITY, shots.map));
  report.panelShot = await elementShot(page, ".map-side", path.join(QUALITY, shots.panel));
  report.provenanceShot = await elementShot(
    page,
    "section:has(#provenance-heading)",
    path.join(QUALITY, shots.provenance),
  );

  // The completed jobs behind the derived layers, from the real API.
  log(name, "shots done");
  await page.evaluate(() => {
    window.location.hash = "#vector";
  });
  await page.getByRole("heading", { name: "Vector jobs" }).waitFor();
  await page.locator("#vector-jobs-heading").waitFor();
  try {
    await page
      .locator("section:has(#vector-jobs-heading) tbody tr")
      .first()
      .waitFor({ timeout: 15000 });
  } catch {
    // recorded below
  }
  await page.waitForTimeout(500);
  report.jobRows = await page.locator("section:has(#vector-jobs-heading) tbody tr").count();
  if (report.jobRows !== 5) {
    report.failures.push(`expected 5 vector jobs, found ${report.jobRows}`);
  }
  report.jobsShot = await shot(page, path.join(QUALITY, "mission-016-vector-jobs.png"));

  // The published demonstration version: adoption, provenance and findings.
  await page.evaluate(() => {
    window.location.hash = "#versions";
  });
  await page.getByRole("heading", { name: /Versions|Dataset versions/ }).waitFor();
  try {
    const datasetSelect = page.locator(".filters").getByLabel("Dataset").first();
    const option = await datasetSelect.evaluate((element) => {
      const found = [...element.options].find((item) => item.text.includes("Aster Vale"));
      return found ? found.value : null;
    });
    if (!option) throw new Error("Aster Vale dataset not listed");
    await datasetSelect.selectOption(option);
    const versionSelect = page.locator("select").nth(1);
    await versionSelect.waitFor();
    const versionValue = await versionSelect.evaluate((element) => {
      const found = [...element.options].find((item) => item.text.startsWith("demo-0001"));
      return found ? found.value : null;
    });
    if (!versionValue) throw new Error("demo-0001 is not listed");
    await versionSelect.selectOption(versionValue);
    await page.locator("#findings-heading").waitFor();
    report.versionPanel = true;
    report.versionVerdict = await page.locator("#version-overview-heading").locator("..").innerText();
    report.adoptionShot = await shot(page, path.join(QUALITY, "mission-016-adoption.png"));
    report.validationShot = await elementShot(
      page,
      "section:has(#findings-heading)",
      path.join(QUALITY, "mission-016-validation-findings.png"),
    );
    report.provenanceVersionShot = await elementShot(
      page,
      "section:has(#assets-heading)",
      path.join(QUALITY, "mission-016-derived-provenance.png"),
    );
    report.findingRows = await page.locator("section:has(#findings-heading) tbody tr").count();
  } catch (error) {
    report.versionPanel = false;
    report.failures.push(`versions panel: ${String(error).slice(0, 160)}`);
  }

  await page.evaluate(() => {
    window.location.hash = "#demo";
  });
  await page.getByRole("heading", { name: /Synthetic GIS Demonstration/ }).waitFor();
  await page.waitForTimeout(1200);
  if (box) {
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
    await page.waitForTimeout(500);
  }
  report.externalRequests = [...external];
  if (report.externalRequests.length) {
    report.failures.push(`external requests: ${report.externalRequests.length}`);
  }

  await browser.close();
  return report;
}

const reports = [];
for (const name of Object.keys(engines)) {
  try {
    reports.push(await runEngine(name));
  } catch (error) {
    reports.push({ engine: name, fatal: String(error).slice(0, 500) });
  }
}

await mkdir(QUALITY, { recursive: true });
const reportPath = path.join(QUALITY, "mission-016-browser.json");
await writeFile(reportPath, `${JSON.stringify(reports, null, 2)}\n`, "utf8");
for (const report of reports) {
  console.log(
    `${report.engine}: ${report.fatal ? `FATAL ${report.fatal}` : `ready=${report.mapReady} layers=${report.layerCount} visible=${report.visibleByDefault} jobs=${report.jobRows} rows=${report.inspectorRows} violations=${report.violations?.length} failures=${report.failures.length}`}`,
  );
  if (report.failures?.length) console.log(`  ${report.failures.join("; ")}`);
}
