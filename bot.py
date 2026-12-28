"""WhatsApp lead bot (Cloud API). Python 3.9+, no extra packages.
Test in terminal:  python bot.py demo
Run server:        python bot.py"""
import csv, hashlib, hmac, json, os, sys, urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from texts import TEXTS

LANGS = list(TEXTS)
STEPS = ["job", "place", "when"]
sessions, seen = {}, set()   # kept in memory: reset on restart
MENU = "Choose language / Выберите язык:\n" + "\n".join(f"{i}. {TEXTS[l][0]}" for i, l in enumerate(LANGS, 1))

def safe(v):  # stop spreadsheet formula injection
    return "'" + v if v[:1] in "=+-@" else v

def save(user, s):
    new = not os.path.exists("leads.csv")
    with open("leads.csv", "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new: w.writerow(["time_utc", "phone", "lang", "job", "place", "when", "photo_ids"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"), user, s["lang"],
                    *[safe(s[k]) for k in STEPS], " ".join(s["photos"])])

def reply(user, text, photo=None):
    """Conversation logic. Returns the bot's answer."""
    text = (text or "").strip()
    s = sessions.get(user)
    if s is None or text == "0":
        sessions[user] = {"step": "lang", "photos": []}
        return MENU
    step = s["step"]
    if step == "lang":
        if text not in [str(i) for i in range(1, len(LANGS) + 1)]: return MENU
        s["lang"], s["step"] = LANGS[int(text) - 1], "job"
        return TEXTS[s["lang"]][1]
    t = TEXTS[s["lang"]]
    if step in STEPS:
        if not text: return t[1 + STEPS.index(step)]
        s[step] = text[:1000]
        i = STEPS.index(step) + 1
        s["step"] = (STEPS + ["photo"])[i]
        return t[1 + i]
    if step == "photo":
        if photo: s["photos"].append(photo); return None
        if text.lower() not in ("ok", "ок"): return t[4]
        save(user, s); s["step"] = "done"
    return t[5]

def send(to, body):
    url = f"https://graph.facebook.com/{os.getenv('GRAPH_VERSION', 'v27.0')}/{os.environ['PHONE_NUMBER_ID']}/messages"
    data = json.dumps({"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": body}}).encode()
    req = urllib.request.Request(url, data, {"Authorization": "Bearer " + os.environ["WHATSAPP_TOKEN"], "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=15).read()

PRIVACY = """Privacy notice - Irish Business Hub bot (test version)

We collect your phone number, chosen language, the job description, place, timing and any photo references you send.
We use them only to handle your request for building or repair work, based on your request for a quote.
Messages pass through WhatsApp (Meta) and are processed on our hosting provider (Render).
During testing, requests are stored temporarily and deleted when the server restarts or within 30 days.
You may ask to see, correct or delete your data, or complain to the Data Protection Commission (dataprotection.ie).
Contact: EMAIL
"""

class Hook(BaseHTTPRequestHandler):
    def answer(self, code, body=""):
        self.send_response(code); self.send_header("Content-Type", "text/plain; charset=utf-8"); self.end_headers(); self.wfile.write(body.encode())

    def do_GET(self):  # Meta verifies the webhook
        from urllib.parse import urlparse, parse_qs
        url = urlparse(self.path)
        if url.path == "/privacy":
            return self.answer(200, PRIVACY.replace("EMAIL", os.getenv("CONTACT_EMAIL", "(email not set)")))
        if url.path == "/" and not url.query:
            return self.answer(200, "Bot is running")
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == os.environ["VERIFY_TOKEN"]:
            return self.answer(200, q.get("hub.challenge", ""))
        self.answer(403)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        sig = "sha256=" + hmac.new(os.environ["APP_SECRET"].encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig.encode(), self.headers.get("X-Hub-Signature-256", "").encode()):
            return self.answer(403)
        self.answer(200)
        for entry in json.loads(raw).get("entry", []):
            for ch in entry.get("changes", []):
                for m in ch.get("value", {}).get("messages", []):
                    if m["id"] in seen: continue
                    seen.add(m["id"])
                    try:
                        out = reply(m["from"], m.get("text", {}).get("body"), m.get("image", {}).get("id"))
                        if out: send(m["from"], out)
                    except Exception as e:
                        print("error:", e, file=sys.stderr)

if __name__ == "__main__":
    if "demo" in sys.argv:
        print("Type a message (Ctrl+C to quit)")
        while True:
            out = reply("demo", input("> "))
            if out: print(out)
    for k in ("WHATSAPP_TOKEN", "PHONE_NUMBER_ID", "VERIFY_TOKEN", "APP_SECRET"):
        if not os.getenv(k): sys.exit("Missing setting: " + k)
    HTTPServer(("0.0.0.0", int(os.getenv("PORT", 8000))), Hook).serve_forever()
