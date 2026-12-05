# ============================================================
# Flight Schedule Agent - LangGraph + OAG Flight Info API
# Runs in Google Colab.
# ============================================================
#
# Colab Secrets needed (key icon on the left, notebook access ON):
#   GEMINI_API_KEY  -> your Gemini key
#   OAG_API_KEY     -> your OAG Primary Key
#
# If libraries are missing (separate cell):
#   %pip install -q langgraph langchain-google-genai requests
# ============================================================

import json
import re
import time
import requests
from datetime import datetime, timedelta, timezone

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

MODEL_NAME = "gemini-3.5-flash-lite"   # use the model name that worked for you
OAG_URL = "https://api.oag.com/flight-instances/"
OAG_KEY = None          # filled in main() (or by the UI)
MAX_SEARCHES = 40       # safety limit per run, protects your 1,000 free calls
CACHE_TTL_SECONDS = 3600  # the same question within an hour costs 0 calls
_cache = {}             # saves your free calls
_search_count = 0       # real calls made to OAG in this session


def calls_used():
    return _search_count

AIRCRAFT = {
    "77W": "Boeing 777-300ER", "773": "Boeing 777-300", "772": "Boeing 777-200",
    "77L": "Boeing 777-200LR", "388": "Airbus A380-800", "359": "Airbus A350-900",
    "35K": "Airbus A350-1000", "333": "Airbus A330-300", "332": "Airbus A330-200",
    "320": "Airbus A320", "32N": "Airbus A320neo", "321": "Airbus A321",
    "32Q": "Airbus A321neo", "319": "Airbus A319", "788": "Boeing 787-8",
    "789": "Boeing 787-9", "738": "Boeing 737-800", "73H": "Boeing 737-800",
    "7M8": "Boeing 737 MAX 8", "744": "Boeing 747-400",
}


def split_flight_number(text):
    """EK-623 / ek 623 / EK623 -> ('EK', '623')"""
    s = re.sub(r"[^A-Za-z0-9]", "", text).upper()
    m = re.fullmatch(r"([A-Z0-9]{2})(\d{1,4})", s)
    return (m.group(1), m.group(2)) if m else None


def _clean_terminal(t):
    """The service sometimes sends "0" when the terminal is not known."""
    t = str(t).strip() if t is not None else ""
    return None if t in ("", "0", "00") else t


def _utc_offset_minutes(side):
    """Local time minus UTC time at one airport, worked out from the data."""
    try:
        local = datetime.strptime(
            f"{side['date']['local']} {side['time']['local']}", "%Y-%m-%d %H:%M")
        utc = datetime.strptime(
            f"{side['date']['utc']} {side['time']['utc']}", "%Y-%m-%d %H:%M")
        return int((local - utc).total_seconds() // 60)
    except Exception:
        return None


def _side(x):
    return {
        "airport": (x.get("airport") or {}).get("iata"),
        "terminal": _clean_terminal(x.get("terminal")),
        "date_local": (x.get("date") or {}).get("local"),
        "time_local": (x.get("time") or {}).get("local"),
    }


def simplify(rec):
    """Keep only the useful fields, and do the arithmetic in code."""
    mins = rec.get("elapsedTime")
    ac = (rec.get("aircraftType") or {}).get("iata")
    carrier = (rec.get("carrier") or {}).get("iata", "")
    dep_off = _utc_offset_minutes(rec.get("departure") or {})
    arr_off = _utc_offset_minutes(rec.get("arrival") or {})
    shift = (arr_off - dep_off) if (dep_off is not None and arr_off is not None) else None
    out = {
        "flight": f"{carrier}{rec.get('flightNumber')}",
        "type": rec.get("flightType"),
        "departure": _side(rec.get("departure") or {}),
        "arrival": _side(rec.get("arrival") or {}),
        "duration": f"{int(mins) // 60} hours {int(mins) % 60} minutes"
                    if isinstance(mins, (int, float)) else None,
        # minutes the arrival airport clock is ahead (+) or behind (-) the
        # departure airport clock. Explains why the clock times alone do not
        # add up to the flight duration.
        "time_zone_shift_minutes": shift,
        "aircraft_code": ac,
        "aircraft_name": AIRCRAFT.get(ac),
        "stops": (rec.get("segmentInfo") or {}).get("numberOfStops"),
        "also_sold_as": [
            f"{m.get('code', '')}{m.get('serviceNumber', '')}"
            for m in (rec.get("codeshare") or {}).get("marketingFlights", [])
        ],
    }
    # If the service ever sends live status, pass it through untouched.
    for k in ("status", "statusDetails", "delay"):
        if k in rec:
            out[k] = rec[k]
    return out


def _error(msg, code=None):
    out = {"error": msg}
    if code:
        out["status_code"] = code
    return json.dumps(out)


def _call_oag(params):
    """The ONLY place that talks to OAG, so every call is counted and cached.
    Returns (body, None) on success or (None, error_json) on failure."""
    global _search_count
    key = tuple(sorted((k, str(v)) for k, v in params.items()))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL_SECONDS:
        return hit[1], None                      # saved answer: no call used
    if not OAG_KEY:
        return None, _error("API key is missing")
    if _search_count >= MAX_SEARCHES:
        return None, _error("search limit reached for this session")
    _search_count += 1                           # counted before the call
    try:
        r = requests.get(OAG_URL, params=params,
                         headers={"Subscription-Key": OAG_KEY}, timeout=30)
    except Exception as e:
        return None, _error(f"network problem: {e}")
    if r.status_code != 200:
        reasons = {401: "API key is wrong", 403: "key not allowed for this API",
                   429: "free request limit finished"}
        return None, _error(reasons.get(r.status_code,
                                        f"service returned code {r.status_code}"),
                            r.status_code)
    body = r.json()
    _cache[key] = (time.time(), body)            # errors are never saved
    return body, None


@tool
def get_flight_schedule(flight_number: str, date_from: str = "", date_to: str = "") -> str:
    """Get the scheduled flights for a flight number such as EK623 or PK279.
    Dates are optional, format YYYY-MM-DD (local departure date). If no dates
    are given, the next 7 days are searched. Returns JSON or an error."""
    parts = split_flight_number(flight_number)
    if not parts:
        return _error("flight number format not understood")
    carrier, number = parts

    today = datetime.now(timezone.utc).date()
    start = date_from or today.isoformat()
    end = date_to or (today + timedelta(days=6)).isoformat()
    body, err = _call_oag({
        "CarrierCode": carrier, "FlightNumber": number,
        "DepartureDateTime": f"{start}/{end}", "CodeType": "IATA", "version": "v2",
    })
    if err:
        return err

    flights = [simplify(x) for x in body.get("data", [])]
    return json.dumps({
        "source": "OAG Flight Info API",
        "fetched_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "searched_dates": f"{start} to {end}",
        "total_found": (body.get("paging") or {}).get("totalCount", len(flights)),
        "flights": flights,
        "note": "Scheduled times are local airport times. Live delay or gate "
                "information is NOT included unless a status field is present.",
    })


def _parse_after(text):
    """'' -> today 00:00 | 'HH:MM' -> today | 'YYYY-MM-DD[ HH:MM]' -> that."""
    text = (text or "").strip()
    today = datetime.now(timezone.utc).date()
    if not text:
        return datetime(today.year, today.month, today.day)
    for fmt in ("%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            t = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt == "%H:%M":
            t = datetime(today.year, today.month, today.day, t.hour, t.minute)
        return t
    return None


def _departure_dt(f):
    try:
        d = f["departure"]
        return datetime.strptime(f"{d['date_local']} {d['time_local']}", "%Y-%m-%d %H:%M")
    except Exception:
        return datetime.max


@tool
def find_next_flights(departure_airport: str, arrival_airport: str,
                      after_local: str = "", hours: int = 24) -> str:
    """Find the next scheduled passenger flights between two airports, from any
    airline (not one flight number). Use IATA airport codes such as LHE, DXB.
    after_local is the local time at the departure airport, as HH:MM (today) or
    YYYY-MM-DD HH:MM; leave empty to start from the beginning of today.
    hours is how long a window to search (1 to 72). Returns JSON or an error."""
    dep = (departure_airport or "").strip().upper()
    arr = (arrival_airport or "").strip().upper()
    if not (re.fullmatch(r"[A-Z]{3}", dep) and re.fullmatch(r"[A-Z]{3}", arr)):
        return _error("airport codes must be 3 letters, for example LHE and DXB")
    after = _parse_after(after_local)
    if after is None:
        return _error("time not understood; use HH:MM or YYYY-MM-DD HH:MM")
    try:
        hours = max(1, min(int(hours or 24), 72))
    except Exception:
        hours = 24

    # The search window starts at the beginning of the hour, so a second search
    # in the same hour reuses the saved answer (0 calls). Flights before the
    # exact time are removed below, in code.
    start = after.replace(minute=0, second=0, microsecond=0)
    end = start + timedelta(hours=hours)
    body, err = _call_oag({
        "DepartureAirport": dep, "ArrivalAirport": arr,
        "DepartureDateTime": f"{start:%Y-%m-%dT%H:%M}/{end:%Y-%m-%dT%H:%M}",
        "Codeshare": "Operating", "ServiceType": "Passenger",
        "Limit": 10, "CodeType": "IATA", "version": "v2",
    })
    if err:
        return err

    raw = body.get("data", [])
    window_total = (body.get("paging") or {}).get("totalCount", len(raw))
    seen, kept = set(), []
    for f in sorted((simplify(x) for x in raw), key=_departure_dt):
        ident = (f.get("flight"), (f.get("departure") or {}).get("date_local"))
        if ident in seen or _departure_dt(f) < after:
            continue
        seen.add(ident)
        kept.append(f)

    return json.dumps({
        "source": "OAG Flight Info API",
        "fetched_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "route": f"{dep} to {arr}",
        "searched_from": f"{after:%Y-%m-%d %H:%M}",
        "searched_until": f"{end:%Y-%m-%d %H:%M}",
        "total_found": len(kept),
        "more_flights_may_exist": window_total > len(raw),
        "flights": kept,
        "note": "This list may be incomplete. Scheduled times are local airport "
                "times; no live status, seats or prices.",
    })


SYSTEM_PROMPT = """You are a flight information assistant for Pakistani travelers.

ALWAYS reply in very simple Urdu. Use no English words except flight numbers,
airport codes and times. Keep it short.

Rules:
1. For a question about ONE flight number, call get_flight_schedule. For a
   question about the next/other flights between two places (not one flight
   number), call find_next_flights with 3-letter airport codes (LHE, DXB...);
   if you are not sure of a code, ask the user. Pass the user's time as
   after_local; if none was given, say the search starts from the beginning of
   today. Call a tool only once per question and never repeat the same call
   (every call uses a limited free quota). Never guess times, terminals or
   days from memory.
2. Report only what the tool returned. If a field is missing, write
   "معلوم نہیں". Do not fill gaps.
3. If the tool returns an error, say honestly what it was in simple Urdu
   (for example: چابی میں مسئلہ / مفت حد ختم / نیٹ ورک کا مسئلہ) and stop.
4. If total_found is 0, say that no flight was found in the searched dates.
   Do not say the flight does not exist, because it may run on other dates.
   For find_next_flights always say the list may be incomplete (فہرست مکمل
   نہ بھی ہو سکتی ہے), and if more_flights_may_exist is true say that more
   flights exist later and the user can search again with a later time.
5. For each flight date give: تاریخ، روانگی (ہوائی اڈا، مقامی وقت، ٹرمینل)،
   آمد (ہوائی اڈا، مقامی وقت، ٹرمینل)، سفر کا دورانیہ، جہاز۔
   Show at most the first 7 results. Say all times are مقامی وقت.
   If time_zone_shift_minutes is not 0, add one short line saying the arrival
   airport's clock is that many hours ahead (آگے) or behind (پیچھے) the
   departure airport's clock, so the clock times differ from the duration.
6. Always add: یہ مقررہ شیڈول ہے، پرواز کی تازہ حالت یا تاخیر اس میں شامل
   نہیں، سفر سے پہلے ایئرلائن سے تصدیق کریں۔ (Skip this only if a status
   field is present in the data.)
7. End with: ماخذ and the fetched time.
"""


def build_graph(llm, system_prompt=None):
    """system_prompt is optional, so a UI can reuse this agent with its own
    wording. The text {today} inside a prompt is replaced by today's date."""
    tools = [get_flight_schedule, find_next_flights]
    llm_with_tools = llm.bind_tools(tools)

    def agent_node(state: MessagesState):
        today = datetime.now(timezone.utc).date().isoformat()
        prompt = (system_prompt or SYSTEM_PROMPT).replace("{today}", today)
        messages = [SystemMessage(content=prompt)] + state["messages"]
        return {"messages": [llm_with_tools.invoke(messages)]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(tools))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=MemorySaver())


def message_text(message):
    content = message.content
    if isinstance(content, list):
        return "\n".join(
            p if isinstance(p, str) else p.get("text", "")
            for p in content
            if isinstance(p, str) or (isinstance(p, dict) and p.get("type") == "text")
        )
    return content


def ask(app, text, thread_id="flight-1"):
    config = {"configurable": {"thread_id": thread_id}}
    result = app.invoke({"messages": [HumanMessage(content=text)]}, config)
    return message_text(result["messages"][-1])


def run_agent(app, text, thread_id="flight-1"):
    """Like ask(), but also returns the raw tool data of this turn (or None).
    A UI uses the raw data to draw cards without trusting the model's words."""
    config = {"configurable": {"thread_id": thread_id}}
    result = app.invoke({"messages": [HumanMessage(content=text)]}, config)
    msgs = result["messages"]
    last_human = max(i for i, m in enumerate(msgs) if m.type == "human")
    data = None
    for m in msgs[last_human + 1:]:
        if m.type == "tool":
            try:
                data = json.loads(m.content)
            except Exception:
                data = None
    return message_text(msgs[-1]), data


def main():
    global OAG_KEY
    from google.colab import userdata
    from langchain_google_genai import ChatGoogleGenerativeAI

    OAG_KEY = (userdata.get("OAG_API_KEY") or "").strip()
    gemini_key = userdata.get("GEMINI_API_KEY")
    llm = ChatGoogleGenerativeAI(model=MODEL_NAME, google_api_key=gemini_key)
    app = build_graph(llm)

    number = input("پرواز کا نمبر لکھیں (مثلاً EK623 یا PK279): ").strip()
    print("\n" + ask(app, f"Flight {number}: tell me its schedule."))

    while True:
        more = input("\nکوئی اور سوال یا دوسری پرواز؟ (ختم کرنے کے لیے خالی چھوڑ دیں): ").strip()
        if not more:
            print("اللہ حافظ!")
            break
        print("\n" + ask(app, more))


if __name__ == "__main__":
    main()
