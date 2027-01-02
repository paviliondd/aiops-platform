// Opens every page of the menu and reports page errors, failed requests, sideways scrolling and untranslated codes.
//   node pages.js vi|en desk|phone
const { open } = require("./browser"), [, , lang, size] = process.argv;

(async () => {
  const me = await open({ lang, phone: size === "phone" });
  // The menu grows once the role is known.
  await me.until("the administrator's menu", () => document.querySelector('#main-navigation a[href="/connections"]'));
  const pages = await me.links();
  for (const path of pages) { await me.go(path); await me.inspect(); }
  await me.go("/incidents");
  if (await me.page.evaluate(() => { const row = document.querySelector("main button.ui-row"); row?.click(); return !!row; })) { await me.page.waitForNetworkIdle({ idleTime: 500, timeout: 15000 }).catch(() => undefined); me.mark("/incidents, one opened"); await me.inspect(); }
  else me.bad("no incident to open");
  const found = await me.close();
  console.log(found.length ? found.map(p => `FAIL  ${p}`).join("\n") : `ok    ${pages.length} pages, ${lang} ${size}`);
  process.exit(found.length ? 1 : 0);
})().catch(e => { console.log(`FAIL  ${lang} ${size}: ${e.message.slice(0, 300)}`); process.exit(1); });
