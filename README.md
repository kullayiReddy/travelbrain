# TravelBrain — Multi-Agent AI Travel Planner

TravelBrain is a multi-agent AI travel planning system built with **LangGraph**, **FastAPI**, and live **Open-Meteo** weather forecasting. Describe your trip in plain English—or use the interactive Trip Builder—and watch a coordinated team of specialized AI agents plan your destination brief, flights & transit, accommodation, weather & packing, activities & dining, day-by-day itinerary, and budget breakdown in real time.

## Architecture

```text
User Request
   │
   ▼
Destination Agent  (parses preferences, origin, budget, pace, interests & destination brief)
   │
   ├──► Flight & Transport Agent  (airports, route duration, airlines, fares, local transit)
   ├──► Accommodation Agent       (budget, mid-range & luxury stays + optional Tavily search)
   ├──► Weather Advisor Agent     (live Open-Meteo / OpenWeather forecast + packing advice)
   └──► Activities & Dining Agent (personalized attractions, hidden gems & local food)
   │
   ▼
Itinerary & Budget Agent  (day-by-day morning/afternoon/evening plan + cost breakdown)
   │
   ▼
Final Synthesizer Agent   (executive summary + polished Markdown travel guide)
```

## Zero-Friction Defaults

- **Auto-detected LLM Providers**: Automatically uses `OPENROUTER_API_KEY` (OpenRouter), `GOOGLE_API_KEY` (Gemini), `GROQ_API_KEY` (Groq), or `OPENAI_API_KEY` (OpenAI). You can also enter/switch keys from the in-app **Settings** drawer.
- **100% Live Listings & Real Photos**: No preconfigured destination hotels or attractions — TravelBrain pulls live destination overviews, districts, stays, attractions, dining spots, and photography from **Wikivoyage**, **Wikipedia**, **Wikimedia Commons**, **OpenStreetMap (Photon)**, and **Open-Meteo** (plus optional **Tavily** live web search & images).
- **Live Free Weather**: Uses **Open-Meteo** geocoding + 7-day forecast with no API key required (and automatically upgrades to OpenWeather if `OPENWEATHER_API_KEY` is set).
- **Local SQLite Persistence**: Trips, follow-up conversations, and structured plans are automatically saved to `data/travelbrain.db` — zero external database setup required.

## Quick Start

```bash
uv venv .venv --python 3.10
uv pip install -e . --python .venv/Scripts/python.exe
.venv/Scripts/python.exe app.py
```

Open **[http://127.0.0.1:8000](https://travelbrain-r5ix.onrender.com/)** in your browser.

## Optional Environment Variables

Copy `.env.example` to `.env` to configure any optional providers:

| Variable | Purpose |
|---|---|
| `OPENROUTER_API_KEY` | OpenRouter inference (first auto-detected priority) |
| `OPENROUTER_MODEL` | OpenRouter model slug (default: `openai/gpt-4o-mini`) |
| `OPENROUTER_WEB_SEARCH` | Set `true` to enable OpenRouter web plugin (extra fee) |
| `GOOGLE_API_KEY` | Google Gemini planning |
| `GROQ_API_KEY` | Groq inference |
| `OPENAI_API_KEY` | OpenAI inference |
| `TAVILY_API_KEY` | Optional extra live web listings & images |
| `AVIATIONSTACK_API_KEY` | Live airline reference data |
| `OPENWEATHER_API_KEY` | Optional alternative to free Open-Meteo weather |

## Features

- **Real-time SSE Agent Streaming** — watch each specialized agent run in parallel with live status badges and timings
- **Multi-Tab Interactive Workspace** — Overview Plan, Day-by-Day Itinerary, Flights & Transit, Hotels, Live Weather & Forecast chart, Activities & Food, and interactive SVG Budget Breakdown chart
- **Trip Builder Drawer** — structured form for origin, destination, dates, duration, travelers, budget, pace, and interest chips
- **Follow-Up Refinements** — ask follow-up questions on any saved trip (*"Make Day 2 more relaxed and vegetarian-friendly"*)
- **Export & Themes** — copy Markdown, download `.md`, export JSON, print-friendly view, and Light/Dark mode
- **MCP Server (`mcp_server.py`)** — exposes TravelBrain's full planner, live listings, route comparison, weather, FX rates, and saved trips over Model Context Protocol (`stdio`)

## MCP Server Setup (Antigravity / Claude Desktop / Cursor)

Run TravelBrain as an MCP server over `stdio`:

```bash
.venv/Scripts/python.exe mcp_server.py
```

Example MCP client config:

```json
{
  "mcpServers": {
    "travelbrain": {
      "command": "C:/path/to/travelbrain/.venv/Scripts/python.exe",
      "args": ["C:/path/to/travelbrain/mcp_server.py"]
    }
  }
}
```

Exposed tools include `plan_trip`, `clarify_trip_request`, `compare_routes`, `get_destination_overview`, `get_destination_weather`, `search_live_hotels`, `search_live_attractions_and_dining`, `get_currency_rates`, `reverse_geocode_location`, `list_saved_trips`, `get_saved_trip`, `delete_saved_trip`, and `get_provider_status`, plus resources `travelbrain://trips` and `travelbrain://trip/{trip_id}`.
