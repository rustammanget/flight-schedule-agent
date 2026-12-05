# ============================================================
# Flight Schedule Finder - web page (Gradio)
# This file is ONLY the screen. The agent lives in flight_agent_oag.py.
# ============================================================
#
# Put BOTH files in the same folder (Colab: folder icon on the left -> Upload):
#   flight_agent_oag.py   (the agent)
#   flight_ui.py          (this file)
#
# Colab Secrets (key icon, notebook access ON): GEMINI_API_KEY, OAG_API_KEY
#
# Run in a Colab cell:
#   %pip install -q gradio langgraph langchain-google-genai requests
#   %run flight_ui.py
# ============================================================

import html
import json
import re
from datetime import datetime

import flight_agent_oag as agent

# In Google Colab this MUST stay True: Colab cannot open a local page, so the
# app needs the temporary public link Gradio creates (usually valid for about a
# week). Do not post that link anywhere: anyone with it can use YOUR free calls.
SHARE_LINK = True

# This screen shows flight cards by itself, so the agent only writes a short
# English summary (the agent file's own prompt is in Urdu, for the console).
UI_PROMPT = """You are a flight schedule assistant. Today's date (UTC) is {today}.

Rules:
1. For a question about ONE flight number, call get_flight_schedule (if the
   user gives a date, pass it as date_from and date_to, YYYY-MM-DD). For the
   next/other flights between two places, call find_next_flights with 3-letter
   airport codes (LHE, DXB...); if you are not sure of a code, ask the user.
   Pass the user's time as after_local; if none was given, say the search
   starts from the beginning of today. Call a tool only once per question and
   never repeat the same call (every call uses a limited free quota). Never
   guess times or days from memory.
2. Report only what the tool returned. If something is missing, say so.
3. Reply in 2 to 3 short, plain English sentences: the route, how many flights
   were found in the searched dates, and the earliest departure with its local
   time. Do not list every flight; the screen already shows flight cards.
4. If the tool returns an error, explain it simply and stop.
5. If total_found is 0, say no flight was found in the searched dates. Never
   say the flight does not exist. For find_next_flights, if
   more_flights_may_exist is true, say more flights exist later.
6. If the message is not about a flight, politely say you can only look up
   flight schedules.
7. Do not add safety disclaimers; the screen already shows them.
"""


# ------------------------------------------------------------
# UI pieces (HTML)
# ------------------------------------------------------------
CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800&family=Noto+Nastaliq+Urdu:wght@400;600&display=swap');
.fx-hero{background:linear-gradient(135deg,#0b1f3a 0%,#134e8e 60%,#1f7acb 100%);
  border-radius:20px;padding:28px 22px;text-align:center;color:#fff;font-family:Inter,system-ui,sans-serif}
.fx-hero h1{margin:0 0 6px;font-size:28px;font-weight:800;letter-spacing:-.5px;color:#fff}
.fx-hero p{margin:0;opacity:.85;font-size:15px;color:#fff}
.fx-wrap{font-family:Inter,system-ui,sans-serif;display:flex;flex-direction:column;gap:14px}
.fx-sum{background:#eef6ff;color:#0b1f3a;border-left:5px solid #1f7acb;border-radius:12px;
  padding:12px 14px;font-size:15px;line-height:1.5}
.fx-err{background:#fff1f0;color:#7a1410;border-left:5px solid #e5483d;border-radius:12px;
  padding:12px 14px;font-size:15px}
.fx-card{background:linear-gradient(135deg,#0b1f3a,#16457c);color:#fff;border-radius:18px;
  padding:16px 18px;box-shadow:0 6px 18px rgba(11,31,58,.25)}
.fx-top{display:flex;justify-content:space-between;align-items:center;font-size:13px;opacity:.9}
.fx-badge{background:rgba(255,255,255,.16);border-radius:999px;padding:3px 12px;font-weight:800;letter-spacing:.5px}
.fx-row{display:flex;align-items:center;justify-content:space-between;margin:14px 0 6px;gap:8px}
.fx-pt{text-align:center;min-width:76px}
.fx-time{font-size:30px;font-weight:800;line-height:1}
.fx-ap{font-size:15px;font-weight:600;margin-top:4px;opacity:.95}
.fx-term{font-size:12px;opacity:.75;margin-top:2px}
.fx-mid{flex:1;text-align:center;font-size:12px;opacity:.9}
.fx-line{height:2px;background:rgba(255,255,255,.35);margin:20px 8px 6px;position:relative}
.fx-line:after{content:"\\2708";position:absolute;left:50%;top:-11px;transform:translateX(-50%) rotate(90deg);
  background:#16457c;padding:0 4px;font-size:16px}
.fx-tz{text-align:center;font-size:12px;opacity:.85;margin-top:2px}
.fx-chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.fx-chip{background:rgba(255,255,255,.12);border-radius:8px;padding:4px 10px;font-size:12px}
.fx-plus{color:#ffd166;font-size:12px;font-weight:600}
.fx-note{direction:rtl;text-align:right;font-family:'Noto Nastaliq Urdu',serif;
  background:#fffaf0;color:#3b2a00;border:1px solid #f1d9a6;border-radius:16px;
  padding:14px 18px;line-height:2.6;font-size:17px}
.fx-note h3{margin:0 0 4px;font-size:21px;font-weight:600;color:#3b2a00;font-family:'Noto Nastaliq Urdu',serif}
.fx-note ol{margin:0;padding-right:22px;padding-left:0}
.fx-hero,.fx-hero *{color:#fff !important}
.fx-sum,.fx-sum *{color:#0b1f3a !important}
.fx-err,.fx-err *{color:#7a1410 !important}
.fx-card,.fx-card *{color:#fff !important}
.fx-card .fx-plus{color:#ffd166 !important}
.fx-note,.fx-note *{color:#3b2a00 !important}
.fx-foot{text-align:center;font-size:12px;opacity:.6;font-family:Inter,system-ui,sans-serif}
"""

HERO = f"""<style>{CSS}</style>
<div class="fx-hero">
  <h1>&#9992; Flight Schedule Finder</h1>
  <p>Type a flight number and see its schedule in seconds.</p>
</div>"""

URDU_NOTES = """
<div class="fx-note">
  <h3>ضروری ہدایات</h3>
  <ol>
    <li>یہ مقررہ شیڈول ہے؛ پرواز کی تازہ حالت یا تاخیر اس میں شامل نہیں۔</li>
    <li>تمام اوقات متعلقہ ہوائی اڈے کے مقامی وقت کے مطابق ہیں۔</li>
    <li>سفر سے پہلے ایئرلائن یا ہوائی اڈے سے تصدیق ضرور کریں۔</li>
    <li>پرواز کا نمبر اس طرح لکھیں: EK623 یا PK279۔</li>
    <li>اگلی پروازوں کی فہرست مکمل نہ بھی ہو سکتی ہے؛ ٹکٹ لینے سے پہلے ایئرلائن سے ضرور پوچھ لیں۔</li>
  </ol>
</div>
<div class="fx-foot">Data: OAG Flight Info API</div>
"""


def paint(markup, color):
    """Put the text color INSIDE every tag. Inline colors cannot be overridden
    by the page theme (dark or light), so the text is always readable."""
    return re.sub(r"<(div|span|b|h1|h3|p|ol|li)\b",
                  rf'<\1 style="color:{color} !important;"', markup)


HERO = paint(HERO, "#ffffff")
_note, _foot = URDU_NOTES.split('<div class="fx-foot">')
URDU_NOTES = paint(_note, "#3b2a00") + paint('<div class="fx-foot">' + _foot, "#8a8f98")


def e(x):
    return html.escape(str(x)) if x is not None else ""


def pretty_date(d):
    try:
        return datetime.strptime(d, "%Y-%m-%d").strftime("%a, %d %b %Y")
    except Exception:
        return e(d)


def fmt_minutes(m):
    h, mm = divmod(abs(int(m)), 60)
    return f"{h}h {mm}m" if h and mm else (f"{h}h" if h else f"{mm}m")


def flight_card(f):
    dep, arr = f.get("departure", {}), f.get("arrival", {})
    plus = ""
    try:
        d1 = datetime.strptime(dep["date_local"], "%Y-%m-%d")
        d2 = datetime.strptime(arr["date_local"], "%Y-%m-%d")
        days = (d2 - d1).days
        if days > 0:
            plus = f' <span class="fx-plus">+{days}</span>'
    except Exception:
        pass

    def term(t):
        return f"Terminal {e(t)}" if t else "Terminal n/a"

    shift = f.get("time_zone_shift_minutes")
    tz_html = ""
    if shift:
        word = "ahead of" if shift > 0 else "behind"
        tz_html = (f'<div class="fx-tz">{e(arr.get("airport"))} clock is '
                   f'{fmt_minutes(shift)} {word} {e(dep.get("airport"))}</div>')

    stops = f.get("stops")
    stop_txt = "Non-stop" if stops == 0 else (f"{stops} stop(s)" if stops else "")
    chips = []
    if f.get("aircraft_name") or f.get("aircraft_code"):
        chips.append(f.get("aircraft_name") or f"Aircraft {f.get('aircraft_code')}")
    if stop_txt:
        chips.append(stop_txt)
    if f.get("also_sold_as"):
        chips.append("Also sold as " + ", ".join(f["also_sold_as"]))
    if f.get("status"):
        chips.append(f"Status: {f['status']}")
    chip_html = "".join(f'<span class="fx-chip">{e(c)}</span>' for c in chips)

    return f"""
<div class="fx-card">
  <div class="fx-top"><span>{pretty_date(dep.get("date_local"))}</span>
    <span class="fx-badge">{e(f.get("flight"))}</span></div>
  <div class="fx-row">
    <div class="fx-pt"><div class="fx-time">{e(dep.get("time_local")) or "--:--"}</div>
      <div class="fx-ap">{e(dep.get("airport")) or "?"}</div>
      <div class="fx-term">{term(dep.get("terminal"))}</div></div>
    <div class="fx-mid">{e((f.get("duration") or "").replace(" hours", "h").replace(" minutes", "m"))}<div class="fx-line"></div></div>
    <div class="fx-pt"><div class="fx-time">{e(arr.get("time_local")) or "--:--"}{plus}</div>
      <div class="fx-ap">{e(arr.get("airport")) or "?"}</div>
      <div class="fx-term">{term(arr.get("terminal"))}</div></div>
  </div>
  {tz_html}
  <div class="fx-chips">{chip_html}</div>
</div>"""


def render_results(summary, data, caution=""):
    parts = ['<div class="fx-wrap">']
    if data and data.get("error"):
        parts.append(paint(f'<div class="fx-err"><b>Could not get flight data.</b><br>{e(data["error"])}</div>', "#7a1410"))
    else:
        if summary:
            parts.append(paint(f'<div class="fx-sum">{e(summary)}</div>', "#0b1f3a"))
        flights = (data or {}).get("flights") or []
        if data and not flights and not summary:
            parts.append(paint('<div class="fx-sum">No flights found for those dates. '
                               'The flight may operate on other days.</div>', "#0b1f3a"))
        for f in flights[:7]:
            parts.append(paint(flight_card(f), "#ffffff").replace(
                '<span style="color:#ffffff !important;" class="fx-plus">',
                '<span style="color:#ffd166 !important;" class="fx-plus">'))
        if data and data.get("total_found", 0) > 7:
            parts.append(paint(f'<div class="fx-foot">Showing 7 of {e(data["total_found"])} flights.</div>', "#8a8f98"))
    if caution and not (data and data.get("error")):
        parts.append(paint(f'<div class="fx-sum">{e(caution)}</div>', "#0b1f3a"))
    parts.append("</div>")
    return "".join(parts)


# ------------------------------------------------------------
# App
# ------------------------------------------------------------
def err_box(title, detail):
    return ('<div class="fx-wrap">'
            + paint(f'<div class="fx-err"><b>{e(title)}</b><br>{e(detail)}</div>', "#7a1410")
            + "</div>")


def counter_html():
    return paint(f'<div class="fx-foot">API calls used this session: '
                 f'{agent.calls_used()} of {agent.MAX_SEARCHES} '
                 f'(repeats are free)</div>', "#8a8f98")


NEXT_CAUTION = ("This list may be incomplete. Times are local airport times. "
                "Seats, prices and live status are not included, so confirm "
                "with the airline before you book.")


def build_ui(app):
    import gradio as gr

    def search(text):
        text = (text or "").strip()
        if not text:
            return err_box("Nothing to search", "Please type a flight number, for example EK623."), counter_html()
        try:
            summary, data = agent.run_agent(app, text, thread_id="ui-1")
        except Exception as ex:
            return err_box("Something went wrong.", ex), counter_html()
        return render_results(summary, data), counter_html()

    def next_search(frm, to, after):
        # Direct tool call: no AI model involved, so it is fast and uses
        # exactly one OAG call (or none, if the answer is already saved).
        frm, to, after = (frm or "").strip(), (to or "").strip(), (after or "").strip()
        if not frm or not to:
            return err_box("Missing airport", "Please fill both From and To (for example LHE and DXB)."), counter_html()
        try:
            data = json.loads(agent.find_next_flights.invoke(
                {"departure_airport": frm, "arrival_airport": to, "after_local": after}))
        except Exception as ex:
            return err_box("Something went wrong.", ex), counter_html()
        if data.get("error"):
            return render_results("", data), counter_html()
        n = data.get("total_found", 0)
        summary = (f"{n} flight(s) from {frm.upper()} to {to.upper()} "
                   f"after {after or 'the start of today'} (local time).")
        if n == 0:
            summary = f"No flights found from {frm.upper()} to {to.upper()} in this time window."
        if data.get("more_flights_may_exist"):
            summary += " More flights exist later; search again with a later time."
        return render_results(summary, data, caution=NEXT_CAUTION), counter_html()

    with gr.Blocks(title="Flight Schedule Finder") as demo:
        gr.HTML(HERO)
        box = gr.Textbox(label="Flight number", placeholder="e.g. EK623 or PK279",
                         lines=1, max_lines=1)
        btn = gr.Button("Search flights", variant="primary")
        gr.Examples(examples=[["EK623"], ["PK279"], ["EK623 on 2026-12-08"],
                              ["Next flights from LHE to DXB after 23:00"]],
                    inputs=box, cache_examples=False)
        out = gr.HTML()

        gr.HTML(paint('<div class="fx-wrap"><div class="fx-sum"><b>Missed your flight?</b> '
                      'Find the next flights between two airports.</div></div>', "#0b1f3a"))
        with gr.Row():
            frm = gr.Textbox(label="From (airport code)", value="LHE", lines=1, max_lines=1)
            to = gr.Textbox(label="To (airport code)", placeholder="e.g. DXB", lines=1, max_lines=1)
            after = gr.Textbox(label="After (local time, e.g. 23:00)", placeholder="optional",
                               lines=1, max_lines=1)
        btn2 = gr.Button("Find next flights", variant="primary")
        out2 = gr.HTML()

        used = gr.HTML(counter_html())
        gr.HTML(URDU_NOTES)

        btn.click(search, inputs=box, outputs=[out, used])
        box.submit(search, inputs=box, outputs=[out, used])
        btn2.click(next_search, inputs=[frm, to, after], outputs=[out2, used])
    return demo


def main():
    from google.colab import userdata
    from langchain_google_genai import ChatGoogleGenerativeAI

    agent.OAG_KEY = (userdata.get("OAG_API_KEY") or "").strip()
    llm = ChatGoogleGenerativeAI(model=agent.MODEL_NAME,
                                 google_api_key=userdata.get("GEMINI_API_KEY"))
    app = agent.build_graph(llm, system_prompt=UI_PROMPT)
    build_ui(app).launch(share=SHARE_LINK, debug=False)


if __name__ == "__main__":
    main()
