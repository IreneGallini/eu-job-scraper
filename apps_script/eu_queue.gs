/**
 * Web app behind the site's "To apply" button. Lives in the internship-agent
 * Google Sheet and only touches its "EU queue" tab. Setup: apps_script/README.md
 *
 * POST body (JSON sent as text/plain):
 *   {key, action: "ping"}
 *   {key, action: "add", roles: [{id, company, role, location, apply_url, date_added, notes}]}
 *   {key, action: "remove", ids: [...], to: "not_applying" | "submitted"}
 * Reply: {ok: true, statuses: {id: status}} or {ok: false, error}
 */
var TAB = "EU queue";
var REQUIRED = ["id", "company", "role", "location", "apply_url", "date_added"];
var WITHDRAWN = "[withdrawn on site]";
var MAX_ITEMS = 50;
var MAX_LENGTH = 2000;

function doPost(e) {
  var reply;
  try {
    var body = JSON.parse(e.postData.contents);
    var key = PropertiesService.getScriptProperties().getProperty("QUEUE_KEY");
    if (!key || body.key !== key) throw new Error("wrong key");
    reply = { ok: true, statuses: run_(body) };
  } catch (err) {
    reply = { ok: false, error: String((err && err.message) || err) };
  }
  return ContentService.createTextOutput(JSON.stringify(reply))
    .setMimeType(ContentService.MimeType.JSON);
}

function run_(body) {
  var items = body.action === "add" ? body.roles : body.action === "remove" ? body.ids : [];
  if (!Array.isArray(items) || items.length > MAX_ITEMS) throw new Error("bad request");
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var tab = openTab_();
    if (body.action === "ping") return {};
    if (body.action === "add") return add_(tab, items);
    if (body.action === "remove") return remove_(tab, items, body.to);
    throw new Error("unknown action");
  } finally {
    SpreadsheetApp.flush();
    lock.releaseLock();
  }
}

function openTab_() {
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(TAB);
  if (!sheet) throw new Error('no "' + TAB + '" tab');
  var values = sheet.getDataRange().getValues();
  var columns = {};
  values[0].forEach(function (name, i) { columns[String(name).trim()] = i; });
  REQUIRED.concat(["status", "notes", "submitted_on"]).forEach(function (name) {
    if (!(name in columns)) throw new Error("missing column: " + name);
  });
  var rows = {};
  var last = 1;
  for (var i = 1; i < values.length; i++) {
    if (values[i].some(function (v) { return v !== ""; })) last = i + 1;
    var id = String(values[i][columns.id]);
    if (id && !rows[id]) rows[id] = { number: i + 1, values: values[i] };
  }
  return { sheet: sheet, columns: columns, width: values[0].length, rows: rows, last: last };
}

function add_(tab, roles) {
  // Check everything first, so a bad role can't leave a half-written request.
  roles.forEach(function (role) {
    REQUIRED.forEach(function (name) {
      if (!role || typeof role[name] !== "string" || !role[name]) throw new Error("role without " + name);
    });
    if (!/^[0-9a-f]{16}$/.test(role.id)) throw new Error("bad id");
    if (!/^https?:\/\//.test(role.apply_url)) throw new Error("bad apply_url");
  });
  var statuses = {};
  roles.forEach(function (role) {
    var row = tab.rows[role.id];
    if (!row) {
      var values = [];
      for (var i = 0; i < tab.width; i++) values.push("");
      REQUIRED.concat(["notes"]).forEach(function (name) {
        values[tab.columns[name]] = String(role[name] || "").slice(0, MAX_LENGTH);
      });
      values[tab.columns.status] = "queued";
      tab.last += 1;
      if (tab.last > tab.sheet.getMaxRows()) tab.sheet.insertRowsAfter(tab.sheet.getMaxRows(), 1);
      // Text format: an ID like 12e4567890123456 must not become a number.
      tab.sheet.getRange(tab.last, 1, 1, tab.width).setNumberFormat("@").setValues([values.map(literal_)]);
      tab.rows[role.id] = { number: tab.last, values: values };
    } else if (get_(tab, row, "status") === "not_applying" && get_(tab, row, "notes").indexOf(WITHDRAWN) >= 0) {
      // Taken back on the site, then picked again. Any other status was set
      // on the Sheet or by the agent and is left alone.
      set_(tab, row, "status", "queued");
      set_(tab, row, "notes", get_(tab, row, "notes").replace(WITHDRAWN, "").trim());
    }
    statuses[role.id] = get_(tab, tab.rows[role.id], "status");
  });
  return statuses;
}

function remove_(tab, ids, to) {
  if (to !== "not_applying" && to !== "submitted") throw new Error("bad status");
  var statuses = {};
  ids.forEach(function (id) {
    var row = tab.rows[id];
    if (!row) { statuses[id] = "missing"; return; }
    if (get_(tab, row, "status") === "queued") {
      set_(tab, row, "status", to);
      if (to === "submitted") {
        set_(tab, row, "submitted_on",
          Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd"));
      } else {
        set_(tab, row, "notes", (get_(tab, row, "notes") + " " + WITHDRAWN).trim());
      }
    }
    statuses[id] = get_(tab, row, "status");
  });
  return statuses;
}

function get_(tab, row, name) {
  return String(row.values[tab.columns[name]]);
}

function set_(tab, row, name, value) {
  row.values[tab.columns[name]] = value;
  tab.sheet.getRange(row.number, tab.columns[name] + 1).setValue(literal_(value));
}

/** Scraped text must never run as a formula; a leading ' keeps it as text. */
function literal_(value) {
  return /^[=+\-@']/.test(value) ? "'" + value : value;
}
