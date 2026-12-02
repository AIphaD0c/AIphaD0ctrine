"use strict";

/** End-to-end test of the actual Jekyll-generated search page in real Chrome. */
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright-core");

const site = path.resolve(process.env.SITE_ROOT || "_site");
const prefix = "/AIphaD0ctrine/";
const mime = {
  ".html": "text/html; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".png": "image/png",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
};

function handleRequest(req, res) {
  let uri;
  try {
    uri = decodeURIComponent(new URL(req.url, "http://127.0.0.1").pathname);
  } catch {
    res.writeHead(400).end();
    return;
  }
  if (!uri.startsWith(prefix)) {
    res.writeHead(404).end();
    return;
  }
  let filename = path.resolve(site, uri.slice(prefix.length));
  if (filename !== site && !filename.startsWith(site + path.sep)) {
    res.writeHead(403).end();
    return;
  }
  try {
    if (fs.statSync(filename).isDirectory()) filename = path.join(filename, "index.html");
    if (!fs.statSync(filename).isFile()) throw new Error("not a file");
    res.writeHead(200, {
      "Content-Type": mime[path.extname(filename).toLowerCase()] || "application/octet-stream",
      "Cache-Control": "no-store",
    });
    fs.createReadStream(filename).pipe(res);
  } catch {
    res.writeHead(404).end();
  }
}

test("C2 compiled search initializes, filters lyrics and opens a song", { timeout: 50000 }, async () => {
  const chrome = process.env.CHROME_BIN || "/usr/bin/google-chrome";
  assert.ok(fs.existsSync(chrome), "Real Chrome must be installed for browser smoke test");
  assert.ok(fs.existsSync(path.join(site, "search/index.html")), "Compiled Jekyll search page missing");

  const server = http.createServer(handleRequest);
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = "http://127.0.0.1:" + server.address().port;
  let browser;
  try {
    browser = await chromium.launch({
      executablePath: chrome,
      headless: true,
      args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
    });
    const page = await browser.newPage();
    const browserErrors = [];
    page.on("pageerror", (error) => { browserErrors.push(error.message); console.error("Browser pageerror:", error.message); });
    page.on("console", (message) => { if (message.type() === "error") console.error("Browser console:", message.text()); });
    page.on("requestfailed", (request) => console.error("Browser request failed:", request.url(), request.failure()?.errorText));
    page.on("response", (response) => { if (response.status() >= 400) console.error("Browser HTTP:", response.status(), response.url()); });
    const searchPath = prefix + "search/?q=HE%40T";
    await page.goto(address + searchPath, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(1100);
    console.log("Search DOM state", await page.evaluate(() => ({
      status: document.getElementById("signal-search-status")?.textContent,
      app: document.getElementById("signal-search-app")?.getAttribute("data-index-url"),
      heading: document.getElementById("signal-search")?.tagName,
      registered: Boolean(window.AIphaD0ctrineSearch),
      resultCount: document.querySelectorAll(".search-result").length,
      scriptUrls: Array.from(document.scripts).map(s => s.src).filter(Boolean),
    })));
    await page.waitForFunction(() => {
      const status = document.getElementById("signal-search-status");
      return status && /of 34 signals/.test(status.textContent);
    }, null, { timeout: 12000 });
    assert.equal(await page.locator("#signal-search-app").count(), 1);
    assert.equal(await page.locator("#signal-results .search-result a").first().textContent(), "HE@T");

    await page.locator("#signal-query").fill("No mind behind the move");
    await page.locator("#signal-search-form button").click();
    await page.waitForFunction(() =>
      document.getElementById("signal-search-status")?.textContent?.includes("No mind behind the move"),
      null, { timeout: 10000 }
    );
    const availableTitles = await page.locator("#signal-results .search-result a").allTextContents();
    assert.ok(availableTitles.includes("Muscle & Fatness"),
              "Full-lyrics search must find Muscle & Fatness: " + JSON.stringify(availableTitles));
    const link = page.locator("#signal-results .search-result a").filter({ hasText: "Muscle & Fatness" }).first();
    assert.equal(await link.textContent(), "Muscle & Fatness");
    await link.click();
    await page.waitForURL(/\/AIphaD0ctrine\/signals\/muscle-fatness\/$/);
    assert.equal(await page.locator("article.individual-signal h1").textContent(), "Muscle & Fatness");
    assert.deepEqual(browserErrors, [], "Browser threw JavaScript errors");
    await page.close();
  } finally {
    if (browser) await browser.close();
    await new Promise((resolve) => server.close(resolve));
  }
});
