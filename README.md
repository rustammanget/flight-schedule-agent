# Flight Schedule Agent

An AI agent built with **LangGraph** that looks up airline schedules and finds the next flights on a route. It comes with a small web page built with **Gradio**.

![Screenshot 1](shot1.jpg)
![Screenshot 2](shot2.jpg)

## Why an agent and not a chatbot?

- **It chooses its own tools.** From free text it decides whether to look up one flight number (`get_flight_schedule`) or to search a route (`find_next_flights`).
- **Facts come from data, not from the model.** Flight times come from the OAG Flight Info API. Plain code does the arithmetic (time-zone shift, filtering by time, removing duplicates). The language model only words a short summary.
- **It says "not found" instead of guessing.** Errors from the API (wrong key, free limit reached, no flight found) are reported honestly.

## Features

- Look up a flight by number (for example `EK623`, `PK279`) with local departure and arrival times, terminals, duration and aircraft.
- **"Missed your flight?"** finds the next scheduled flights between two airports after a given local time, from any airline.
- A line on each card explains time-zone differences (for example "BAH clock is 2h behind LHE"), calculated from the data.
- Short safety notes in Urdu (Nastaliq script) at the bottom of the page.
- Saves API calls: every call is counted, answers are cached for an hour, a session limit protects the free quota, and invalid input never reaches the API.

## How it works

```
User -> Gradio page -> LangGraph agent (Gemini) -> tools -> OAG Flight Info API
```

| File | Purpose |
| --- | --- |
| `flight_agent_oag.py` | The agent: tools, API helper (counting and caching), LangGraph graph. Can be run on its own in the console. |
| `flight_ui.py` | The web page only. It uses the agent and does not change it. |
| `requirements.txt` | Python packages. |

## Run it in Google Colab

1. Get a free **OAG Flight Info** key (developers.oag.com) and a **Gemini** API key.
2. In Colab, open the key icon (Secrets), add `GEMINI_API_KEY` and `OAG_API_KEY`, and allow notebook access.
3. Upload `flight_agent_oag.py` and `flight_ui.py` to the Colab files panel.
4. Run in a cell:

```
%pip install -q gradio langgraph langchain-google-genai requests
%run flight_ui.py
```

5. Open the `gradio.live` link that appears. It is public while the cell runs, so do not share it: anyone with it can use your free quota.

If your Gemini model name is different, change `MODEL_NAME` at the top of `flight_agent_oag.py`.

## Limitations (please read)

- **Schedule only.** No live delays, cancellations, seats or prices.
- The "next flights" list **may be incomplete**. The free OAG plan returns at most 10 flights per call, and results depend on what the data source contains. Always confirm with the airline before you book.
- A terminal value of `0` in the data is treated as "unknown". This is an assumption.
- When no date is given, "today" means today's UTC date.
- Free OAG plan: about 1,000 calls. This is a learning project, not a production service. OAG data is not included in this repository; follow OAG's terms of use. This project is not affiliated with OAG.

## Ideas for the future

- Add destination weather as a second tool, so the agent has to choose between tools for one question.
- A connection checker (is there enough time between two flights?).
- Ask OAG's single-flight endpoint for more detail such as status, if the free plan allows it.

## Built with

Python, LangGraph, Google Gemini (`langchain-google-genai`), Gradio, requests.

## License

MIT
