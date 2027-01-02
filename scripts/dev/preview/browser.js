// A person's browser for the checks: signs in, opens pages, and remembers everything that went wrong on the way.
const puppeteer = require("puppeteer-core");
const wait = ms => new Promise(done => setTimeout(done, ms));
const DOOR = process.env.DOOR || "http://localhost:3000/now", SITE = new URL(DOOR).origin, PREVIEW = !process.env.DOOR;
// Words only a program should see: a key such as "error:not_found" whose sentence is missing.
const RAW = /(?<![\w./:"-])(?:error|audit|event|check|why|tool|theme|cost-field|signal|state|status|role|kind)[:.][a-z][a-z_]{2,}(?![\w./:-])/g;

exports.wait = wait;
exports.open = async ({ user = "admin", password = process.env.PW, lang = "vi", phone = false, signedIn = true } = {}) => {
  const browser = await puppeteer.launch({ executablePath: "/usr/bin/chromium-browser", args: ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", ...(PREVIEW ? [] : ["--ignore-certificate-errors"])] });
  const page = await browser.newPage(), problems = new Set();
  let here = "";
  const bad = text => problems.add(`${here} [${lang}${phone ? " phone" : ""}] ${text}`);
  await page.setViewport(phone ? { width: 390, height: 844 } : { width: 1366, height: 850 });
  if (PREVIEW) await page.evaluateOnNewDocument(() => Object.defineProperty(window, "aiopsPublicConfig", { value: { apiUrl: "http://localhost:8000", authMode: "local" }, writable: false }));
  page.on("pageerror", e => bad(`page error: ${e.message.slice(0, 200)}`));
  page.on("console", m => { if (m.type() === "error" && !/status of [45]/.test(m.text())) bad(`console: ${m.text().slice(0, 200)}`); });
  page.on("response", r => { if (r.status() >= 400) bad(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`); });
  if (!PREVIEW) await page.goto(DOOR, { waitUntil: "networkidle2" });  // the secret address leaves the cookie that lets this browser in
  await page.setCookie({ name: "aiops_lang", value: lang, url: SITE }, { name: "aiops_theme", value: "light", url: SITE });

  const text = () => page.evaluate(() => (document.querySelector("main") || document.body).innerText);
  const until = async (what, test, ...args) => { if (!await page.waitForFunction(test, { timeout: 15000 }, ...args).catch(() => null)) { bad(`${what} did not happen`); return false; } return true; };
  const see = words => until(`seeing "${words}"`, w => (document.querySelector("main") || document.body).innerText.includes(w), words);
  const go = async path => { here = path; await page.goto(SITE + path, { waitUntil: "networkidle2", timeout: 30000 }).catch(e => bad(e.message)); await wait(300); };
  const click = async (words, selector = "button, a, summary") => {
    const find = (w, s) => { const all = [...document.querySelectorAll(s)].filter(e => e.offsetParent && !e.disabled); return all.find(e => e.innerText.trim() === w) || all.find(e => e.innerText.includes(w)); };
    const element = (await page.waitForFunction(find, { timeout: 10000 }, words, selector).catch(() => null))?.asElement();
    if (!element) { bad(`nothing to click for "${words}"`); return false; }
    await element.evaluate(e => e.click()); await wait(400); return true;
  };
  /** Types into, or chooses in, the field whose label starts with these words. */
  const fill = async (label, value) => {
    const field = (await page.waitForFunction(l => { const e = [...document.querySelectorAll("label")].find(e => e.offsetParent && e.innerText.trim().startsWith(l)); return e && (e.control || e.querySelector("input, select, textarea")); }, { timeout: 10000 }, label).catch(() => null))?.asElement();
    if (!field) { bad(`no field "${label}"`); return; }
    if (await field.evaluate(e => e.tagName === "SELECT")) await field.select(value);
    else { await field.evaluate(e => { Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), "value").set.call(e, ""); e.dispatchEvent(new Event("input", { bubbles: true })); }); await field.type(value); }
  };
  /** What must hold for every page, whatever it shows. */
  const inspect = async () => {
    const [words, over] = [await text(), await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)];
    if (words.trim().length < 20) bad("the page is empty");
    if (over > 0) bad(`${over}px wider than the screen`);
    for (const raw of new Set(words.match(RAW) || [])) bad(`untranslated code on the page: ${raw}`);
  };
  const signIn = async (name, secret) => {
    here = "sign in"; await page.goto(`${SITE}/now`, { waitUntil: "networkidle2" });
    await page.waitForSelector("input[type=password]", { timeout: 25000 });
    await (await page.$("form input")).type(name); await page.type("input[type=password]", secret); await page.keyboard.press("Enter");
  };
  if (signedIn) { await signIn(user, password); await until("signing in", () => !document.querySelector("input[type=password]")); }
  const links = () => page.evaluate(() => [...document.querySelectorAll("#main-navigation a")].map(a => a.getAttribute("href")));
  const close = async () => { await browser.close(); return [...problems]; };
  return { page, problems, bad, text, until, see, go, click, fill, inspect, signIn, links, close, mark: name => { here = name; } };
};
