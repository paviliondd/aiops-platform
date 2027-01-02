// The main tasks, done on the sample data the way people do them: each one goes through a page that once was broken although every unit test passed.
const fs = require("fs"), { open, wait } = require("./browser");
const API = "http://localhost:8000", FIRST = `Preview-${process.env.PW}`, OWN = `Chosen-${process.env.PW}`, INTAKE = "sample-intake-key-0123456789";
const call = async (path, token, body) => { const r = await fetch(API + path, { method: body ? "POST" : "GET", headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: body && JSON.stringify(body) }); return { status: r.status, body: await r.json().catch(() => null) }; };
let failed = 0;
const task = async (name, options, steps) => {
  const me = await open(options), expect = (fact, ok) => { if (!ok) me.bad(`expected ${fact}`); };
  await steps(me, expect).catch(e => me.bad(e.message.slice(0, 200)));
  if (me.problems.size) console.log((await me.text().catch(() => "")).slice(0, 600).replace(/^/gm, "    | "));
  const found = (await me.close()).filter(p => !(options.allow ?? []).some(a => a.test(p)));
  console.log(found.length ? found.map(p => `FAIL  ${name}: ${p}`).join("\n") : `ok    ${name}`); failed += found.length;
};

(async () => {
  const admin = (await call("/api/auth/login", null, { username: "admin", password: process.env.PW })).body.access_token;

  await task("a new person replaces the temporary password and approves a change", { signedIn: false }, async (me, expect) => {
    await me.signIn("quan", FIRST); await me.see("Mật khẩu hiện tại");
    await me.fill("Mật khẩu hiện tại", FIRST); await me.fill("Mật khẩu mới", OWN); await me.fill("Nhập lại mật khẩu mới", OWN); await me.click("Đổi mật khẩu", "main button");
    await me.until("the menu", () => document.querySelector('#main-navigation a[href="/approvals"]')); await wait(1000);
    const menu = await me.links(); expect("no AWS and no audit log for a team member", !menu.includes("/aws") && !menu.includes("/audit"));
    await me.go("/approvals"); await me.see("orders thành 3 bản sao"); await me.inspect(); await me.click("Duyệt", "main button"); await wait(1500);
    const all = (await call("/api/approvals", admin)).body, rows = all.items ?? all; expect(`an approved request, not ${rows.map(r => r.status)}`, rows.some(r => r.status === "approved"));
  });

  await call("/api/connections", admin, { kind: "intake", name: "intake", values: { secret: INTAKE }, enabled: true });
  let ready = 0;  // settings reach every process within seconds
  const alert = async title => { for (let i = 0; i < 20; i++) { const r = await call("/api/integrations/webhook/webhook", INTAKE, { title, service: "nightly-backup", severity: "critical", message: "exit 1" }); ready = r.status; if (r.status === 200) return r.body.created[0]; await wait(500); } };

  const before = await alert("Backup failed");
  await task("an incident is closed, and another alert opens a new one", {}, async (me, expect) => {
    expect(`the alert to be accepted, not ${ready}`, before);
    await me.go(`/incidents?incident=${before}`); await me.see("Backup failed"); await me.click("Đánh dấu đã xử lý"); await wait(500);
    await me.page.type("main form.ui-form textarea, main form.ui-form input", "Chạy lại tay"); await me.page.evaluate(() => [...document.querySelectorAll("main form.ui-form")].at(0).requestSubmit());
    await me.until("closing", () => [...document.querySelectorAll("main button")].some(b => b.textContent.trim() === "Mở lại"));
    const after = await alert("Disk full"); expect("a new incident", after && after !== before);
    await me.go(`/incidents?incident=${after}`); await me.see("Disk full"); await me.inspect(); await me.click("Mở sự cố trước đó"); await me.see("Mở sự cố mới hơn");
    expect("no way to reopen the replaced incident", !await me.page.evaluate(() => [...document.querySelectorAll("main button")].some(b => b.textContent.trim() === "Mở lại")));
  });

  await call("/api/connections", admin, { kind: "loki", name: "typo", values: { url: "http://loki.nowhere.svc:3100" }, enabled: true });
  await task("a wrong address says which Service is missing", {}, async me => {
    await me.go("/connections"); await me.see("typo");
    await me.page.evaluate(() => { const rows = [...document.querySelectorAll("main *")].filter(e => e.innerText?.includes("loki.nowhere.svc") && [...e.querySelectorAll("button")].some(b => b.innerText.trim() === "Kiểm tra")); [...rows.at(-1).querySelectorAll("button")].find(b => b.innerText.trim() === "Kiểm tra").click(); });
    await me.see("Không có Service loki trong namespace nowhere"); await me.inspect();
  });

  await task("a cost file with unknown columns is read", {}, async me => {
    fs.writeFileSync("/tmp/own.csv", "Ngày;Hạng mục;Chi phí\n03/04/2026;Máy chủ;1.234,56\n05/03/2026;Máy chủ;999,5\n");
    await me.go("/finops"); await (await me.page.$("input[type=file]")).uploadFile("/tmp/own.csv"); await me.see("Cột nào là gì?");
    await me.fill("Dịch vụ", "1"); await me.fill("Loại tiền", "VND"); await me.fill("Thứ tự", "dmy"); await me.click("Đọc tệp", "main button"); await me.see("Đã đọc 2 dòng của own.csv"); await me.see("1,234.56"); await me.inspect();
  });

  await task("the audit log tells all of this in words", {}, async me => {
    await me.go("/audit"); for (const words of ["Đổi mật khẩu", "Quân Lê", "Đóng sự cố", "Duyệt yêu cầu", "orders thành 3 bản sao", "nightly-backup"]) await me.see(words); await me.inspect();
  });
  process.exit(failed ? 1 : 0);
})().catch(e => { console.log(`FAIL  tasks: ${e.message.slice(0, 300)}`); process.exit(1); });
