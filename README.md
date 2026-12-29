# TripMate AI v6 — Research reliability and realistic budget/itinerary checks

This patch addresses a real exported trip in which Tavily returned 30 evidence records, but Groq failed a destination function call and none of the market prices were verified. The result showed zero known costs and included geographically impractical day visits.

## What's new
- Separate the Destination Explorer's real tool calls (plain-text acknowledgement) from its no-tool structured JSON synthesis. If the provider rejects a call, retain actual retrieved data, run a bounded app-directed search if needed, synthesize from real evidence, and mark recovery in the execution log. Do not show a stale failure message when recovery worked. An attraction's name must occur in a referenced result.
- Run separate focused price searches for hotel rooms, meals, round-trip transport and local transport, with an optional fifth attraction-fee query. Use Tavily's supported `include_raw_content: "text"` for budget searches and retain short literal price-bearing passages alongside snippets. Do not send full pages to the LLM. Source text is untrusted evidence, not commands.
- Recover prices directly with Python from matching currency, location, charging unit and exact quote. Explicit one-way route prices are doubled with the stated return-fare assumption. Use the agent only for remaining price evidence; all candidates still require validation. Wrong-route and ambiguous-price quotations are rejected. Unknown stays unknown. Prices are not live booking quotes.
- Treat unknown price totals as "Not established" in the dashboard and PDF/CSV rather than a zero-cost trip. The PDF includes actual price evidence and calculation notes when available.
- Conservative single-base scheduling: after geocoding, hold unmapped/unverified or distant (>75 km straight-line from the base) places for separate route planning. Include estimated inter-site and return buffers, reserve whole arrival/departure days for long or unverified non-flight transfers, and hold exposed high-altitude activities when freezing/site forecast unavailable. No verified road routes or winter access guarantees.
- Full chatbot routing, maps, weather, research, and spending caps are retained.

## Deployment
Apply on top of v5. Existing API keys and requirements are unchanged. New default `BUDGET_SEARCH_CALLS=4`, configurable 0–5. An existing Streamlit setting of 3 still works; 4 prioritizes the four core expense searches, 5 also allows attraction fees when needed. Extra queries use Tavily quota. Current service quota, source availability, market prices, road conditions, and date-specific opening times are not guaranteed. No external live test was performed with your API credentials; mock regression tests cover retrieval, price validation, schedule restrictions and app rendering.

---

# TripMate AI v5 — Smart request routing fix

**Fixed:** comprehensive travel-planning prompts entered on the Ask TripMate page were previously routed to the weather-only tool because the chat checked for the word "weather" before recognizing a trip-planning request.

- Complete trip requests now take priority and transfer the original prompt into **Plan a trip → Describe your trip** automatically.
- Travel Coordinator extracts the details immediately. Review them and click **Confirm & generate travel plan** once. Full destination research, forecast, maps, itinerary, budget and packing tools then run in the established v4 workflow.
- Normal destination questions continue to use actual Tavily search. Weather-only questions continue to use Open-Meteo. Explicit combined discovery + weather questions retrieve both rather than ignoring the discovery request.
- Regional trip preferences, including specific destinations and winter planning requirements, are retained in the coordinator's notes. This application still uses a primary trip base and does not guarantee exact driving routes or multi-hotel booking availability.
- If the local language-based intent router does not recognize a full trip request, select **Plan a trip → Describe your trip** directly. This is also the immediate workaround for older versions.

**Deployment:** Apply the patch on top of v4. No new API keys, packages or folders. The new regression tests use mock provider data and Streamlit's actual AppTest UI interaction. Live calls require your existing API credentials.

---

# TripMate AI v4 — Evidence-based budget planner

The Budget tab now displays a **group spending allocation** (Travel, Food, Stay, Recreation, Emergency / buffer), an independent **known cost estimate**, price ranges, missing-price status, a doughnut chart, daily expenses and links to source quotations. All caps add up to the submitted budget exactly to two decimal places.

- The Destination Explorer uses the existing real Tavily tool for up to 3 additional focused pricing searches by default (hotel/food, transportation, and recreation when relevant). The same Groq model extracts candidate price quotes; Python checks the literal quote against the returned snippet, verifies location, requested currency and charging unit, and calculates the cost from the quote rather than trusting the LLM's amount.
- The itinerary tool scales daily meals, rooms × nights, round-trip tickets, local travel, and entrance fees by the relevant traveler/group count. It uses the midpoint of explicit price ranges and retains the low/high estimates. Explicit one-way quotes are doubled as a stated assumption; per-person meal quotes are multiplied by three meals/day. Currency mismatches, ambiguous units and unsupported prices remain unknown. Starting-from-only prices are not accepted as reliable full estimates. Quoted prices can be stale, incomplete or not available for the chosen dates; cross-check the linked source.
- If some prices are missing, the spending allocation reserves up to 10% of the total budget for emergencies (when affordable), funds the known estimates, and splits remaining funds among incomplete categories with relative default weights Travel 40, Food 20, Stay 30, Recreation 10. These are **planning limits, not estimates of real market prices**. No paid recreation is allocated if it is known to be unnecessary; no overnight lodging for a day trip. If known prices exceed the budget, essentials are prioritized, the shortfall is shown and the plan is not represented as affordable. If all estimates are complete, surplus is shown as unallocated buffer.
- Exported CSV, PDF and JSON include the spending allocation. Existing chat, destination search, weather, maps and four-agent/three-primary-tool architecture are retained.

**Deployment:** Apply the v4 files in their matching directories on top of v3. No new dependency or API key. Existing Streamlit secrets remain unchanged. Optionally set `BUDGET_SEARCH_CALLS = "3"` (0–3) in Streamlit Secrets. This is in addition to the normal destination-search allowance; extra searches and one additional Groq extraction may use more quota. All source verification is conservative; when a quote cannot be checked, the price stays unknown.

---

# TripMate AI v3 — Travel assistant + planner

**New in v3**
- **Ask TripMate** (default): conversational travel Q&A with chat history, direct answers, live Tavily search, actual sources and a map button for named recommendations. No trip dates or budget are required for a simple destination question.
- **Plan a trip**: natural-language/structured trip preferences, real destination research, maps and forecast-aware Python scheduling. Every requested day appears in the forecast table.
- **Map**: unambiguous OpenStreetMap/Nominatim feature coordinates for up to 12 researched places. Interactive CARTO basemap, day colors, hover names, addresses and navigation links. Unresolved places show search links, never invented pins.
- **Weather**: Open-Meteo destination and batched site-specific forecasts, snowfall in cm, temperature, precipitation, wind, advice and a Refresh forecasts/rebuild schedule button. Outdoor and mixed/unknown activities are excluded if adverse weather is detected at the site or base. Unavailable forecast days are marked tentative; no long-range daily weather is invented.
- **Conversation**: weather questions go to Open-Meteo directly; trip-related follow-ups can use the saved plan. Substantive destination questions execute Tavily; failed search or AI synthesis is disclosed.

**Keys:** Existing GROQ_API_KEY and TAVILY_API_KEY, same model. No new required API key or Python dependency. Maps use public Nominatim only for modest, user-initiated lookups with an application-wide 1.1-second minimum request interval per process, 24-hour in-memory cache, identified User-Agent and OSM attribution. This is not a high-volume public geocoding service. For a larger deployment configure a compatible self-hosted or approved geocoder using NOMINATIM_URL (full search endpoint) and NOMINATIM_USER_AGENT. Do not scale public Nominatim traffic across workers. See https://operations.osmfoundation.org/policies/nominatim/. The map is a point map, not a computed driving route; directions links open Google Maps. Only verified matches get pins and coordinates can represent feature centers rather than entrances.

Open-Meteo offers up to 16 forecast days including the current day; areas and dates outside available coverage cannot be forecast accurately. Use refresh closer to departure. Check official road advisories, winter access, opening hours and local weather; map pins and forecasts are not guarantees of safety.

**Testing:** `python -m pytest -q` runs the offline test suite. The new tests cover the exact Swat Q&A through real CrewAI tool execution with mocked provider responses, fallback search, no-fabrication handling, OSM matching, batched site weather, snow exclusion, missing-day rows and dashboard rendering. Live keys must be checked separately via the app.

---

# TripMate AI
**Explore smarter. Travel better.** A genuine multi-agent travel planner with CrewAI, Groq, Tavily and Open-Meteo. Four specialized agents, three executable tools, and a responsive Streamlit dashboard.

## How it works

1. Travel Coordinator — parses a natural-language request or reviews a validated structured form. Missing essentials block execution. Natural-language requests require explicit confirmation.
2. Destination Explorer — selects search queries and calls the real Tavily REST tool. Returned snippets and source IDs are stored per trip. The agent extracts candidates and estimates; unknown costs remain unknown.
3. Weather Specialist — calls the Open-Meteo geocoder and forecast tool for the validated destination and dates. Partial and unavailable forecasts are explicit.
4. Itinerary Architect — calls the native Python tool, which sorts activities, assigns non-overlapping time blocks, calculates group costs and contingency, and returns structured data. The dashboard uses tool output instead of LLM arithmetic.

This is an explicitly sequenced four-agent workflow, implemented as staged CrewAI sequential Crew kickoffs with validated Python state between them. This allows the application to pause for clarification, validate source IDs and recover from a skipped tool without falsely claiming the agent performed it. Recovery tool calls are flagged in the activity log. There are exactly three custom primary tools. No OpenAI API required. No booking/payment functionality.

## 1. Get your API keys

| Service | Link | Configuration |
|---|---|---|
| Groq | https://console.groq.com/keys | GROQ_API_KEY |
| Tavily | https://app.tavily.com/ | TAVILY_API_KEY |
| Open-Meteo | https://open-meteo.com/ | No API key for non-commercial public API |

Default LLM: **groq/openai/gpt-oss-20b** (Groq-hosted GPT OSS 20B). It supports tool calling. Change GROQ_MODEL to another Groq tool-capable model available to your account if needed. Use the prefix `groq/` before the Groq model ID. Free quotas are limited; check https://console.groq.com/docs/rate-limits and your account. Initial Tavily destination research is limited to 3 live calls per trip by default, plus up to 3 targeted budget research searches. Open-Meteo licenses/usage: https://open-meteo.com/en/pricing.

## 2. Run locally — Windows + VS Code

Extract the ZIP. Open the extracted **tripmate_ai** directory in VS Code. Ensure the terminal is in the same folder as app.py. Install Python 3.12 from python.org (recommended/tested).

PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If activation is blocked, use the venv Python directly instead:
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open the .env file in VS Code and replace the placeholder keys, without quotes or extra whitespace. Do not commit .env.

```powershell
python -m streamlit run app.py
```

Browser address: http://localhost:8501

## 3. Deploy on Streamlit Community Cloud

1. Create a new GitHub repository (for example, tripmate-ai).
2. Upload the **contents** of the extracted tripmate_ai folder to the repo root. Include hidden .streamlit and .github directories, .gitignore and .env.example. Do not upload .env, actual keys, .venv, or cache files. The root should have app.py and requirements.txt.
3. Open https://share.streamlit.io/ and sign in with GitHub.
4. Create app, choose your repo, branch main, main file path **app.py**.
5. Open Advanced settings and choose Python **3.12**.
6. Paste these TOML secrets (replace the placeholders):
   
```toml
GROQ_API_KEY = "your_actual_groq_key"
TAVILY_API_KEY = "your_actual_tavily_key"
GROQ_MODEL = "groq/openai/gpt-oss-20b"
MAX_SEARCH_CALLS = "3"
REQUEST_TIMEOUT = "20"
```

7. Save and deploy. CrewAI has substantial dependencies: initial installation can take several minutes. Open the app logs if deployment fails.
8. Test using a short trip beginning within the next few days. Check "Behind your travel plan" to verify the three actual tool execution events.

Official deployment docs: https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy

**Quota protection:** Public deployment uses your Groq and Tavily keys on the server; anyone who can access the app may consume your quota. Restrict access if possible, or keep it private for your course demonstration. No keys are requested from end users or exposed in the UI. This student version does not include multi-user authentication, persistent accounts, per-user rate limits or a booking system.

## 4. Example requests

Use actual future dates relative to today:

- Plan a 3-day trip from Mingora to Islamabad, Pakistan, starting tomorrow for 2 people, PKR 50,000. Include local food, nature and history.
- Plan a 5-day trip to Karimabad, Pakistan, from Islamabad next month for 2 travelers with PKR 100,000, starting on the 15th. I enjoy photography and nature.
- Plan a 3-day trip from Lahore to Istanbul, Türkiye, starting next Monday, 1 traveler, USD 800. Exclude flights from the budget.

When using Open-Meteo, choose a specific town or city, country rather than an entire valley or country. If a geocoder match is ambiguous, refine the destination.

## 5. Testing

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Tests cover mocked genuine HTTP request paths, failure handling, cache and limits, forecast coverage, ambiguity, budgeting, weather-aware scheduling, unknown costs, source filtering, CrewAI agent initialization, orchestration fallback, export and Streamlit rendering. Test inputs are synthetic only and never used in the production UI.

Optional **live** checks consume quota and require actual valid keys and internet access:

```powershell
python live_smoke.py
python live_smoke.py --crew
```

The first exercises real Tavily and Open-Meteo. The second runs all four agents and three tools. Inspect status and recovery markers. A tool executed through recovery is real but is not an agent-selected call. Live keys are not included with the ZIP.

## Structure

```
tripmate_ai/
├── app.py                        # Streamlit entry point
├── tripmate/
│   ├── agents.py                  # Four CrewAI agents
│   ├── workflow.py                # Tasks, staged orchestration
│   ├── config.py                  # Environment/secrets
│   ├── models.py                  # Pydantic contracts
│   ├── state.py                   # Per-trip tool data and event log
│   ├── tools/
│   │   ├── destination_search.py  # Tavily search API
│   │   ├── weather_checker.py     # Open-Meteo APIs
│   │   └── itinerary_generator.py # Deterministic planner
│   └── ui/
│       ├── dashboard.py           # Results and activity
│       ├── export.py              # PDF, CSV, text
│       └── styles.css             # Responsive travel theme
├── tests/
├── .streamlit/config.toml
├── .github/workflows/tests.yml
├── .env.example
├── .gitignore
├── requirements.txt
├── requirements-dev.txt
├── live_smoke.py
└── README.md
```

## Important limitations

- The search agent extracts information from Tavily snippets, not independently verified booking inventory. Original source links are shown. Source ID validation prevents invented URLs, but cannot guarantee every extracted fact is correct.
- Prices must be supported in the requested currency; unsupported or other-currency prices remain unknown rather than being exchanged using invented rates. Known estimated costs exclude unknown expenses and are not a guaranteed total. The app does not guarantee staying within a budget, find an optimal itinerary or book any service.
- Itinerary tool uses a simple heuristic: interest ranking, weather, room assumptions, 30-minute buffers, opening times where supplied, and daily pace. No mapping/navigation API: actual road journey times, closure days, route distances, check-in times, geographic grouping and accessibility should be verified independently. Arrival/departure blocks are placeholders. Maximum trip duration 14 days and 20 travelers.
- Weather is an actual forecast when available; no invented weather beyond the provider horizon (up to 16 days). Not a travel safety guarantee.
- Search/cache and plan state are per browser session and trip, not shared persistently. Repeated UI reruns do not trigger extra requests. A new generation performs a new run.
- PDF is generated locally with ReportLab; standard built-in fonts may not render some non-Latin scripts well. Use JSON or text for full Unicode data.
- Hero photograph uses a remotely loaded Creative Commons Wikimedia image (no separate API/key required); a dark forest-green background remains if it cannot load. Photo: Zawar sheikh, [Attabad lake, Hunza Valley, Pakistan](https://commons.wikimedia.org/wiki/File:Attabad_lake,_Hunza_Valley,_Pakistan.jpg), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/); display crop only.

## Troubleshooting

- **Missing API keys:** configure the secrets in Streamlit Advanced settings or local .env.
- **401 / 403:** verify key and model access in provider dashboards.
- **429 / rate limit:** wait for provider reset. Try a shorter trip or plan later; avoid repeated clicks. The default model may have low requests/tokens per minute.
- **LLM output validation failure:** try structured input, use a more capable Groq tool-capable model supported by your account, or rerun once. The app displays partial results rather than fabricating output.
- **Tavily no prices:** try a more specific destination. Unknown costs are intentionally not assumed zero.
- **Weather unavailable:** use a specific city and country; for distant dates, check again closer to departure.
- **Dependency error:** use Python 3.12 and a fresh virtual environment. Check the exact version in deployment logs.
- **Hero image unavailable:** no functional impact.

