/**
 * Cross-browser and accessibility check (Mission 006).
 *
 * Runs the same scripted journey in Chromium, Firefox and WebKit:
 * sign in, visit every section, check for console errors and horizontal
 * overflow, run an axe scan per section, record the keyboard focus order on
 * the catalogue, then sign out. Signing out also proves the CSRF header works
 * in each engine.
 *
 * Prerequisites: the API on 127.0.0.1:8000 and the dev server on 127.0.0.1:5173.
 * Run: node scripts/check-browsers.mjs
 */

import { readFile, writeFile, mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium, firefox, webkit } from "playwright";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BASE = process.env.TERRAMAP_WEB_URL ?? "http://127.0.0.1:5173";
const EMAIL = process.env.TERRAMAP_CHECK_EMAIL ?? "analyst@terramap.local";
const PASSWORD = process.env.TERRAMAP_CHECK_PASSWORD ?? "demo password 2026";
const SECTIONS = ["overview", "map", "catalogue", "regions", "curation", "analysis", "admin"];
const VIEWPORTS = [
  { label: "desktop", width: 1440, height: 900 },
  { label: "tablet", width: 820, height: 1000 },
];

const axeSource = await readFile(
  path.join(HERE, "..", "node_modules", "axe-core", "axe.min.js"),
  "utf8",
);

const engines = { chromium, firefox, webkit };

async function signIn(page) {
  await page.goto(`${BASE}/#overview`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("heading", { name: "Overview" }).waitFor();
}

async function visit(page, hash) {
  await page.evaluate((target) => {
    window.location.hash = `#${target}`;
  }, hash);
  await page.waitForTimeout(900);
}

async function runEngine(name) {
  const browser = await engines[name].launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const consoleErrors = [];
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text().slice(0, 200);
    // The session probe answers 401 for a visitor by design; the browser logs
    // that failed request, and it is not an application error.
    if (text.includes("401") && text.includes("Unauthorized")) {
      report.expectedProbe401 = (report.expectedProbe401 ?? 0) + 1;
      return;
    }
    consoleErrors.push(text);
  });
  page.on("pageerror", (error) => consoleErrors.push(String(error).slice(0, 200)));

  const report = { engine: name, browserVersion: browser.version(), sections: {}, failures: [] };

  await signIn(page);

  for (const section of SECTIONS) {
    await visit(page, section);
    const heading = await page.locator("h1").first().innerText();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1,
    );
    await page.addScriptTag({ content: axeSource });
    const axe = await page.evaluate(async () => {
      const result = await window.axe.run(document, { resultTypes: ["violations"] });
      return result.violations.map((violation) => ({
        id: violation.id,
        impact: violation.impact,
        nodes: violation.nodes.length,
      }));
    });
    report.sections[section] = { heading, overflow, violations: axe };
    if (overflow) report.failures.push(`${section}: horizontal overflow`);
  }

  // Keyboard focus order on the catalogue (no mouse).
  await visit(page, "catalogue");
  await page.evaluate(() => document.body.focus());
  const focusOrder = [];
  for (let step = 0; step < 8; step += 1) {
    await page.keyboard.press("Tab");
    focusOrder.push(
      await page.evaluate(() => {
        const node = document.activeElement;
        if (!node) return null;
        return {
          tag: node.tagName.toLowerCase(),
          name: (node.getAttribute("aria-label") || node.textContent || "").trim().slice(0, 40),
        };
      }),
    );
  }
  report.keyboard = focusOrder;

  for (const viewport of VIEWPORTS) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.waitForTimeout(400);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1,
    );
    report[`overflow_${viewport.label}`] = overflow;
    if (overflow) report.failures.push(`${viewport.label}: horizontal overflow`);
  }

  // Sign out exercises the CSRF header in this engine.
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("heading", { name: "Sign in" }).waitFor({ timeout: 8000 });
  report.signedOut = true;
  report.consoleErrors = consoleErrors;
  if (consoleErrors.length) report.failures.push(`console errors: ${consoleErrors.length}`);

  await browser.close();
  return report;
}

const reports = [];
for (const name of Object.keys(engines)) {
  try {
    reports.push(await runEngine(name));
  } catch (error) {
    reports.push({ engine: name, fatal: String(error).slice(0, 400) });
  }
}

const outDir = path.join(HERE, "..", "..", "docs", "quality");
await mkdir(outDir, { recursive: true });
await writeFile(
  path.join(outDir, "mission-006-browsers.json"),
  `${JSON.stringify(reports, null, 2)}\n`,
  "utf8",
);

for (const report of reports) {
  const violations = Object.values(report.sections ?? {}).reduce(
    (total, section) => total + section.violations.length,
    0,
  );
  console.log(
    `${report.engine}: ${report.fatal ? `FATAL ${report.fatal}` : `violations=${violations} failures=${report.failures.length} signedOut=${report.signedOut}`}`,
  );
}
