/**
 * Map workspace cross-browser check (Mission 007).
 *
 * Runs the same journey in Chromium, Firefox and WebKit: sign in, open the map,
 * wait for the engine, check the layer controls, scan with axe, then test two
 * smaller viewports for horizontal overflow. Chromium also writes the
 * screenshots used in the report.
 *
 * Prerequisites: the API on 127.0.0.1:8000 and the dev server on 127.0.0.1:5173,
 * with the synthetic map fixture published in the local database.
 * Run: node scripts/check-map.mjs
 */

import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium, firefox, webkit } from "playwright";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BASE = process.env.TERRAMAP_WEB_URL ?? "http://127.0.0.1:5173";
const EMAIL = process.env.TERRAMAP_CHECK_EMAIL ?? "analyst@terramap.local";
const PASSWORD = process.env.TERRAMAP_CHECK_PASSWORD ?? "demo password 2026";
const SHOTS = path.join(HERE, "..", "..", "docs", "screenshots");
const QUALITY = path.join(HERE, "..", "..", "docs", "quality");

const axeSource = await readFile(
  path.join(HERE, "..", "node_modules", "axe-core", "axe.min.js"),
  "utf8",
);

const allEngines = { chromium, firefox, webkit };
const only = (process.env.TERRAMAP_ENGINES ?? "")
  .split(",")
  .map((name) => name.trim())
  .filter(Boolean);
const engines = Object.fromEntries(
  Object.entries(allEngines).filter(([name]) => only.length === 0 || only.includes(name)),
);

async function shot(page, file) {
  // WebGL screenshots occasionally fail under a software renderer; retry.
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

async function signIn(page) {
  await page.goto(`${BASE}/#overview`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("heading", { name: "Overview" }).waitFor();
}

async function setTheme(page, target) {
  const current = await page.evaluate(() => document.documentElement.dataset.theme);
  if (current === target) return current;
  await page.getByRole("button", { name: /switch to (light|dark) theme/i }).click();
  await page.waitForTimeout(700);
  return page.evaluate(() => document.documentElement.dataset.theme);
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

async function runEngine(name, { screenshots = false } = {}) {
  const browser = await engines[name].launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const consoleErrors = [];
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text().slice(0, 240);
    if (text.includes("401") && text.includes("Unauthorized")) return;
    consoleErrors.push(text);
  });
  page.on("pageerror", (error) => consoleErrors.push(String(error).slice(0, 240)));

  // No basemap provider may be contacted. Record every non-local request.
  const external = new Set();
  page.on("request", (request) => {
    const target = new URL(request.url());
    // Blob and data URLs are generated in the page; they have no host.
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
  };

  await signIn(page);
  await page.evaluate(() => {
    window.location.hash = "#map";
  });
  await page.getByRole("heading", { name: "Map Explorer" }).waitFor();

  try {
    await page.getByText("map ready").waitFor({ timeout: 25000 });
    report.mapReady = true;
  } catch {
    report.mapReady = false;
    report.failures.push("map engine did not report ready");
  }

  report.canvas = await page.locator(".maplibregl-canvas").count();
  if (report.canvas === 0) report.failures.push("no WebGL canvas");

  const toolbar = page.locator(".map-toolbar");
  report.controls = {
    navigation: await page.locator(".maplibregl-ctrl-zoom-in").count(),
    scaleBar: await page.locator(".maplibregl-ctrl-scale").count(),
    attribution: await page.locator(".maplibregl-ctrl-attrib").count(),
  };

  const toggle = page.getByRole("checkbox", { name: /SYNTHETIC demo grid/ });
  report.layerListed = (await toggle.count()) === 1;
  if (!report.layerListed) {
    report.failures.push("fixture layer is not listed");
  } else {
    report.layerVisible = await toggle.isChecked();
    if (!report.layerVisible) report.failures.push("fixture layer is not visible by default");
  }

  // Zoom in so the synthetic grid is inside the viewport, then read the
  // coordinate readout through a real pointer move over the canvas.
  for (let step = 0; step < 4; step += 1) {
    await toolbar.getByRole("button", { name: "Zoom in" }).click();
    await page.waitForTimeout(250);
  }
  report.zoomReadout = await page.getByTestId("zoom-readout").innerText();
  if (Number(report.zoomReadout) <= 1.4) report.failures.push("zoom change had no effect");

  const canvasBox = await page.locator(".maplibregl-canvas").boundingBox();
  if (canvasBox) {
    await page.mouse.move(canvasBox.x + canvasBox.width / 2, canvasBox.y + canvasBox.height / 2);
    await page.waitForTimeout(200);
    report.cursorReadout = await page.getByTestId("cursor-readout").innerText();
    if (!/[0-9]\.[0-9]{5}°/.test(report.cursorReadout)) {
      report.failures.push("cursor readout is empty");
    }
  }

  // Visibility and opacity.
  await toggle.uncheck();
  await page.waitForTimeout(300);
  await toggle.check();
  await page.waitForTimeout(300);
  const opacity = page.getByLabel(/Opacity for/);
  await opacity.fill("40");
  await page.waitForTimeout(200);
  report.opacityValue = await page.locator(".layer-item__opacity-value").first().innerText();
  if (report.opacityValue !== "40%") report.failures.push("opacity did not update");

  report.themeDark = await setTheme(page, "dark");
  await page.waitForTimeout(400);
  report.violationsDark = await axe(page);
  if (report.violationsDark.length) {
    report.failures.push(`axe violations (dark): ${report.violationsDark.length}`);
  }

  if (screenshots) {
    await mkdir(SHOTS, { recursive: true });
    // Put the pointer over the map so the coordinate readout is not empty.
    if (canvasBox) {
      await page.mouse.move(
        canvasBox.x + canvasBox.width / 2,
        canvasBox.y + canvasBox.height / 2,
      );
      await page.waitForTimeout(300);
    }
    if (!(await shot(page, path.join(SHOTS, "15-map-workspace.png")))) {
      report.failures.push("screenshot 15 failed");
    }
  }

  // Light theme.
  report.themeLight = await setTheme(page, "light");
  if (report.themeLight !== "light") report.failures.push("light theme did not apply");
  report.violationsLight = await axe(page);
  if (report.violationsLight.length) {
    report.failures.push(`axe violations (light): ${report.violationsLight.length}`);
  }
  if (screenshots) {
    if (!(await shot(page, path.join(SHOTS, "16-map-light.png")))) {
      report.failures.push("screenshot 16 failed");
    }
    await setTheme(page, "dark");
    if (!(await shot(page, path.join(SHOTS, "17-map-layer-controls.png")))) {
      report.failures.push("screenshot 17 failed");
    }
  }

  for (const viewport of [
    { label: "tablet", width: 820, height: 1000 },
    { label: "phone", width: 390, height: 844 },
  ]) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.waitForTimeout(400);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1,
    );
    report[`overflow_${viewport.label}`] = overflow;
    if (overflow) report.failures.push(`${viewport.label}: horizontal overflow`);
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
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      reports.push(await runEngine(name, { screenshots: name === "chromium" }));
      break;
    } catch (error) {
      const message = String(error).slice(0, 400);
      if (attempt === 2) {
        reports.push({ engine: name, attempts: 2, fatal: message });
      } else {
        console.log(`${name}: attempt 1 failed, retrying: ${message.slice(0, 120)}`);
      }
    }
  }
}

await mkdir(QUALITY, { recursive: true });
const reportPath = path.join(QUALITY, "mission-007-map-browsers.json");

// Separate runs are merged, so one engine can be checked at a time when the
// machine is under memory pressure.
let merged = [];
try {
  merged = JSON.parse(await readFile(reportPath, "utf8"));
} catch {
  merged = [];
}
for (const report of reports) {
  merged = merged.filter((entry) => entry.engine !== report.engine);
  merged.push(report);
}
const order = Object.keys(allEngines);
merged.sort((a, b) => order.indexOf(a.engine) - order.indexOf(b.engine));
await writeFile(reportPath, `${JSON.stringify(merged, null, 2)}\n`, "utf8");

for (const report of reports) {
  console.log(
    `${report.engine}: ${report.fatal ? `FATAL ${report.fatal}` : `ready=${report.mapReady} canvas=${report.canvas} layer=${report.layerListed} cursor=${report.cursorReadout ?? "?"} failures=${report.failures.length}`}`,
  );
  if (report.failures?.length) console.log(`  ${report.failures.join("; ")}`);
}
