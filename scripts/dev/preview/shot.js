// Signs in, opens each path, reports page errors and sideways overflow, and saves a full-page picture.
// A path may carry clicks: "/usage!button~24" clicks the first button whose text contains 24. "/users!input:=minh" types into a field, "!4000" waits. TALL=2000 makes the window that high.
const puppeteer = require("puppeteer-core");
const [, , lang, size, ...paths] = process.argv, base = "http://localhost:3000";
const wait = ms => new Promise(done => setTimeout(done, ms));

(async () => {
  const browser = await puppeteer.launch({ executablePath: "/usr/bin/chromium-browser", args: ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"] });
  const page = await browser.newPage(), problems = new Set();
  await page.setViewport(size === "phone" ? { width: 390, height: 844, deviceScaleFactor: 1.5 } : { width: 1366, height: Number(process.env.TALL) || 850 });
  await page.evaluateOnNewDocument(() => Object.defineProperty(window, "aiopsPublicConfig", { value: { apiUrl: "http://localhost:8000", authMode: "local" }, writable: false }));
  page.on("pageerror", e => problems.add(`page error: ${e.message}`));
  page.on("response", r => { if (r.status() >= 400) problems.add(`${r.status()} ${r.url()}`); });
  await page.setCookie({ name: "aiops_lang", value: lang, url: base }, { name: "aiops_theme", value: process.env.THEME || "light", url: base });
  await page.goto(`${base}/now`, { waitUntil: "networkidle2" });
  if (!await page.waitForSelector("input[type=password]", { timeout: 25000 }).catch(() => null)) throw new Error("the sign-in form did not appear");
  await (await page.$("form input")).type("admin");
  await page.type("input[type=password]", process.env.PW);
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => !document.querySelector("input[type=password]"), { timeout: 10000 });
  for (const full of paths) {
    const [path, ...clicks] = full.split("!");
    await page.goto(base + path, { waitUntil: "networkidle2", timeout: 20000 }).catch(e => problems.add(`${path}: ${e.message}`));
    await wait(1200);
    for (const click of clicks) {
      if (click.includes(":=")) { const [field, value] = click.split(":="); await page.type(field, value).catch(() => problems.add(`${path}: no field ${field}`)); continue; }
      if (/^\d+$/.test(click)) { await wait(Number(click)); continue; }
      const [selector, text] = click.split("~");
      const hit = await page.evaluate((s, t) => { const e = [...document.querySelectorAll(s)].find(e => !t || e.textContent.includes(t)); e?.click(); return !!e; }, selector, text);
      if (!hit) problems.add(`${path}: nothing to click for ${click}`);
      await wait(1000);
    }
    const [wide, screen] = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
    if (wide > screen) problems.add(`${path}: ${wide - screen}px wider than the screen`);
    const file = `${process.env.THEME === "dark" ? "dark-" : ""}${lang}-${size}-${full.replace(/\W+/g, "_").slice(0, 60)}.png`;
    await page.screenshot({ path: `/out/${file}`, fullPage: true });
    console.log(file);
  }
  console.log(problems.size ? [...problems].join("\n") : "no problems");
  await browser.close();
  process.exit(problems.size ? 1 : 0);
})().catch(e => { console.log("ERROR", e.message.slice(0, 300)); process.exit(1); });
