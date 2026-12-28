# Connect the site to the EU queue

One-time setup, in the Google Sheet internship-agent already uses.

1. Open the Sheet → Extensions → Apps Script. Replace the empty `Code.gs` with `eu_queue.gs` and save.
2. Make a key: run `openssl rand -hex 24` in a terminal. In Apps Script → Project Settings → Script properties, add `QUEUE_KEY` with that value.
3. Deploy → New deployment → Web app. Execute as **Me**, access **Anyone**. Approve the permission prompt and copy the URL ending in `/exec`.
4. On the site: To apply → Connect. Paste the URL and the key. Repeat on each device (phone, laptop).

"Anyone" is needed because the site has no Google login; requests without the key are refused. Never commit the key: this repo is public. To replace it, change `QUEUE_KEY` and reconnect each device.

After editing `eu_queue.gs`: Deploy → Manage deployments → edit → New version. That keeps the same URL.
