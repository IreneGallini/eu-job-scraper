// Runs the site's outbox against the real Apps Script code on a fake Sheet.
// node --test tests/test_queue.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import vm from "node:vm";

const HEADER = ("company,role,status,stage,notes,submitted_on,apply_url,location,prepped_on,letter_file," +
  "skip_reason,date_added,simplify_url,id,fit_score,fit_reason,fit_confidence").split(",");
const read = (path) => fs.readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
const { EuQueue, postingKey } = vm.runInNewContext(`${read("docs/queue.js")}; ({ EuQueue, postingKey })`);

function fakeSheet() {
  const grid = [[...HEADER]];
  const shown = (v) => (String(v).startsWith("'") ? v.slice(1) : v);
  const sheet = {
    getDataRange: () => ({ getValues: () => grid.map((r) => [...r]) }),
    getMaxRows: () => 1000,
    getRange: (row, col) => ({
      setNumberFormat() { return this; },
      setValues([values]) {
        assert.ok(!values.some((v) => /^[=+\-@]/.test(v)), "formula written");
        grid[row - 1] = values.map(shown);
      },
      setValue(v) { grid[row - 1][col - 1] = shown(v); },
    }),
  };
  const script = vm.createContext({
    PropertiesService: { getScriptProperties: () => ({ getProperty: () => "secret" }) },
    LockService: { getScriptLock: () => ({ waitLock() {}, releaseLock() {} }) },
    SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: (n) => (n === "EU queue" ? sheet : null) }), flush() {} },
    ContentService: { MimeType: {}, createTextOutput: (t) => ({ setMimeType: () => t }) },
    Utilities: { formatDate: () => "2026-12-28" },
    Session: { getScriptTimeZone: () => "" },
  });
  vm.runInContext(read("apps_script/eu_queue.gs"), script);
  return {
    grid,
    rows: () => grid.slice(1).map((r) => Object.fromEntries(HEADER.map((h, i) => [h, r[i]]))),
    set: (n, name, v) => { grid[n][HEADER.indexOf(name)] = v; },
    fetch: async (_url, { body }) => {
      const text = script.doPost({ postData: { contents: body } });
      return { ok: true, json: async () => JSON.parse(text) };
    },
  };
}

function device(sheet, fetch = sheet.fetch, key = "secret") {
  const items = new Map([["internship-queue-connection-v1", JSON.stringify({ url: "u", key })]]);
  const storage = { getItem: (k) => items.get(k) ?? null, setItem: (k, v) => items.set(k, v) };
  const refused = [];
  return { queue: new EuQueue({ storage, fetch, onRefused: (s) => refused.push(s) }), storage, refused };
}

const posting = (n = 1, extra = {}) => ({
  queue_id: String(n).padStart(16, "0"), company: "Acme", role: "Stage Data", location: "Milan, Italy",
  apply_url: `https://www.adzuna.it/details/${n}`, source: "Adzuna", check: ["degree"], ...extra,
});

test("a pick becomes one queued row, however often it is sent", async () => {
  const sheet = fakeSheet();
  const a = device(sheet), b = device(sheet);
  a.queue.add(posting()); a.queue.add(posting());
  await Promise.all([a.queue.flush(), a.queue.flush()]);
  b.queue.add(posting());
  await b.queue.flush();
  assert.equal(sheet.rows().length, 1);
  const [row] = sheet.rows();
  assert.equal(row.status, "queued");
  assert.equal(row.id, "0000000000000001");
  assert.match(row.notes, /employer's own application page.*check: degree/);
  assert.equal(a.queue.stateOf(posting()), "queued");
});

test("date_added is when the job was posted, not when it was picked", async () => {
  const sheet = fakeSheet();
  const { queue } = device(sheet);
  queue.add(posting(1, { posted_date: "2026-11-27", first_seen: "2026-11-28" }));
  queue.add(posting(2, { posted_date: "", first_seen: "2026-11-30" }));
  await queue.flush();
  assert.deepEqual(sheet.rows().map((r) => r.date_added), ["2026-11-27", "2026-11-30"]);
});

test("offline picks survive a reload and send later", async () => {
  const sheet = fakeSheet();
  const a = device(sheet, async () => { throw new Error("offline"); });
  a.queue.add(posting());
  await a.queue.flush();
  assert.equal(a.queue.error, "offline");
  const reloaded = new EuQueue({ storage: a.storage, fetch: sheet.fetch });
  await reloaded.flush();
  assert.equal(sheet.rows().length, 1);
  assert.equal(reloaded.pending(), 0);
});

test("a lost confirmation doesn't add a second row", async () => {
  const sheet = fakeSheet();
  let lose = true;
  const a = device(sheet, async (...args) => {
    const reply = await sheet.fetch(...args);
    if (lose) { lose = false; throw new Error("lost"); }
    return reply;
  });
  a.queue.add(posting());
  await a.queue.flush();
  assert.equal(a.queue.pending(), 1);
  await a.queue.flush();
  assert.equal(a.queue.pending(), 0);
  assert.equal(sheet.rows().length, 1);
});

test("a wrong key writes nothing and keeps the pick", async () => {
  const sheet = fakeSheet();
  const a = device(sheet, sheet.fetch, "nope");
  a.queue.add(posting());
  await a.queue.flush();
  assert.equal(a.queue.error, "wrong key");
  assert.equal(a.queue.pending(), 1);
  assert.equal(sheet.rows().length, 0);
});

test("take back, then pick again", async () => {
  const sheet = fakeSheet();
  const { queue } = device(sheet);
  queue.add(posting()); await queue.flush();
  queue.remove(posting()); await queue.flush();
  assert.equal(sheet.rows()[0].status, "not_applying");
  assert.equal(queue.stateOf(posting()), "");
  queue.add(posting()); await queue.flush();
  assert.equal(sheet.rows().length, 1);
  assert.equal(sheet.rows()[0].status, "queued");
  assert.doesNotMatch(sheet.rows()[0].notes, /withdrawn/);
});

test("undo before sending leaves no trace", async () => {
  const sheet = fakeSheet();
  const { queue } = device(sheet);
  queue.add(posting()); queue.remove(posting());
  await queue.flush();
  assert.equal(sheet.rows().length, 0);
});

test("taking back a pick while it is being sent still withdraws it", async () => {
  const sheet = fakeSheet();
  const a = device(sheet, async (...args) => {
    if (JSON.parse(args[1].body).action === "add") a.queue.remove(posting());
    return sheet.fetch(...args);
  });
  a.queue.add(posting());
  await a.queue.flush();
  assert.equal(sheet.rows()[0].status, "not_applying");
  assert.equal(a.queue.pending(), 0);
});

test("the site never overrides the agent or the Sheet", async () => {
  const sheet = fakeSheet();
  const { queue, refused } = device(sheet);
  queue.add(posting()); await queue.flush();
  sheet.set(1, "status", "ready_for_review");
  queue.remove(posting()); await queue.flush();
  assert.equal(sheet.rows()[0].status, "ready_for_review");
  assert.deepEqual(refused, ["ready_for_review"]);
  sheet.set(1, "status", "not_applying"); // set by hand on the Sheet
  queue.add(posting()); await queue.flush();
  assert.equal(sheet.rows()[0].status, "not_applying");
});

test("marking a pick applied by hand records it as submitted", async () => {
  const sheet = fakeSheet();
  const { queue } = device(sheet);
  queue.add(posting()); await queue.flush();
  queue.remove(posting(), "submitted"); await queue.flush();
  assert.equal(sheet.rows()[0].status, "submitted");
  assert.equal(sheet.rows()[0].submitted_on, "2026-12-28");
});

test("scraped text can't become a formula, and big piles send in batches", async () => {
  const sheet = fakeSheet();
  const { queue } = device(sheet);
  for (let i = 1; i <= 60; i++) queue.add(posting(i, { company: '=IMPORTXML("x")' }));
  await queue.flush();
  assert.equal(sheet.rows().length, 60);
  assert.equal(sheet.rows()[59].company, '=IMPORTXML("x")');
});

test("a posting without a usable link is refused, not stuck in the outbox", () => {
  const { queue } = device(fakeSheet());
  assert.equal(queue.add(posting(1, { apply_url: "adzuna:1" })), false);
  assert.equal(queue.pending(), 0);
});

test("both Adzuna link forms share a key", () => {
  assert.equal(postingKey("https://www.adzuna.it/land/ad/12"), "https://www.adzuna.it/details/12");
  assert.equal(postingKey("https://jobs.lever.co/a/1"), "https://jobs.lever.co/a/1");
});
