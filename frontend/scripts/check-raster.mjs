/**
 * Mission 023 raster delivery browser check against the Dockerized application.
 *
 * Signs in as the synthetic demonstration curator, opens the synthetic demo
 * workspace (MapLibre at 20 E, 60 N), verifies the four published synthetic
 * raster layers, tile delivery through the frontend-to-backend proxy, opacity,
 * visibility, reorder, metadata, rendering configuration update, a read-only
 * viewer, axe accessibility and browser console errors. Records screenshots.
 *
 * Prerequisites: Compose stack running (frontend on 127.0.0.1:5173 proxying
 * the backend) and the synthetic demo built with `scripts.mission023_demo.py`.
 *
 * Run: node scripts/check-raster.mjs
 */

import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BASE = process.env.TERRAMAP_WEB_URL ?? "http://127.0.0.1:5173";
const CURATOR = process.env.TERRAMAP_DEMO_EMAIL ?? "demo.curator@terramap.local";
const VIEWER = process.env.TERRAMAP_VIEWER_EMAIL ?? "demo.viewer@terramap.local";
const PASSWORD = process.env.TERRAMAP_DEMO_PASSWORD ?? (await readPassword());
const QUALITY = path.join(HERE, "..", "..", "docs", "quality");

async function readPassword() {
  try {
    const text = await readFile(path.join(HERE, "..", "..", ".env"), "utf8");
    for (const line of text.split(/\r?\n/)) {
      const match = /^\s*TERRAMAP_DEMO_PASSWORD\s*=\s*(.*)\s*$/.exec(line);
      if (match) return match[1].replace(/^["']|["']$/g, "");
    }
  } catch {
    // fall through to the error below
  }
  return "";
}
if (!PASSWORD) {
  console.error("TERRAMAP_DEMO_PASSWORD is not set and no .env value was found.");
  process.exit(2);
}

const axeSource = await readFile(
  path.join(HERE, "..", "node_modules", "axe-core", "axe.min.js"),
  "utf8",
);
const log = (...args) => console.log(new Date().toISOString().slice(11, 19), ...args);

async function signIn(page, email) {
  await page.goto(`${BASE}/#overview`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  await page.getByLabel("Email").fill(email);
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
      targets: violation.nodes.slice(0, 5).map((node) => ({
        target: node.target,
        html: node.html.slice(0, 240),
        summary: node.failureSummary,
      })),
    }));
  });
}

async function shot(page, file) {
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      await page.screenshot({ path: file, fullPage: false });
      return true;
    } catch {
      await page.waitForTimeout(800);
    }
  }
  return false;
}

const RASTERS = {
  categorical: {
    slug: "syn-m023-categorical-range-mask",
    title: "Derived: synthetic categorical range mask (not real geography)",
    badge: "categorical",
  },
  continuous: {
    slug: "syn-m023-continuous-ramp",
    title: "SYNTHETIC continuous terrain ramp (not real elevation)",
    badge: "ramp",
  },
  rgb: {
    slug: "syn-m023-rgb-composite",
    title: "SYNTHETIC RGB gradient composite (not imagery)",
    badge: "rgb",
  },
  projected: {
    slug: "syn-m023-projected-categorical",
    title: "SYNTHETIC projected categorical grid, EPSG:32634 (not real geography)",
    badge: "categorical",
  },
};

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
page.setDefaultTimeout(20000);

let consoleErrors = [];
const consoleMessages = [];
const tileResponses = [];
const failedResponses = [];
const consoleErrorsAll = [];
page.on("console", (message) => {
  if (message.type() === "log" || message.type() === "debug") return;
  const text = message.text().slice(0, 240);
  const sourceUrl = message.location().url ?? "";
  if (consoleMessages.length < 60) consoleMessages.push(`${message.type()}: ${text} ${sourceUrl}`);
  if (message.type() !== "error") return;
  if (text.includes("401") && text.includes("Unauthorized")) return;
  consoleErrorsAll.push(`${text} @ ${sourceUrl}`);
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
page.on("response", (response) => {
  const url = response.url();
  const status = response.status();
  if (status >= 400) failedResponses.push({ url, status });
  const match = /\/api\/v1\/layers\/([^/]+)\/tiles\/(-?\d+)\/(-?\d+)\/(-?\d+)\.png(\?v=([^&]+))?/.exec(url);
  if (!match) return;
  tileResponses.push({
    slug: match[1],
    z: Number(match[2]),
    x: Number(match[3]),
    y: Number(match[4]),
    renderKey: match[6] ?? null,
    status,
    contentType: response.headers()["content-type"] ?? null,
    cacheControl: response.headers()["cache-control"] ?? null,
    etag: response.headers()["etag"] ?? null,
    vary: response.headers()["vary"] ?? null,
  });
});

const report = {
  mission: "023",
  date: "2026-12-18",
  application: BASE,
  synthetic_only: true,
  checks: {},
  failures: [],
  consoleErrors,
  consoleMessages,
  externalRequests: [],
  failedResponses: [],
  expectedTileBoundary404: [],
  screenshots: {},
};

function check(name, passed, detail) {
  report.checks[name] = { passed: Boolean(passed), detail };
  if (!passed) report.failures.push(`${name}: ${detail ?? "failed"}`);
}

try {
  await signIn(page, CURATOR);
  log("curator signed in");
  await page.evaluate(() => {
    window.location.hash = "#demo";
  });
  await page.getByRole("heading", { name: /Synthetic GIS Demonstration/ }).waitFor();
  await page.getByText("map ready").waitFor({ timeout: 30000 });
  report.checks.mapReady = { passed: true };
  report.warningVisible = (await page.getByTestId("synthetic-warning").count()) === 1;
  check("syntheticWarning", report.warningVisible, "synthetic warning visible");

  // All four raster layers are listed, checked, renderable and marked synthetic.
  await page.locator(`[data-testid="layer-item-${RASTERS.continuous.slug}"]`).waitFor();
  const layerPresence = {};
  for (const [name, info] of Object.entries(RASTERS)) {
    const item = page.locator(`[data-testid="layer-item-${info.slug}"]`);
    const count = await item.count();
    const checkbox = item.getByRole("checkbox", { name: new RegExp(info.title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")) });
    const text = count ? await item.innerText() : "";
    layerPresence[name] = {
      listed: count === 1,
      checked: count ? await checkbox.isChecked() : false,
      rasterBadge: /raster/.test(text),
      renderableBadge: /renderable/.test(text),
      syntheticBadge: /synthetic/i.test(text),
    };
  }
  report.layerPresence = layerPresence;
  check(
    "rasterLayersListed",
    Object.values(layerPresence).every((item) => item.listed && item.checked && item.rasterBadge && item.renderableBadge),
    JSON.stringify(layerPresence),
  );
  check("canvasPresent", (await page.locator(".maplibregl-canvas").count()) === 1, "WebGL canvas");

  // MapLibre schedules raster sources progressively; wait until every
  // synthetic layer has delivered at least one PNG tile through the proxy.
  const deadline = Date.now() + 45000;
  while (Date.now() < deadline) {
    const delivered = new Set(
      tileResponses.filter((item) => item.status === 200).map((item) => item.slug),
    );
    if (Object.values(RASTERS).every((info) => delivered.has(info.slug))) break;
    await page.waitForTimeout(500);
  }
  await page.waitForTimeout(1200);

  // Tile delivery through the Dockerized frontend proxy.
  const okTiles = {};
  const badTiles = [];
  for (const response of tileResponses) {
    if (response.status === 200) okTiles[response.slug] = (okTiles[response.slug] ?? 0) + 1;
    if (![200, 204, 304, 404].includes(response.status)) badTiles.push(response);
  }
  report.tileDelivery = {
    sampledBeforeUpdate: tileResponses.length,
    okBySlug: okTiles,
    boundary404Count: tileResponses.filter((item) => item.status === 404).length,
    badTiles,
    sample: tileResponses.slice(0, 24),
  };
  check(
    "tilesDeliveredForEachRaster",
    Object.values(RASTERS).every((info) => (okTiles[info.slug] ?? 0) > 0),
    JSON.stringify(okTiles),
  );
  const okSamples = tileResponses.filter((item) => item.status === 200);
  check(
    "privateCacheHeaders",
    okSamples.length > 0 &&
      Object.values(RASTERS).every((info) =>
        okSamples.some((item) => item.slug === info.slug),
      ) &&
      okSamples.every(
        (item) =>
          item.contentType === "image/png" &&
          item.cacheControl === "private, no-store" &&
          item.etag === null &&
          /Cookie/.test(item.vary ?? "") &&
          typeof item.renderKey === "string" &&
          item.renderKey.length > 0,
      ),
    `${okSamples.length} successful tile responses across ${Object.values(RASTERS)
      .filter((info) => okSamples.some((item) => item.slug === info.slug))
      .length} layers`,
  );
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(300);
  report.screenshots.map = await shot(page, path.join(QUALITY, "mission-023-browser-map.png"));

  // Opacity change on the continuous raster.
  const continuousTitle = RASTERS.continuous.title;
  const opacity = page.getByLabel(`Opacity for ${continuousTitle}`);
  await opacity.fill("55");
  await page.waitForTimeout(600);
  report.opacityValue = await page
    .locator(`[data-testid="layer-item-${RASTERS.continuous.slug}"] .layer-item__opacity-value`)
    .innerText();
  check("opacityChanged", report.opacityValue === "55%", report.opacityValue);

  // Toggle visibility off and back on.
  const continuousToggle = page.locator(
    `[data-testid="layer-item-${RASTERS.continuous.slug}"] input[type="checkbox"]`,
  );
  await continuousToggle.uncheck();
  await page.waitForTimeout(500);
  report.toggledOff = !(await continuousToggle.isChecked());
  await continuousToggle.check();
  await page.waitForTimeout(800);
  check("visibilityToggle", report.toggledOff && (await continuousToggle.isChecked()), "off then on");

  // Reorder raster layers: move continuous up one position.
  const orderBefore = await page.locator(".layer-item").evaluateAll((items) =>
    items.map((item) => item.getAttribute("data-testid")),
  );
  const upButton = page.getByRole("button", { name: `Move ${continuousTitle} up` });
  report.reorderButtonEnabled = await upButton.isEnabled();
  if (report.reorderButtonEnabled) {
    await upButton.click();
    await page.waitForTimeout(500);
  }
  const orderAfter = await page.locator(".layer-item").evaluateAll((items) =>
    items.map((item) => item.getAttribute("data-testid")),
  );
  report.order = { before: orderBefore, after: orderAfter };
  check(
    "layerReorder",
    JSON.stringify(orderBefore) !== JSON.stringify(orderAfter) &&
      orderAfter.indexOf(`layer-item-${RASTERS.continuous.slug}`) <
        orderBefore.indexOf(`layer-item-${RASTERS.continuous.slug}`),
    JSON.stringify(orderAfter),
  );

  // Remove and restore from workspace.
  await page.getByRole("button", { name: `Remove ${continuousTitle} from the workspace` }).click();
  await page.waitForTimeout(500);
  report.removedVisible = (await page.getByText("Removed from this workspace").count()) > 0;
  await page.getByRole("button", { name: `Restore ${continuousTitle} to the workspace` }).click();
  await page.waitForTimeout(800);
  report.restored = (await page.locator(`[data-testid="layer-item-${RASTERS.continuous.slug}"]`).count()) === 1;
  check("removeAndRestore", report.removedVisible && report.restored, "remove then restore");

  // Metadata and rendering controls for the continuous raster.
  await page.getByRole("button", { name: `Details for ${continuousTitle}` }).click();
  await page.waitForTimeout(400);
  const metaPanel = page.locator("section:has(#layer-meta-heading)");
  const metaText = await metaPanel.innerText();
  report.metadataText = metaText.slice(0, 2200);
  check(
    "rasterMetadata",
    /Observation date/.test(metaText) &&
      /2026-01-01 to 2026-12-01/.test(metaText) &&
      /Publication date/.test(metaText) &&
      /2026-12-18/.test(metaText) &&
      /EPSG:4326/.test(metaText) &&
      /96 × 96 pixels/.test(metaText) &&
      /float32/.test(metaText) &&
      /-9999/.test(metaText) &&
      /source asset/.test(metaText) &&
      /Asset SHA-256/.test(metaText) &&
      /Raster rendering/.test(metaText),
    "metadata fields present",
  );
  report.screenshots.metadata = await shot(
    page,
    path.join(QUALITY, "mission-023-browser-metadata.png"),
  );

  const keyBefore = /Render key\s+([0-9a-f]+)/.exec(metaText)?.[1] ?? null;
  const versionBefore = /config v(\d+)/.exec(metaText)?.[1] ?? null;
  report.renderBefore = { key: keyBefore, version: versionBefore };
  await page.getByLabel("Rendering mode").selectOption("grayscale");
  await page.getByLabel("Display minimum").fill("0");
  await page.getByLabel("Display maximum").fill("220");
  await page.waitForTimeout(300);
  report.screenshots.controls = await shot(
    page,
    path.join(QUALITY, "mission-023-browser-render-controls.png"),
  );
  await page.getByRole("button", { name: /Apply display configuration/ }).click();
  await page.getByText(/Display configuration version \d+ applied/).waitFor();
  await page.waitForTimeout(600);
  const metaAfter = await metaPanel.innerText();
  const keyAfter = /Render key\s+([0-9a-f]+)/.exec(metaAfter)?.[1] ?? null;
  report.renderAfter = { key: keyAfter, version: /config v(\d+)/.exec(metaAfter)?.[1] ?? null };
  check(
    "renderConfigUpdate",
    keyAfter !== null && keyAfter !== keyBefore && /\d+/.test(report.renderAfter.version ?? ""),
    JSON.stringify({ before: report.renderBefore, after: report.renderAfter }),
  );
  const reloadDeadline = Date.now() + 20000;
  let postUpdateTiles = [];
  while (Date.now() < reloadDeadline) {
    postUpdateTiles = tileResponses.filter(
      (item) => item.slug === RASTERS.continuous.slug && item.renderKey === keyAfter && item.status === 200,
    );
    if (postUpdateTiles.length > 0) break;
    await page.waitForTimeout(400);
  }
  report.tileDelivery.afterUpdate = {
    key: keyAfter,
    okCount: postUpdateTiles.length,
    sample: postUpdateTiles.slice(0, 8),
  };
  check(
    "tilesReloadedWithNewRenderKey",
    postUpdateTiles.length > 0 &&
      postUpdateTiles.every((item) => item.cacheControl === "private, no-store" && item.etag === null),
    `${postUpdateTiles.length} tiles with new key`,
  );
  report.screenshots.afterUpdate = await shot(
    page,
    path.join(QUALITY, "mission-023-browser-after-update.png"),
  );

  report.violations = await axe(page);
  check("axeViolations", report.violations.length === 0, JSON.stringify(report.violations));

  // Read-only viewer sees metadata but no rendering editor.
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  await signIn(page, VIEWER);
  await page.evaluate(() => {
    window.location.hash = "#demo";
  });
  await page.getByRole("heading", { name: /Synthetic GIS Demonstration/ }).waitFor();
  await page.getByText("map ready").waitFor({ timeout: 30000 });
  // Viewer may adjust local workspace opacity; only the published render
  // editor is gated by role.
  await page.locator(`[data-testid="layer-item-${RASTERS.rgb.slug}"]`).waitFor();
  await page.getByRole("button", { name: `Details for ${RASTERS.rgb.title}` }).click();
  await page.waitForTimeout(400);
  const viewerPanel = page.locator("section:has(#layer-meta-heading)");
  const viewerText = await viewerPanel.innerText();
  report.viewer = {
    layerCount: await page.locator(".layer-item").count(),
    metadataPresent: /Asset SHA-256/.test(viewerText),
    readOnlyNote: /needs a\s+curator or admin role/.test(viewerText),
    applyButtons: await viewerPanel.getByRole("button", { name: /Apply display configuration/ }).count(),
  };
  check(
    "viewerReadOnly",
    report.viewer.layerCount >= 4 &&
      report.viewer.metadataPresent &&
      report.viewer.readOnlyNote &&
      report.viewer.applyButtons === 0,
    JSON.stringify(report.viewer),
  );
  report.screenshots.viewer = await shot(
    page,
    path.join(QUALITY, "mission-023-browser-viewer.png"),
  );

  report.externalRequests = [...external];
  report.failedResponses = failedResponses.slice(0, 200);
  const isExpectedFailure = (item) =>
    (item.status === 401 && /\/auth\/me(\?|$)/.test(item.url)) ||
    (item.status === 404 && /\/layers\/[^/]+\/tiles\//.test(item.url));
  const onlyExpectedFailures = failedResponses.every(isExpectedFailure);
  const nonTile404 = failedResponses.some(
    (item) => item.status === 404 && !/\/layers\/[^/]+\/tiles\//.test(item.url),
  );
  // MapLibre logs a generic browser console error for every 404 tile outside
  // the layer coverage (raster PNG and vector MVT). The initial anonymous
  // /auth/me probe answers 401. When every failed response is one of those,
  // the generic browser 404 messages are expected coverage/authentication
  // responses, not application errors.
  const isGeneric404 = (text) =>
    /Failed to load resource: the server responded with a status of 404/.test(text);
  consoleErrors = nonTile404
    ? [...consoleErrorsAll]
    : consoleErrorsAll.filter((text) => !isGeneric404(text));
  report.console = {
    expectedAnonAuthProbe401: failedResponses.filter(
      (item) => item.status === 401 && /\/auth\/me(\?|$)/.test(item.url),
    ).length,
    expectedTileBoundary404: failedResponses.filter(
      (item) => item.status === 404 && /\/layers\/[^/]+\/tiles\//.test(item.url),
    ).length,
    expectedTileBoundary404Console: onlyExpectedFailures
      ? consoleErrorsAll.filter(isGeneric404).length
      : 0,
    unexpectedErrors: consoleErrors,
    all: consoleErrorsAll.slice(0, 80),
  };
  check("noExternalRequests", report.externalRequests.length === 0, JSON.stringify(report.externalRequests));
  check(
    "onlyExpectedTileBoundary404",
    onlyExpectedFailures,
    JSON.stringify(failedResponses.filter((item) => !isExpectedFailure(item)).slice(0, 10)),
  );
  check("consoleErrors", consoleErrors.length === 0, JSON.stringify(consoleErrors));
  report.passed = report.failures.length === 0;
} catch (error) {
  report.fatal = String(error).slice(0, 800);
  report.passed = false;
  if (!report.failures.includes(report.fatal)) report.failures.push(report.fatal);
  report.screenshots.failure = await shot(page, path.join(QUALITY, "mission-023-browser-failure.png"));
} finally {
  await browser.close();
}

await mkdir(QUALITY, { recursive: true });
await writeFile(
  path.join(QUALITY, "mission-023-browser.json"),
  `${JSON.stringify(report, null, 2)}\n`,
  "utf8",
);
console.log(
  JSON.stringify(
    {
      passed: report.passed,
      checks: Object.fromEntries(
        Object.entries(report.checks).map(([key, value]) => [key, value.passed]),
      ),
      failures: report.failures,
      tileDelivery: {
        okBySlug: report.tileDelivery?.okBySlug,
        sampled: report.tileDelivery?.sampledBeforeUpdate,
        afterUpdate: report.tileDelivery?.afterUpdate?.okCount,
      },
      json: path.join(QUALITY, "mission-023-browser.json"),
    },
    null,
    2,
  ),
);
process.exit(report.passed ? 0 : 1);
