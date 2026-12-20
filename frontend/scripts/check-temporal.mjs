/**
 * Mission 024 temporal comparison browser check against the Dockerized app.
 *
 * Signs in as the synthetic demonstration curator, opens the synthetic demo
 * workspace, selects the Mission 024 land-cover temporal series, verifies the
 * timeline, the deliberate 2023 gap, explicit A/B comparison in one shared
 * MapLibre workspace, private tile delivery through the frontend proxy, the
 * shared-rendering warning and "Apply A display configuration to B" action, a
 * real temporal transition job through the UI/worker, accessibility and a
 * read-only viewer. Records screenshots.
 *
 * Prerequisites: Compose stack running and the synthetic demo built with
 * `python -m scripts.mission024_demo --reset` inside the backend container.
 *
 * Run from frontend/: node scripts/check-temporal.mjs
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

const DATASET = "syn-24-land-cover";
const LAND_LAYERS = {
  2021: "syn-m024-land-cover-2021",
  2022: "syn-m024-land-cover-2022",
  2024: "syn-m024-land-cover-2024",
  2025: "syn-m024-land-cover-2025",
};

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
const page = await context.newPage();
page.setDefaultTimeout(25000);

let consoleErrors = [];
const consoleMessages = [];
const tileResponses = [];
const failedResponses = [];
const consoleErrorsAll = [];
page.on("console", (message) => {
  if (message.type() === "log" || message.type() === "debug") return;
  const text = message.text().slice(0, 260);
  const sourceUrl = message.location().url ?? "";
  if (consoleMessages.length < 80) consoleMessages.push(`${message.type()}: ${text} ${sourceUrl}`);
  if (message.type() !== "error") return;
  if (text.includes("401") && text.includes("Unauthorized")) return;
  consoleErrorsAll.push(`${text} @ ${sourceUrl}`);
});
page.on("pageerror", (error) => consoleErrors.push(String(error).slice(0, 260)));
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
  mission: "024",
  date: "2026-12-19",
  application: BASE,
  synthetic_only: true,
  checks: {},
  failures: [],
  consoleErrors,
  consoleMessages,
  externalRequests: [],
  failedResponses: [],
  screenshots: {},
};

function check(name, passed, detail) {
  report.checks[name] = { passed: Boolean(passed), detail };
  if (!passed) report.failures.push(`${name}: ${detail ?? "failed"}`);
}

async function openDemo(page) {
  await page.evaluate(() => {
    window.location.hash = "#demo";
  });
  await page.getByRole("heading", { name: /Synthetic GIS Demonstration/ }).waitFor();
  await page.getByText("map ready").waitFor({ timeout: 35000 });
}

async function selectLandCover(page) {
  const panel = page.locator("section.temporal-panel");
  await panel.waitFor();
  await panel.locator(`select[aria-label="Temporal dataset"] option[value="${DATASET}"]`).waitFor({ state: "attached" });
  await panel.getByLabel("Temporal dataset").selectOption(DATASET);
  await panel
    .getByRole("button", { name: /Show observation 2021-01-01 to 2021-12-31 version 2021/ })
    .waitFor();
  return panel;
}

try {
  await signIn(page, CURATOR);
  log("curator signed in");
  await openDemo(page);
  await page.locator(".maplibregl-canvas").waitFor();
  report.checks.canvasPresent = { passed: (await page.locator(".maplibregl-canvas").count()) === 1 };
  report.checks.syntheticWarning = {
    passed: (await page.getByTestId("synthetic-warning").count()) === 1,
  };

  let panel = await selectLandCover(page);
  log("land-cover temporal dataset selected");
  const timelineButtons = panel.locator(".temporal-timeline__item");
  const timelineLabels = await timelineButtons.allInnerTexts();
  report.timeline = {
    buttons: await timelineButtons.count(),
    labels: timelineLabels.map((text) => text.replace(/\s+/g, " ").trim()),
    gapText: await panel.getByLabel("Missing observations").innerText(),
  };
  check(
    "timelineFourPeriodsAndGap",
    report.timeline.buttons === 4 &&
      /2021/.test(report.timeline.labels[0]) &&
      /2022/.test(report.timeline.labels[1]) &&
      /2024/.test(report.timeline.labels[2]) &&
      /2025/.test(report.timeline.labels[3]) &&
      /No observation for 2023/.test(report.timeline.gapText) &&
      !report.timeline.labels.some((label) => /2023/.test(label)),
    JSON.stringify(report.timeline),
  );
  const identityText = await panel.locator(".temporal-identity").innerText();
  const panelText = await panel.innerText();
  check(
    "syntheticIdentityAndDates",
    /Synthetic fixture/.test(identityText) &&
      /2021-01-01 to 2021-12-31/.test(panelText) &&
      /Publication date/.test(panelText) &&
      /2022-03-01|2023-03-01|2025-03-01|2026-03-01/.test(panelText),
    `${identityText.slice(0, 200)} | dates present=${/Publication date/.test(panelText)}`,
  );

  // Timeline selection activates only the selected observation's layer.
  await panel.getByRole("button", { name: /Show observation 2024-01-01 to 2024-12-31 version 2024/ }).click();
  await page.waitForTimeout(900);
  const visibility = {};
  for (const [year, slug] of Object.entries(LAND_LAYERS)) {
    visibility[year] = await page
      .locator(`[data-testid="layer-item-${slug}"] input[type="checkbox"]`)
      .isChecked();
  }
  report.timelineVisibility = visibility;
  check(
    "timelineSwitchesSingleObservation",
    visibility[2024] === true &&
      visibility[2021] === false &&
      visibility[2022] === false &&
      visibility[2025] === false,
    JSON.stringify(visibility),
  );

  // Explicit A/B comparison in one shared MapLibre workspace.
  await panel.getByRole("checkbox", { name: "Compare two observation versions" }).check();
  await panel.getByLabel("Earlier observation (A)", { exact: true }).selectOption({ label: "2021-01-01 to 2021-12-31 — 2021" });
  await panel.getByLabel("Later observation (B)", { exact: true }).selectOption({ label: "2025-01-01 to 2025-12-31 — 2025" });
  const compareText = await panel.locator("section[aria-label='Compare two observations']").innerText();
  report.comparison = {
    text: compareText.slice(0, 900),
    sharedInitially: /Shared rendering:\s*yes/.test(compareText),
    canvases: await page.locator(".maplibregl-canvas").count(),
  };
  check(
    "comparisonExplicitVersionsSharedRendering",
    /Comparing A:\s*2021/.test(compareText) &&
      /B:\s*2025/.test(compareText) &&
      /shared between before and after views/.test(compareText) &&
      report.comparison.sharedInitially &&
      report.comparison.canvases === 1,
    JSON.stringify(report.comparison),
  );
  await panel.getByRole("button", { name: "Show both" }).click();
  await page.waitForTimeout(900);
  const bothVisibility = {};
  for (const [year, slug] of Object.entries(LAND_LAYERS)) {
    bothVisibility[year] = await page
      .locator(`[data-testid="layer-item-${slug}"] input[type="checkbox"]`)
      .isChecked();
  }
  report.comparison.bothVisibility = bothVisibility;
  check(
    "comparisonShowsBothObservations",
    bothVisibility[2021] === true &&
      bothVisibility[2025] === true &&
      bothVisibility[2022] === false &&
      bothVisibility[2024] === false,
    JSON.stringify(bothVisibility),
  );

  const tileDeadline = Date.now() + 20000;
  while (Date.now() < tileDeadline) {
    const okSlugs = new Set(tileResponses.filter((item) => item.status === 200).map((item) => item.slug));
    if (okSlugs.has(LAND_LAYERS[2021]) && okSlugs.has(LAND_LAYERS[2025])) break;
    await page.waitForTimeout(400);
  }
  const okTiles = tileResponses.filter((item) => item.status === 200);
  const okSlugs = new Set(okTiles.map((item) => item.slug));
  report.tileDelivery = {
    sampled: tileResponses.length,
    okBySlug: Object.fromEntries(
      Object.values(LAND_LAYERS).map((slug) => [
        slug,
        okTiles.filter((item) => item.slug === slug).length,
      ]),
    ),
    sample: okTiles.slice(0, 12),
  };
  check(
    "temporalPrivateTilesDelivered",
    okSlugs.has(LAND_LAYERS[2021]) &&
      okSlugs.has(LAND_LAYERS[2025]) &&
      okTiles
        .filter((item) => item.slug.startsWith("syn-m024-"))
        .every(
          (item) =>
            item.contentType === "image/png" &&
            item.cacheControl === "private, no-store" &&
            item.etag === null &&
            /Cookie/.test(item.vary ?? "") &&
            typeof item.renderKey === "string" &&
            item.renderKey.length > 0,
        ),
    JSON.stringify(report.tileDelivery.okBySlug),
  );

  await panel.scrollIntoViewIfNeeded();
  await page.waitForTimeout(300);
  report.screenshots.timeline = await shot(page, path.join(QUALITY, "mission-024-browser-timeline.png"));

  // Force a rendering mismatch on the later layer via the real render API,
  // reload, and use the UI's "Apply A display configuration to B" action.
  const changedStatus = await page.evaluate(async () => {
    const layer = await (await fetch("/api/v1/layers/syn-m024-land-cover-2025")).json();
    const config = JSON.parse(JSON.stringify(layer.render.config));
    config.categories = config.categories.slice(0, 4);
    const csrf = document.cookie
      .split("; ")
      .find((part) => part.startsWith("terramap_csrf="))
      ?.split("=")[1];
    const response = await fetch("/api/v1/layers/syn-m024-land-cover-2025/render", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": decodeURIComponent(csrf ?? "") },
      body: JSON.stringify({ config }),
    });
    return response.status;
  });
  report.sharedRendering = { changeStatus: changedStatus };
  check("changedLaterRenderingForApplyTest", changedStatus === 200, String(changedStatus));
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: /Synthetic GIS Demonstration/ }).waitFor();
  await page.getByText("map ready").waitFor({ timeout: 35000 });
  panel = await selectLandCover(page);
  await panel.getByRole("checkbox", { name: "Compare two observation versions" }).check();
  const mismatchText = await panel.locator("section[aria-label='Compare two observations']").innerText();
  report.sharedRendering.differsText = mismatchText.slice(0, 700);
  check("sharedRenderingWarningShown", /Shared rendering:\s*no/.test(mismatchText), mismatchText.slice(0, 300));
  await panel.getByRole("button", { name: "Apply A display configuration to B" }).click();
  await panel
    .getByText(/Applied the earlier observation's display configuration to 1 later layer/)
    .waitFor({ timeout: 15000 });
  await page.waitForTimeout(600);
  const sharedText = await panel.locator("section[aria-label='Compare two observations']").innerText();
  report.sharedRendering.afterApplyText = sharedText.slice(0, 700);
  check(
    "sharedRenderingAppliedAndMatched",
    /Shared rendering:\s*yes/.test(sharedText) &&
      !/Apply A display configuration to B/.test(sharedText),
    sharedText.slice(0, 300),
  );

  // Run a real land-cover transition job through the UI and real worker.
  await panel.getByLabel("Job earlier observation (A)").selectOption({ label: "2024-01-01 to 2024-12-31 — 2024" });
  await panel.getByLabel("Job later observation (B)").selectOption({ label: "2025-01-01 to 2025-12-31 — 2025" });
  await panel.getByRole("button", { name: "Run temporal analysis" }).click();
  await panel.getByText(/Result: Land-cover transition and area balance/).waitFor({ timeout: 40000 });
  report.jobResult = {
    text: (await panel.locator(".temporal-job").innerText()).slice(0, 3000),
  };
  report.jobResult.succeeded = /succeeded/i.test(report.jobResult.text);
  report.jobResult.matrix = /Class-to-class transition matrix/.test(report.jobResult.text);
  report.jobResult.area = /valid area/i.test(report.jobResult.text);
  report.jobResult.reconciliation = /area_conservation passed/.test(report.jobResult.text);
  report.jobResult.download = (await panel.getByRole("button", { name: "Download result JSON" }).count()) === 1;
  check(
    "temporalJobThroughUi",
    report.jobResult.succeeded &&
      report.jobResult.matrix &&
      report.jobResult.area &&
      report.jobResult.reconciliation &&
      report.jobResult.download,
    JSON.stringify({
      succeeded: report.jobResult.succeeded,
      matrix: report.jobResult.matrix,
      area: report.jobResult.area,
      reconciliation: report.jobResult.reconciliation,
      download: report.jobResult.download,
    }),
  );
  await panel.locator(".temporal-job").scrollIntoViewIfNeeded();
  report.screenshots.result = await shot(page, path.join(QUALITY, "mission-024-browser-result.png"));

  // Run temporal statistics through the same UI on the continuous series.
  await panel.getByLabel("Temporal dataset").selectOption("syn-24-continuous");
  await panel
    .getByRole("button", { name: /Show observation 2021-01-01 to 2021-12-31 version 2021/ })
    .waitFor();
  await panel.getByLabel("Temporal operation").selectOption("temporal_statistics");
  await panel.getByRole("button", { name: "Run temporal analysis" }).click();
  await panel.getByText(/Result: Temporal statistics and trend/).waitFor({ timeout: 40000 });
  const statsJobText = await panel.locator(".temporal-job").innerText();
  report.statsResult = {
    text: statsJobText.slice(0, 1800),
    observedValues: /Observed values and calculated statistics/.test(statsJobText),
    trend: /Estimated trend/.test(statsJobText),
    succeeded: /succeeded/i.test(statsJobText),
  };
  check(
    "temporalStatisticsThroughUi",
    report.statsResult.succeeded && report.statsResult.observedValues && report.statsResult.trend,
    JSON.stringify({
      succeeded: report.statsResult.succeeded,
      observedValues: report.statsResult.observedValues,
      trend: report.statsResult.trend,
    }),
  );

  report.screenshots.map = await shot(page, path.join(QUALITY, "mission-024-browser-map.png"));
  report.violations = await axe(page);
  check("axeViolations", report.violations.length === 0, JSON.stringify(report.violations));

  // Read-only viewer: timeline/comparison visible, no job form.
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  await signIn(page, VIEWER);
  await openDemo(page);
  panel = await selectLandCover(page);
  await panel.getByRole("checkbox", { name: "Compare two observation versions" }).check();
  const viewerText = await panel.innerText();
  report.viewer = {
    timelineButtons: await panel.locator(".temporal-timeline__item").count(),
    compareVisible: /Comparing A:/.test(viewerText),
    readOnlyJobNote: /Creating temporal jobs needs a curator or admin role/.test(viewerText),
    runButton: await panel.getByRole("button", { name: "Run temporal analysis" }).count(),
    applyButton: await panel.getByRole("button", { name: "Apply A display configuration to B" }).count(),
  };
  check(
    "viewerReadOnlyTemporal",
    report.viewer.timelineButtons === 4 &&
      report.viewer.compareVisible &&
      report.viewer.readOnlyJobNote &&
      report.viewer.runButton === 0,
    JSON.stringify(report.viewer),
  );
  await panel.scrollIntoViewIfNeeded();
  report.screenshots.viewer = await shot(page, path.join(QUALITY, "mission-024-browser-viewer.png"));

  report.externalRequests = [...external];
  report.failedResponses = failedResponses.slice(0, 200);
  const isExpectedFailure = (item) =>
    (item.status === 401 && /\/auth\/me(\?|$)/.test(item.url)) ||
    (item.status === 404 && /\/layers\/[^/]+\/tiles\//.test(item.url));
  const onlyExpectedFailures = failedResponses.every(isExpectedFailure);
  const nonTile404 = failedResponses.some(
    (item) => item.status === 404 && !/\/layers\/[^/]+\/tiles\//.test(item.url),
  );
  const isGeneric404 = (text) =>
    /Failed to load resource: the server responded with a status of 404/.test(text);
  consoleErrors = nonTile404 ? [...consoleErrorsAll] : consoleErrorsAll.filter((text) => !isGeneric404(text));
  report.console = {
    expectedAnonAuthProbe401: failedResponses.filter(
      (item) => item.status === 401 && /\/auth\/me(\?|$)/.test(item.url),
    ).length,
    expectedTileBoundary404: failedResponses.filter(
      (item) => item.status === 404 && /\/layers\/[^/]+\/tiles\//.test(item.url),
    ).length,
    unexpectedErrors: consoleErrors,
    all: consoleErrorsAll.slice(0, 100),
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
  report.fatal = String(error).slice(0, 1200);
  report.passed = false;
  if (!report.failures.includes(report.fatal)) report.failures.push(report.fatal);
  report.screenshots.failure = await shot(page, path.join(QUALITY, "mission-024-browser-failure.png"));
} finally {
  await browser.close();
}

await mkdir(QUALITY, { recursive: true });
await writeFile(
  path.join(QUALITY, "mission-024-browser.json"),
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
      screenshots: report.screenshots,
      json: path.join(QUALITY, "mission-024-browser.json"),
    },
    null,
    2,
  ),
);
process.exit(report.passed ? 0 : 1);
