// Hands "To apply" picks to the "EU queue" tab of the internship-agent Sheet
// (apps_script/eu_queue.gs). Each change waits in an outbox in localStorage
// until the Sheet confirms it, so closing the page or losing signal loses nothing.

const QUEUE_KEY = "internship-queue-v1"; // {outbox, sent}
const CONNECTION_KEY = "internship-queue-connection-v1"; // {url, key}; never exported
const QUEUE_BATCH = 25;

// One Adzuna ad has two link forms. Same rule as queue_ids.posting_key().
function postingKey(link) {
  return link.replace(/^(https?:\/\/[^/]*\badzuna\.[a-z.]+)\/(?:land\/ad|details)\/(\d+)\/?$/, "$1/details/$2");
}

class EuQueue {
  constructor({ storage, fetch, onChange = () => {}, onRefused = () => {} }) {
    Object.assign(this, { storage, fetch, onChange, onRefused });
    this.error = "";
    this.sending = false;
  }

  // Read from storage every time: another open tab may have changed it.
  read(key, fallback) {
    try {
      return { ...fallback, ...JSON.parse(this.storage.getItem(key) || "{}") };
    } catch {
      return fallback;
    }
  }

  data() { return this.read(QUEUE_KEY, { outbox: {}, sent: {} }); }
  save(data) { this.storage.setItem(QUEUE_KEY, JSON.stringify(data)); }
  connection() { return this.read(CONNECTION_KEY, { url: "", key: "" }); }
  connected() { const c = this.connection(); return Boolean(c.url && c.key); }
  pending() { return Object.keys(this.data().outbox).length; }

  async connect(url, key) {
    if (!/^https:\/\/script\.google\.com\/macros\/s\/[\w-]+\/exec$/.test(url)) {
      throw new Error("That isn't a web app URL (it ends in /exec).");
    }
    await this.post({ url, key }, { action: "ping" });
    this.storage.setItem(CONNECTION_KEY, JSON.stringify({ url, key }));
    this.error = "";
  }

  // False if the posting can't go in the queue (no link the agent could open).
  add(p) {
    if (!p.queue_id || !/^https?:\/\//.test(p.apply_url || "") || !p.company || !p.role) return false;
    const adzuna = p.source === "Adzuna";
    this.put(p.queue_id, {
      op: "add",
      role: {
        id: p.queue_id,
        company: p.company,
        role: p.role,
        location: p.location || p.country || "Europe",
        apply_url: p.apply_url,
        // When the job was posted, not when it was picked: the queue is
        // processed by this date.
        date_added: (p.posted_date || p.first_seen || new Date().toISOString()).slice(0, 10),
        notes: [
          adzuna ? "[Adzuna ad: open the employer's own application page and apply there]" : "",
          (p.check || []).length ? `[check: ${p.check.join(", ")}]` : "",
        ].filter(Boolean).join(" "),
      },
    });
    return true;
  }

  remove(p, to = "not_applying") {
    const { outbox, sent } = this.data();
    const waiting = outbox[p.queue_id];
    if (!waiting && !(p.queue_id in sent)) return;
    if (waiting && waiting.op === "add" && !waiting.tried && !(p.queue_id in sent)) {
      this.put(p.queue_id, null); // never left this browser
    } else {
      this.put(p.queue_id, { op: "remove", to });
    }
  }

  put(id, entry) {
    const data = this.data();
    if (entry) data.outbox[id] = { ...entry, token: `${Date.now()}-${Math.random()}` };
    else delete data.outbox[id];
    this.save(data);
    this.onChange();
  }

  // "" (not in the queue), "waiting", or the status the Sheet last confirmed.
  stateOf(p) {
    const { outbox, sent } = this.data();
    return outbox[p.queue_id] ? "waiting" : sent[p.queue_id] || "";
  }

  async flush() {
    if (this.sending || !this.connected() || !this.pending()) return;
    this.sending = true;
    this.error = "";
    this.onChange();
    try {
      while (this.pending()) await this.sendBatch();
    } catch (e) {
      this.error = e.message || String(e);
    } finally {
      this.sending = false;
      this.onChange();
    }
  }

  async sendBatch() {
    const data = this.data();
    const [, first] = Object.entries(data.outbox)[0];
    const batch = Object.entries(data.outbox)
      .filter(([, x]) => x.op === first.op && x.to === first.to).slice(0, QUEUE_BATCH);
    for (const [, x] of batch) x.tried = true;
    this.save(data);

    const { statuses } = await this.post(this.connection(), first.op === "add"
      ? { action: "add", roles: batch.map(([, x]) => x.role) }
      : { action: "remove", ids: batch.map(([id]) => id), to: first.to });

    const now = this.data();
    let confirmed = 0;
    for (const [id, x] of batch) {
      const status = (statuses || {})[id];
      if (!status) continue;
      confirmed += 1;
      if (x.op === "add") now.sent[id] = status;
      else delete now.sent[id];
      // Changed again while this was on its way: keep the newer change.
      if (now.outbox[id] && now.outbox[id].token === x.token) delete now.outbox[id];
      if (x.op === "remove" && ![x.to, "missing", "not_applying", "submitted"].includes(status)) {
        this.onRefused(status);
      }
    }
    this.save(now);
    if (!confirmed) throw new Error("The Sheet didn't confirm the change.");
  }

  async post(connection, body) {
    const text = JSON.stringify({ key: connection.key, ...body });
    // text/plain avoids a CORS preflight, which Apps Script can't answer.
    // keepalive lets a pick finish sending while the page closes (64 KB limit).
    const response = await this.fetch(connection.url, {
      method: "POST",
      headers: { "Content-Type": "text/plain;charset=utf-8" },
      body: text,
      keepalive: text.length < 15000,
    });
    if (!response.ok) throw new Error(`Google answered ${response.status}.`);
    const reply = await response.json();
    if (!reply.ok) throw new Error(reply.error || "The Sheet refused the change.");
    return reply;
  }
}
