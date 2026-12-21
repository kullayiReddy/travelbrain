/**
 * TravelBrain Frontend Controller
 * Real-time SSE multi-agent streaming, multi-tab structured workspace, SVG charts,
 * trip history, follow-up refinement, Trip Builder, and Settings.
 */
(function () {
  const esc = (s) => window.TravelMarkdown.escape(s);
  let activeCurrency = localStorage.getItem("tb_currency") || "USD";
  let currencyManuallySet = Boolean(localStorage.getItem("tb_currency_manual"));
  let fxRates = { USD: 1 };
  let fxMeta = { USD: { code: "USD", symbol: "$", name: "US Dollar", locale: "en-US" } };
  let fxCountryMap = {};
  let fxSource = "";

  const fmtMoney = (usdAmount) => {
    const num = Number(usdAmount) || 0;
    const rate = fxRates[activeCurrency] || 1;
    const meta = fxMeta[activeCurrency] || { symbol: "$", locale: "en-US" };
    const converted = Math.round(num * rate);
    return `${meta.symbol}${converted.toLocaleString(meta.locale)}`;
  };
  const convertUsdInText = (text) => {
    if (!text || activeCurrency === "USD" || !fxRates[activeCurrency]) return text;
    return String(text).replace(/\$\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?/g, (m, numStr) => {
      const val = parseFloat(String(numStr).replace(/,/g, ""));
      if (!Number.isFinite(val)) return m;
      return fmtMoney(val);
    });
  };
  const md = (s) => window.TravelMarkdown.render(convertUsdInText(s));
  const fxRateNote = () => {
    if (activeCurrency === "USD") return "";
    const rate = fxRates[activeCurrency];
    const meta = fxMeta[activeCurrency] || { symbol: "" };
    return rate ? `1 USD = ${meta.symbol}${rate.toFixed(rate >= 100 ? 0 : 2)} (${fxSource || "Live"})` : "";
  };
  const safeUrl = (u) => (typeof u === "string" && /^https?:\/\//i.test(u.trim()) ? u.trim() : "");

  function imgBanner(url, alt, overlayHtml = "", cls = "media-cover") {
    const src = safeUrl(url);
    const fallbackIcon = `<div class="media-fallback" aria-hidden="true">📍</div>`;
    return `
      <div class="${cls}">
        ${src
          ? `<img src="${esc(src)}" alt="${esc(alt)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove();this.parentElement.classList.add('img-broken');" />`
          : ""
        }
        ${fallbackIcon}
        ${overlayHtml}
      </div>`;
  }

  const WEATHER_EMOJI = {
    sun: "☀️",
    "cloud-sun": "⛅",
    cloud: "☁️",
    fog: "🌫️",
    rain: "🌧️",
    snow: "❄️",
    storm: "⛈️",
  };

  const BUDGET_COLORS = {
    flights: "#0ea5e9",
    accommodation: "#14b8a6",
    food: "#f59e0b",
    activities: "#8b5cf6",
    local_transport: "#ec4899",
    buffer: "#64748b",
  };

  const BUDGET_LABELS = {
    flights: "Flights",
    accommodation: "Accommodation",
    food: "Food & Dining",
    activities: "Activities & Entry",
    local_transport: "Local Transit",
    buffer: "Contingency Buffer",
  };

  const PIPELINE_NODES = [
    { agent: "destination", label: "Destination Agent" },
    { agent: "flights", label: "Transportation Agent" },
    { agent: "hotels", label: "Accommodation Agent" },
    { agent: "weather", label: "Weather Agent" },
    { agent: "activities", label: "Activities & Dining Agent" },
    { agent: "itinerary", label: "Itinerary & Budget Agent" },
    { agent: "final", label: "Final Synthesizer" },
  ];

  // App state
  let currentTripId = null;
  let currentPlan = null;
  let currentMessages = [];
  let isStreaming = false;
  let hotelTierFilter = "all";
  let activityCatFilter = "all";
  let budgetViewMode = "total"; // total | per_person | per_day
  let agentPanelExpanded = true;
  let userLocation = null; // { city, region, country, lat, lon, label }
  let pendingClarify = null; // { message, questions, answers }
  const agentStates = {};

  // DOM helpers
  const $ = (id) => document.getElementById(id);

  function showToast(msg) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => t.classList.add("hidden"), 2600);
  }

  // ---- Live Currency Exchange Rates ----
  async function loadCurrencyRates() {
    try {
      const res = await fetch("/api/currency/rates");
      if (!res.ok) return;
      const data = await res.json();
      fxRates = data.rates || { USD: 1 };
      fxCountryMap = data.country_map || {};
      fxSource = data.source || "Live";
      fxMeta = {};
      const sel = $("currencySelect");
      const list = data.supported || [{ code: "USD", symbol: "$", name: "US Dollar", locale: "en-US" }];
      list.forEach((c) => { fxMeta[c.code] = c; });
      if (!fxMeta[activeCurrency]) activeCurrency = "USD";
      sel.innerHTML = list
        .map((c) => `<option value="${esc(c.code)}" ${c.code === activeCurrency ? "selected" : ""}>${esc(c.code)} ${esc(c.symbol.trim())}</option>`)
        .join("");
      sel.value = activeCurrency;
      if (currentPlan && activeCurrency !== "USD") {
        renderPlan(currentPlan, $("topbarTitle").textContent);
      }
    } catch {
      // keep USD fallback silently
    }
  }

  function applyCurrencyFromCountry(countryCode, countryName) {
    if (!countryCode || currencyManuallySet) return;
    const target = fxCountryMap[countryCode.toUpperCase()];
    if (target && fxMeta[target] && target !== activeCurrency) {
      activeCurrency = target;
      localStorage.setItem("tb_currency", activeCurrency);
      $("currencySelect").value = activeCurrency;
      showToast(`Currency auto-set to ${target} (${fxMeta[target].symbol.trim()}) for ${countryName || countryCode}`);
      if (currentPlan) renderPlan(currentPlan, currentPlan.trip_title);
    }
  }

  // ---- Theme ----
  function initTheme() {
    const saved = localStorage.getItem("tb_theme") || "dark";
    applyTheme(saved);
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("tb_theme", theme);
    $("themeIconSun").classList.toggle("hidden", theme === "light");
    $("themeIconMoon").classList.toggle("hidden", theme === "dark");
  }

  // ---- Health & Config ----
  async function loadConfigStatus() {
    try {
      const res = await fetch("/api/config");
      const cfg = await res.json();
      const dot = $("statusDot");
      dot.classList.toggle("local", cfg.mode !== "ai");
      $("statusProvider").textContent = cfg.active_provider_label;
      $("statusWeather").textContent =
        cfg.live_weather === "openweather" ? "OpenWeather live" : "Open-Meteo live weather";

      // Update Settings modal badges
      const tag = (elId, keyObj) => {
        const el = $(elId);
        if (!el || !keyObj) return;
        el.textContent = keyObj.configured ? `✓ ${keyObj.source}` : "";
      };
      tag("sOpenRouterTag", cfg.keys.OPENROUTER_API_KEY);
      tag("sGeminiTag", cfg.keys.GOOGLE_API_KEY);
      tag("sGroqTag", cfg.keys.GROQ_API_KEY);
      tag("sOpenAITag", cfg.keys.OPENAI_API_KEY);
      tag("sTavilyTag", cfg.keys.TAVILY_API_KEY);
      tag("sAviationTag", cfg.keys.AVIATIONSTACK_API_KEY);
      tag("sOpenWeatherTag", cfg.keys.OPENWEATHER_API_KEY);

      $("sProvider").value = cfg.preferred_provider || "auto";
      $("sOpenRouterModel").value = cfg.keys.OPENROUTER_API_KEY?.model || "openai/gpt-4o-mini";
      $("sOpenRouterWebSearch").checked = Boolean(cfg.openrouter_web_search);
      $("sGeminiModel").value = cfg.keys.GOOGLE_API_KEY?.model || "gemini-2.5-flash";
      $("sGroqModel").value = cfg.keys.GROQ_API_KEY?.model || "llama-3.3-70b-versatile";
      $("sOpenAIModel").value = cfg.keys.OPENAI_API_KEY?.model || "gpt-4o-mini";
      $("settingsStatusBanner").innerHTML = `Active engine: <strong>${esc(cfg.active_provider_label)}</strong> <span class="mono">(${esc(cfg.active_model)})</span> · Live places: <strong>${esc(cfg.live_places || "osm+wiki")}</strong> · Weather: <strong>${esc(cfg.live_weather)}</strong>`;
    } catch {
      $("statusProvider").textContent = "API unreachable";
    }
  }

  // ---- Trips History ----
  async function loadTrips(query = "") {
    try {
      const url = query ? `/api/trips?q=${encodeURIComponent(query)}` : "/api/trips";
      const res = await fetch(url);
      const data = await res.json();
      const list = $("tripHistory");
      const trips = data.trips || [];

      if (!trips.length) {
        list.innerHTML = `<div class="history-empty">${query ? "No matching trips." : "Your planned trips will appear here."}</div>`;
        return;
      }

      list.innerHTML = trips
        .map(
          (t) => `
        <div class="history-item ${t.id === currentTripId ? "active" : ""}" data-id="${esc(t.id)}">
          <div class="history-meta">
            <div class="history-title">${esc(t.title)}</div>
            <div class="history-sub">${esc(t.budget_tier || "mid-range")} · ${t.travelers || 1} traveler(s)</div>
          </div>
          <button class="history-delete" type="button" data-del="${esc(t.id)}" title="Delete trip">✕</button>
        </div>`
        )
        .join("");

      list.querySelectorAll(".history-item").forEach((item) => {
        item.addEventListener("click", (e) => {
          if (e.target.closest(".history-delete")) return;
          openTrip(item.dataset.id);
          closeSidebarMobile();
        });
      });
      list.querySelectorAll(".history-delete").forEach((btn) => {
        btn.addEventListener("click", async (e) => {
          e.stopPropagation();
          const id = btn.dataset.del;
          await fetch(`/api/trips/${encodeURIComponent(id)}`, { method: "DELETE" });
          if (id === currentTripId) resetToHome();
          loadTrips($("tripSearch").value);
          showToast("Trip deleted");
        });
      });
    } catch {
      // ignore transient errors
    }
  }

  async function openTrip(tripId) {
    try {
      const res = await fetch(`/api/trips/${encodeURIComponent(tripId)}`);
      if (!res.ok) return;
      const data = await res.json();
      const trip = data.trip;
      currentTripId = trip.id;
      currentPlan = trip.plan;
      currentMessages = trip.messages || [];
      renderPlan(currentPlan, trip.title);
      renderAgentPanelDone(currentPlan.agent_traces || [], currentPlan.total_elapsed_ms || 0);
      loadTrips($("tripSearch").value);
    } catch {
      showToast("Failed to load trip");
    }
  }

  function resetToHome() {
    currentTripId = null;
    currentPlan = null;
    currentMessages = [];
    hideClarifyCard();
    $("welcomeView").classList.remove("hidden");
    $("resultsView").classList.add("hidden");
    $("agentPanel").classList.add("hidden");
    $("exportActions").classList.add("hidden");
    $("followupBanner").classList.add("hidden");
    $("topbarTitle").textContent = "TravelBrain AI";
    $("topbarBadge").classList.add("hidden");
    $("promptInput").placeholder = "Describe your trip — e.g. 'Plan a 6-day Kyoto trip from Mumbai in April, mid-range budget'";
    loadTrips($("tripSearch").value);
  }

  // ---- Agent Live Pipeline UI ----
  function initAgentPanel() {
    $("agentPanel").classList.remove("hidden");
    $("agentSpinner").classList.remove("hidden");
    $("agentCheck").classList.add("hidden");
    $("agentPanelHeading").textContent = "Coordinating 7 TravelBrain agents…";
    $("agentTotalTime").textContent = "";
    agentPanelExpanded = true;
    $("agentGrid").classList.remove("hidden");
    $("agentExpandBtn").textContent = "Hide trace";

    PIPELINE_NODES.forEach((n) => {
      agentStates[n.agent] = { label: n.label, status: "queued", msg: "Waiting…", source: "", elapsed_ms: 0 };
    });
    renderAgentGrid();
  }

  function renderAgentGrid() {
    $("agentGrid").innerHTML = PIPELINE_NODES.map((n) => {
      const s = agentStates[n.agent] || { status: "queued", msg: "Waiting…", source: "", elapsed_ms: 0 };
      const statusLabel =
        s.status === "running"
          ? "RUNNING"
          : s.status === "done"
          ? `${s.elapsed_ms}ms`
          : "QUEUED";
      return `
        <div class="agent-card ${s.status}">
          <div class="agent-card-top">
            <span class="agent-card-name">${esc(n.label)}</span>
            <span class="agent-card-status">${statusLabel}</span>
          </div>
          <div class="agent-card-msg">${esc(s.msg)}</div>
          ${s.source ? `<div class="agent-card-src">${esc(s.source)}</div>` : ""}
        </div>`;
    }).join("");
  }

  function renderAgentPanelDone(traces, totalMs) {
    if (!traces || !traces.length) return;
    $("agentPanel").classList.remove("hidden");
    $("agentSpinner").classList.add("hidden");
    $("agentCheck").classList.remove("hidden");
    $("agentPanelHeading").textContent = `All ${traces.length} agents completed`;
    $("agentTotalTime").textContent = totalMs ? `${(totalMs / 1000).toFixed(1)}s` : "";

    PIPELINE_NODES.forEach((n) => {
      const tr = traces.find((t) => t.agent === n.agent);
      if (tr) {
        agentStates[n.agent] = {
          label: tr.label || n.label,
          status: "done",
          msg: tr.summary || "Complete",
          source: tr.source || "",
          elapsed_ms: tr.elapsed_ms || 0,
        };
      }
    });
    renderAgentGrid();
    agentPanelExpanded = false;
    $("agentGrid").classList.add("hidden");
    $("agentExpandBtn").textContent = "Show trace";
  }

  // ---- Live User Location (GPS + Reverse Geocode) ----
  function updateLocationUI() {
    const btn = $("liveLocationBtn");
    const banner = $("locationBanner");
    if (userLocation && userLocation.city) {
      btn.classList.add("loc-active");
      btn.title = `Live GPS: ${userLocation.label}`;
      banner.classList.remove("hidden");
      $("locationBannerText").textContent = `📍 Live GPS origin: ${userLocation.label}`;
      if (!$("bOrigin").value.trim()) {
        $("bOrigin").value = userLocation.city;
      }
    } else {
      btn.classList.remove("loc-active");
      btn.title = "Use my live GPS location to compare Flight vs Train vs Drive vs Bus";
      banner.classList.add("hidden");
    }
  }

  function detectLiveLocation(onDone) {
    if (!navigator.geolocation) {
      showToast("Geolocation is not supported by this browser.");
      return;
    }
    showToast("Detecting your live location…");
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const { latitude: lat, longitude: lon } = pos.coords;
        try {
          const res = await fetch("/api/location/reverse", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ lat, lon }),
          });
          const data = await res.json();
          if (res.ok && data.location) {
            userLocation = data.location;
            updateLocationUI();
            applyCurrencyFromCountry(userLocation.country_code, userLocation.country);
            showToast(`Location set: ${userLocation.label}`);
            if (typeof onDone === "function") onDone(userLocation);
          } else {
            showToast("Could not resolve city name from GPS.");
          }
        } catch {
          showToast("Location lookup failed.");
        }
      },
      (err) => {
        showToast(
          err.code === 1
            ? "Location permission denied — enter your city manually."
            : "Could not get live location."
        );
      },
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 }
    );
  }

  // ---- Interactive Clarifying Questions ----
  function hideClarifyCard() {
    pendingClarify = null;
    $("clarifyCard").classList.add("hidden");
    $("clarifyCard").innerHTML = "";
  }

  function renderClarifyCard(message, data) {
    pendingClarify = {
      message,
      parsed: data.parsed || {},
      questions: data.questions || [],
      answers: {},
    };
    const card = $("clarifyCard");
    card.classList.remove("hidden");

    const qHtml = pendingClarify.questions
      .map((q) => {
        const qId = esc(q.id);
        let control = "";
        if ((q.options || []).length) {
          const isMulti = q.type === "multi";
          control = `<div class="clarify-options" data-qid="${qId}" data-multi="${isMulti ? "1" : "0"}">
            ${q.options
              .map(
                (opt) =>
                  `<button type="button" class="clarify-pill" data-val="${esc(opt.value)}">${esc(opt.label)}</button>`
              )
              .join("")}
          </div>`;
        } else {
          control = `<div class="clarify-text-row">
            <input type="text" class="clarify-input" data-qid="${qId}" placeholder="${esc(q.placeholder || "Type your answer…")}" />
            ${q.id === "origin" ? `<button type="button" class="btn-ghost" id="clarifyGpsBtn">📍 Use GPS</button>` : ""}
          </div>`;
        }
        return `
          <div class="clarify-q">
            <div class="clarify-q-label">${esc(q.question)}</div>
            ${control}
          </div>`;
      })
      .join("");

    card.innerHTML = `
      <div class="clarify-head">
        <div>
          <div class="clarify-title">Quick questions before we plan</div>
          <div class="clarify-sub">${esc(data.summary || "")}</div>
        </div>
        <button type="button" class="icon-btn clarify-close" id="clarifyCloseBtn" aria-label="Close">✕</button>
      </div>
      <div class="clarify-body">${qHtml}</div>
      <div class="clarify-actions">
        <button type="button" class="btn-secondary" id="clarifySkipBtn">Skip &amp; plan now</button>
        <button type="button" class="btn-primary" id="clarifyGoBtn">Plan with my answers</button>
      </div>
    `;

    card.querySelectorAll(".clarify-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        const group = pill.closest(".clarify-options");
        const qid = group.dataset.qid;
        const multi = group.dataset.multi === "1";
        if (multi) {
          pill.classList.toggle("active");
          pendingClarify.answers[qid] = [...group.querySelectorAll(".clarify-pill.active")].map((b) => b.dataset.val);
        } else {
          group.querySelectorAll(".clarify-pill").forEach((b) => b.classList.remove("active"));
          pill.classList.add("active");
          pendingClarify.answers[qid] = pill.dataset.val;
        }
      });
    });

    card.querySelectorAll(".clarify-input").forEach((inp) => {
      inp.addEventListener("input", () => {
        pendingClarify.answers[inp.dataset.qid] = inp.value.trim();
      });
    });

    const gpsBtn = $("clarifyGpsBtn");
    if (gpsBtn) {
      gpsBtn.addEventListener("click", () => {
        detectLiveLocation((loc) => {
          const inp = card.querySelector('.clarify-input[data-qid="origin"]');
          if (inp) inp.value = loc.city;
          pendingClarify.answers.origin = loc.city;
        });
      });
    }

    $("clarifyCloseBtn").addEventListener("click", hideClarifyCard);
    $("clarifySkipBtn").addEventListener("click", () => {
      const msg = pendingClarify.message;
      hideClarifyCard();
      runPlanning(msg, null, true);
    });
    $("clarifyGoBtn").addEventListener("click", () => {
      const { message: baseMsg, answers, parsed } = pendingClarify;
      const hints = {};
      if (parsed.destination) hints.destination = parsed.destination;
      if (answers.origin) hints.origin = answers.origin;
      if (answers.duration_days) hints.duration_days = parseInt(answers.duration_days, 10) || undefined;
      if (answers.travelers) hints.travelers = parseInt(answers.travelers, 10) || undefined;
      if (answers.budget_tier) hints.budget_tier = answers.budget_tier;
      if (answers.pace) hints.pace = answers.pace;
      if (answers.travel_dates) hints.travel_dates = answers.travel_dates;
      if (Array.isArray(answers.interests) && answers.interests.length) hints.interests = answers.interests;

      const extras = Object.entries(answers)
        .filter(([, v]) => (Array.isArray(v) ? v.length : Boolean(v)))
        .map(([k, v]) => `${k.replace(/_/g, " ")}: ${Array.isArray(v) ? v.join(", ") : v}`);
      const combined = extras.length ? `${baseMsg} (${extras.join("; ")})` : baseMsg;
      hideClarifyCard();
      runPlanning(combined, hints, true);
    });
  }

  // ---- SSE Streaming Request ----
  async function runPlanning(message, builderHints = null, skipClarify = false) {
    const trimmed = (message || "").trim();
    if (!trimmed || isStreaming) return;

    // Ask quick clarifying questions for new free-text prompts missing key details
    if (!skipClarify && !currentTripId && !builderHints) {
      $("sendBtn").disabled = true;
      try {
        const cRes = await fetch("/api/travel/clarify", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: trimmed, user_location: userLocation }),
        });
        if (cRes.ok) {
          const cData = await cRes.json();
          if (cData.needs_clarification && (cData.questions || []).length) {
            renderClarifyCard(trimmed, cData);
            $("sendBtn").disabled = false;
            return;
          }
        }
      } catch {
        // Proceed straight to planning if clarifier fails
      } finally {
        $("sendBtn").disabled = false;
      }
    }

    hideClarifyCard();
    isStreaming = true;
    $("sendBtn").disabled = true;
    $("welcomeView").classList.add("hidden");
    $("resultsView").classList.add("hidden");
    initAgentPanel();

    try {
      const res = await fetch("/api/travel/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: trimmed,
          trip_id: currentTripId,
          builder_hints: builderHints,
          user_location: userLocation,
        }),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || "Planning failed");
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() || "";

        for (const block of blocks) {
          let eventType = "message";
          let dataLine = "";
          block.split("\n").forEach((line) => {
            if (line.startsWith("event:")) eventType = line.slice(6).trim();
            if (line.startsWith("data:")) dataLine += line.slice(5).trim();
          });
          if (!dataLine) continue;
          const payload = JSON.parse(dataLine);
          handleStreamEvent(eventType, payload);
        }
      }
    } catch (err) {
      showToast("Error: " + err.message);
      $("agentSpinner").classList.add("hidden");
      $("agentPanelHeading").textContent = "Planning interrupted: " + err.message;
    } finally {
      isStreaming = false;
      $("sendBtn").disabled = false;
    }
  }

  function handleStreamEvent(event, data) {
    if (event === "init") {
      currentTripId = data.trip_id;
      $("topbarTitle").textContent = data.is_followup ? "Refining Trip…" : "Planning Trip…";
      $("topbarBadge").textContent = data.provider_label;
      $("topbarBadge").classList.remove("hidden");
    } else if (event === "agent_start") {
      if (agentStates[data.agent]) {
        agentStates[data.agent].status = "running";
        agentStates[data.agent].msg = "Analyzing & researching…";
        renderAgentGrid();
      }
    } else if (event === "brief_ready") {
      const b = data.trip_brief || {};
      if (b.destination) {
        $("topbarTitle").textContent = `${b.duration_days || 5}-Day ${b.destination}`;
      }
    } else if (event === "agent_done") {
      if (agentStates[data.agent]) {
        agentStates[data.agent] = {
          label: data.label,
          status: "done",
          msg: data.summary,
          source: data.source,
          elapsed_ms: data.elapsed_ms,
        };
        renderAgentGrid();
      }
    } else if (event === "complete") {
      currentPlan = data;
      currentTripId = data.trip_id;
      renderAgentPanelDone(data.agent_traces || [], data.total_elapsed_ms || 0);
      renderPlan(data, data.trip_title || `${data.trip_brief?.duration_days || ""}-Day ${data.trip_brief?.destination || "Trip"}`);
      loadTrips($("tripSearch").value);
      $("promptInput").value = "";
      autoSizeComposer();
    } else if (event === "error") {
      showToast("Error: " + (data.message || "Unknown error"));
    }
  }

  // ---- Rendering the Multi-Tab Workspace ----
  function renderPlan(plan, title) {
    if (!plan) return;
    const brief = plan.trip_brief || {};
    const flights = plan.flight_data || {};
    const hotels = plan.hotel_data || {};
    const weather = plan.weather_data || {};
    const activities = plan.activities_data || {};
    const itin = plan.itinerary_data || {};
    const bb = itin.budget_breakdown || {};

    $("welcomeView").classList.add("hidden");
    $("resultsView").classList.remove("hidden");
    $("exportActions").classList.remove("hidden");
    $("topbarTitle").textContent = title || `${brief.duration_days}-Day ${brief.destination}`;
    $("topbarBadge").textContent = `${plan.provider_label || "TravelBrain"}`;
    $("topbarBadge").classList.remove("hidden");

    $("followupBanner").classList.remove("hidden");
    $("followupText").textContent = `Active trip: ${title || brief.destination} — send any message below to refine it`;
    $("promptInput").placeholder = "Ask a follow-up — e.g. 'Make Day 2 more relaxed and add vegetarian options'";

    // KPI Strip
    const cur = weather.current;
    const weatherKpi = cur ? `${cur.temp_c}°C` : "Seasonal";
    const weatherSub = cur ? cur.condition : brief.best_time_to_visit || "Check forecast";

    $("kpiStrip").innerHTML = `
      <div class="kpi-card">
        <div class="kpi-label">Destination</div>
        <div class="kpi-val">${esc(brief.destination || "—")}</div>
        <div class="kpi-sub">${esc(brief.country || brief.travel_dates || "")}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Duration &amp; Pace</div>
        <div class="kpi-val">${brief.duration_days || 5} Days</div>
        <div class="kpi-sub">${esc((brief.pace || "balanced").replace(/^./, (c) => c.toUpperCase()))} · ${brief.travelers || 2} traveler(s)</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Est. Total Budget</div>
        <div class="kpi-val">${fmtMoney(bb.total)}</div>
        <div class="kpi-sub">${fmtMoney(bb.per_person)} / person (${esc(brief.budget_tier || "mid-range")})</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Flight Estimate</div>
        <div class="kpi-val">${fmtMoney(flights.fare_low_usd)}–${fmtMoney(flights.fare_high_usd)}</div>
        <div class="kpi-sub">${esc(flights.duration || "per person est.")}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Live Weather</div>
        <div class="kpi-val">${esc(weatherKpi)}</div>
        <div class="kpi-sub">${esc(weatherSub)}</div>
      </div>
    `;

    renderTabPlan(plan, brief);
    renderTabItinerary(itin);
    renderTabFlights(flights);
    renderTabHotels(hotels, brief);
    renderTabWeather(weather);
    renderTabActivities(activities);
    renderTabBudget(bb, brief);
    renderConversationLog();
  }

  function renderTabPlan(plan, brief) {
    const flights = plan.flight_data || {};
    const heroImg = safeUrl(brief.image_url);
    const wikiUrl = safeUrl(brief.wiki_url);
    const recMode = flights.recommended_mode || "";
    const recReason = flights.recommendation_reason || "";
    const mapsUrl = safeUrl(flights.maps_url);
    const heroHtml = heroImg
      ? `<div class="dest-hero">
           <img src="${esc(heroImg)}" alt="${esc(brief.destination || "Destination")}" referrerpolicy="no-referrer" onerror="this.remove();" />
           <div class="dest-hero-shade"></div>
           <div class="dest-hero-content">
             <div class="dest-hero-badges">
               <span class="badge badge-ok">LIVE LISTINGS &amp; PHOTOS</span>
               <span class="badge badge-subtle">${esc((brief.budget_tier || "mid-range").toUpperCase())}</span>
               ${brief.travel_dates ? `<span class="badge badge-subtle">${esc(brief.travel_dates)}</span>` : ""}
             </div>
             <h2 class="dest-hero-title">${esc(brief.destination || "")}${brief.country ? ` <span class="dest-hero-country">· ${esc(brief.country)}</span>` : ""}</h2>
             <p class="dest-hero-sub">${brief.duration_days || 5} Days · ${brief.travelers || 2} traveler(s) · ${esc((brief.pace || "balanced").replace(/^./, (c) => c.toUpperCase()))} pace</p>
             ${wikiUrl ? `<a class="dest-hero-link" href="${esc(wikiUrl)}" target="_blank" rel="noopener noreferrer">Wikipedia overview ↗</a>` : ""}
           </div>
         </div>`
      : "";

    const bestWayCard = recMode
      ? `<div class="best-way-callout">
           <div>
             <div class="kpi-label">Best Way to Go${flights.origin_source === "live_gps" ? " · From Live GPS" : ""}</div>
             <div class="best-way-title">Recommended: <strong>${esc(recMode)}</strong>${flights.origin_label ? ` from ${esc(flights.origin_label)}` : ""}</div>
             ${recReason ? `<div class="best-way-reason">${esc(recReason)}</div>` : ""}
           </div>
           <div style="display:flex;gap:8px;flex-wrap:wrap">
             <button type="button" class="btn-secondary" id="jumpFlightsBtn">Compare all modes</button>
             ${mapsUrl ? `<a class="btn-primary" style="text-decoration:none" href="${esc(mapsUrl)}" target="_blank" rel="noopener noreferrer">Google Maps ↗</a>` : ""}
           </div>
         </div>`
      : "";

    const hoods = (brief.top_neighborhoods || [])
      .map(
        (n) => `
      <div class="neighborhood-card">
        <div class="neighborhood-name">${esc(n.name)}</div>
        <div class="neighborhood-vibe">${esc(n.vibe)}</div>
        <div class="neighborhood-best">Best for: ${esc(n.best_for)}</div>
      </div>`
      )
      .join("");

    const refinePrompts = [
      `Make Day 2 more relaxed with extra free time`,
      `Suggest vegetarian-friendly local dining options`,
      `Switch this plan to a more budget-friendly option`,
      `Compare train vs flight vs driving from ${flights.origin_label || "my location"}`,
      `Add a scenic day trip near ${brief.destination || "the city"}`,
    ];

    $("tab-plan").innerHTML = `
      ${heroHtml}
      ${bestWayCard}
      <div class="card">
        <h3 class="card-title">Executive Travel Guide</h3>
        <div class="md-body">${md(plan.answer)}</div>
      </div>
      ${
        hoods
          ? `<div class="card">
               <h3 class="card-title">Top Neighborhoods</h3>
               <div class="grid-2">${hoods}</div>
             </div>`
          : ""
      }
      <div class="card">
        <h3 class="card-title">Good to Know</h3>
        <div class="grid-3">
          <div class="neighborhood-card">
            <div class="kpi-label">Local Currency</div>
            <div style="font-weight:700;margin-top:4px">${esc(brief.local_currency || "Check locally")}</div>
          </div>
          <div class="neighborhood-card">
            <div class="kpi-label">Timezone</div>
            <div style="font-weight:700;margin-top:4px">${esc(brief.timezone || "Local time")}</div>
          </div>
          <div class="neighborhood-card">
            <div class="kpi-label">Best Time</div>
            <div style="font-weight:700;margin-top:4px">${esc(brief.best_time_to_visit || "Shoulder seasons")}</div>
          </div>
        </div>
        ${brief.visa_tip ? `<p class="muted" style="margin:12px 0 0;font-size:12.5px"><strong>Entry &amp; Visa:</strong> ${esc(brief.visa_tip)}</p>` : ""}
      </div>
      <div class="card">
        <h3 class="card-title">Want to customize this trip further?</h3>
        <div class="chip-group">
          ${refinePrompts.map((rp) => `<button type="button" class="chip refine-chip" data-refine="${esc(rp)}">${esc(rp)}</button>`).join("")}
        </div>
      </div>
    `;

    const jumpBtn = $("jumpFlightsBtn");
    if (jumpBtn) {
      jumpBtn.addEventListener("click", () => {
        const fTab = $("tabsBar").querySelector('[data-tab="flights"]');
        if (fTab) fTab.click();
      });
    }
    $("tab-plan").querySelectorAll(".refine-chip").forEach((btn) => {
      btn.addEventListener("click", () => runPlanning(btn.dataset.refine, null, true));
    });
  }

  function renderTabItinerary(itin) {
    const days = itin.days || [];
    if (!days.length) {
      $("tab-itinerary").innerHTML = `<div class="card muted">No day-by-day schedule generated yet.</div>`;
      return;
    }

    $("tab-itinerary").innerHTML =
      `<div class="card" style="padding:14px 18px"><div class="md-body">${md(itin.summary_md || "")}</div></div>` +
      days
        .map(
          (d) => `
        <div class="day-card" data-day="${d.day}">
          <div class="day-header">
            <div class="day-header-left">
              ${safeUrl(d.image_url) ? `<img class="day-thumb" src="${esc(safeUrl(d.image_url))}" alt="${esc(d.title)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove();" />` : ""}
              <span class="day-num">DAY ${d.day}</span>
              <div>
                <div class="day-title">${esc(d.title)}</div>
                <div class="day-meta">${esc(d.theme || "")}${d.neighborhood_focus ? " · " + esc(d.neighborhood_focus) : ""}</div>
              </div>
            </div>
            <div class="day-cost">~${fmtMoney(d.daily_cost_usd)}</div>
          </div>
          <div class="day-slots">
            ${(d.slots || [])
              .map(
                (s) => `
              <div class="slot-row">
                <div class="slot-time-col">
                  <span class="slot-period">${esc(s.period || "")}</span>
                  <span class="slot-time">${esc(s.time || "")}</span>
                </div>
                <div>
                  <div class="slot-title">${esc(s.activity || "")}</div>
                  <div class="slot-details">📍 ${esc(s.location || "")}${s.transit_tip ? " · 🚇 " + esc(s.transit_tip) : ""}</div>
                  ${s.notes ? `<div class="slot-note">${esc(s.notes)}</div>` : ""}
                </div>
                <div class="slot-cost">${s.cost_usd ? fmtMoney(s.cost_usd) : "Free"}</div>
              </div>`
              )
              .join("")}
          </div>
          ${d.dining_tip ? `<div class="day-dining">🍽️ ${esc(d.dining_tip)}</div>` : ""}
        </div>`
        )
        .join("");

    $("tab-itinerary").querySelectorAll(".day-header").forEach((hdr) => {
      hdr.addEventListener("click", () => hdr.closest(".day-card").classList.toggle("collapsed"));
    });
  }

  function renderTabFlights(f) {
    const airlines = (f.recommended_airlines || []).map((a) => `<span class="mini-tag">${esc(a)}</span>`).join("");
    const local = (f.local_transport || [])
      .map(
        (t) => `
      <div class="neighborhood-card">
        <div style="display:flex;justify-content:space-between;gap:8px">
          <strong>${esc(t.mode)}</strong>
          <span class="mono" style="color:var(--accent)">${esc(convertUsdInText(t.cost_note))}</span>
        </div>
        <div class="neighborhood-vibe">${esc(t.tip)}</div>
      </div>`
      )
      .join("");
    const tips = (f.booking_tips || []).map((t) => `<li>${esc(t)}</li>`).join("");
    const modes = f.transport_options || [];
    const mainMapsUrl = safeUrl(f.maps_url);

    const compareHtml = modes.length
      ? `<div class="card">
           <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px">
             <div>
               <h3 class="card-title" style="margin:0">Which Way Is Better to Go?${f.origin_source === "live_gps" ? ' <span class="badge badge-ok" style="margin-left:6px">LIVE GPS</span>' : ""}</h3>
               <div class="muted" style="font-size:12.5px;margin-top:3px">${esc(f.recommendation_reason || "")}</div>
             </div>
             ${mainMapsUrl ? `<a class="btn-ghost" style="text-decoration:none" href="${esc(mainMapsUrl)}" target="_blank" rel="noopener noreferrer">Open in Google Maps ↗</a>` : ""}
           </div>
           <div class="mode-grid">
             ${modes
               .map((m) => {
                 const mUrl = safeUrl(m.maps_url);
                 return `
                 <div class="mode-card ${m.recommended ? "mode-recommended" : ""}">
                   <div class="mode-top">
                     <span class="mode-title">${esc(m.icon || "🧭")} ${esc(m.mode)}</span>
                     ${m.recommended ? `<span class="badge badge-ok">BEST WAY</span>` : ""}
                   </div>
                   <div class="mode-duration">${esc(m.duration)}</div>
                   <div class="mode-cost">${fmtMoney(m.cost_low_usd)}–${fmtMoney(m.cost_high_usd)} <span class="muted" style="font-size:10.5px">${esc(m.cost_note || "")}</span></div>
                   <div class="mode-detail">✓ ${esc(m.pros || "")}</div>
                   <div class="mode-detail muted">• ${esc(m.cons || "")}</div>
                   ${mUrl ? `<a class="mini-tag link-tag" style="align-self:flex-start;margin-top:4px" href="${esc(mUrl)}" target="_blank" rel="noopener noreferrer">Route map ↗</a>` : ""}
                 </div>`;
               })
               .join("")}
           </div>
         </div>`
      : f.recommendation_reason
      ? `<div class="best-way-callout">
           <div>
             <div class="kpi-label">Route Comparison</div>
             <div class="best-way-reason">${esc(f.recommendation_reason)}</div>
           </div>
           <button type="button" class="btn-primary" id="enableLocFromFlightsBtn">📍 Use live GPS</button>
         </div>`
      : "";

    $("tab-flights").innerHTML = `
      ${compareHtml}
      <div class="route-banner">
        <div class="route-point">
          <div class="route-role">Departure</div>
          <div class="route-airport">${esc(f.departure_airport || "Your Origin Hub")}</div>
        </div>
        <div class="route-line">
          <div class="route-duration">${esc(f.duration || "Varies")}</div>
          <div class="route-dash"><span class="route-plane">✈</span></div>
          <div class="route-dist">${f.distance_km ? f.distance_km.toLocaleString() + " km est." : "Estimated route"}</div>
        </div>
        <div class="route-point end">
          <div class="route-role">Arrival</div>
          <div class="route-airport">${esc(f.arrival_airport || "Destination")}</div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <h3 class="card-title">Fare Estimate &amp; Carriers</h3>
          <div style="font-size:26px;font-weight:800;font-family:var(--font-mono);color:var(--accent)">
            ${fmtMoney(f.fare_low_usd)} – ${fmtMoney(f.fare_high_usd)}
          </div>
          <div class="muted" style="font-size:12px;margin-bottom:12px">Round-trip economy per person estimate (not a live bookable quote)</div>
          <div class="tag-row" style="margin-bottom:12px">${airlines}</div>
          <p class="muted" style="font-size:12.5px;margin:0">${esc(f.stops_info || "")}</p>
        </div>

        <div class="card">
          <h3 class="card-title">Booking Advice</h3>
          ${f.peak_season_warning ? `<div class="badge badge-amber" style="margin-bottom:10px;display:inline-flex">Peak Demand Note</div><p style="font-size:12.5px;margin:0 0 10px">${esc(f.peak_season_warning)}</p>` : ""}
          <ul style="margin:0;padding-left:18px;font-size:12.5px;color:var(--text-secondary)">${tips}</ul>
          <div class="muted" style="font-size:10.5px;margin-top:10px">Source: ${esc(f.source || "Route Model")}</div>
        </div>
      </div>

      ${local ? `<div class="card"><h3 class="card-title">Getting Around Locally</h3><div class="grid-3">${local}</div></div>` : ""}
    `;

    const enableLocBtn = $("enableLocFromFlightsBtn");
    if (enableLocBtn) {
      enableLocBtn.addEventListener("click", () => {
        detectLiveLocation(() => {
          showToast("Live GPS enabled — click 'Plan trip' or send a follow-up to recompute routes!");
        });
      });
    }
  }

  function renderTabHotels(hotels, brief) {
    const recs = hotels.recommendations || [];
    const filtered = hotelTierFilter === "all" ? recs : recs.filter((h) => h.tier === hotelTierFilter);
    const preferred = brief.budget_tier || "mid-range";

    $("tab-hotels").innerHTML = `
      <div class="card" style="padding:14px 18px;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
        <div class="filter-bar">
          ${["all", "budget", "mid-range", "luxury"]
            .map(
              (tier) => `<button class="filter-pill ${hotelTierFilter === tier ? "active" : ""}" data-tier="${tier}">${tier === "all" ? "All Tiers" : tier.replace(/^./, (c) => c.toUpperCase())}</button>`
            )
            .join("")}
        </div>
        <span class="badge badge-subtle">Preferred: ${esc(preferred)}</span>
      </div>

      <div class="grid-2">
        ${filtered
          .map((h) => {
            const link = safeUrl(h.url);
            const overlay = `
              <div class="media-overlay">
                <span class="badge ${h.tier === preferred ? "badge-ok" : "badge-dark"}">${esc((h.tier || "").toUpperCase())}</span>
                <span class="price-pill">${fmtMoney(h.nightly_rate_usd)}/nt</span>
              </div>`;
            return `
          <div class="hotel-card photo-card">
            ${imgBanner(h.image_url, h.name, overlay, "media-cover")}
            <div class="photo-card-body">
              <div class="hotel-top">
                <div>
                  <div class="hotel-name">${esc(h.name)}</div>
                  <div class="hotel-area">📍 ${esc(h.neighborhood || "")}${h.address && h.address !== h.neighborhood ? " · " + esc(h.address) : ""}</div>
                </div>
              </div>
              <div class="hotel-why">${esc(h.why_it_fits || "")}</div>
              <div class="tag-row">
                ${(h.highlights || []).map((t) => `<span class="mini-tag">${esc(t)}</span>`).join("")}
                ${h.source ? `<span class="mini-tag src-tag">${esc(h.source)}</span>` : ""}
                ${link ? `<a class="mini-tag link-tag" href="${esc(link)}" target="_blank" rel="noopener noreferrer">Official site ↗</a>` : ""}
              </div>
            </div>
          </div>`;
          })
          .join("")}
      </div>

      ${
        (hotels.web_links || []).length
          ? `<div class="card">
               <h3 class="card-title">Live Web Sources</h3>
               <div class="web-links-list">
                 ${hotels.web_links
                   .map((wl) => {
                     const u = safeUrl(wl.url);
                     return u ? `<a class="web-link-row" href="${esc(u)}" target="_blank" rel="noopener noreferrer"><strong>${esc(wl.title)}</strong><span class="muted">↗</span></a>` : "";
                   })
                   .join("")}
               </div>
             </div>`
          : ""
      }

      <div class="card">
        <h3 class="card-title">Area &amp; Booking Advice</h3>
        <div class="md-body">${md((hotels.neighborhood_tip || "") + "\n\n" + (hotels.booking_advice || ""))}</div>
        <div class="muted" style="font-size:10.5px;margin-top:8px">Source: ${esc(hotels.source || "Live Listings")} · Rates are estimated nightly ranges unless published by the source.</div>
      </div>
    `;

    $("tab-hotels").querySelectorAll("[data-tier]").forEach((btn) => {
      btn.addEventListener("click", () => {
        hotelTierFilter = btn.dataset.tier;
        renderTabHotels(hotels, brief);
      });
    });
  }

  function renderTabWeather(w) {
    const cur = w.current;
    const forecast = w.forecast || [];
    const packing = w.packing_list || [];

    const fcHtml = forecast.length
      ? `<div class="card">
           <h3 class="card-title">7-Day Live Forecast (${esc(w.source || "Open-Meteo")})</h3>
           <div class="forecast-bars">
             ${forecast
               .map((d) => {
                 const dt = new Date(d.date + "T12:00:00");
                 const lbl = dt.toLocaleDateString("en-US", { weekday: "short", day: "numeric" });
                 return `
                   <div class="fc-day">
                     <div class="fc-date">${esc(lbl)}</div>
                     <div class="fc-icon">${WEATHER_EMOJI[d.icon] || "⛅"}</div>
                     <div class="fc-temps">${d.temp_max_c}° <span class="fc-low">${d.temp_min_c}°</span></div>
                     <div class="fc-rain">💧 ${d.rain_prob || 0}%</div>
                   </div>`;
               })
               .join("")}
           </div>
         </div>`
      : "";

    $("tab-weather").innerHTML = `
      ${
        cur
          ? `<div class="weather-hero">
               <div>
                 <div class="muted" style="font-size:12px;font-weight:700">${esc(w.location || "")} · ${esc(w.source || "Live")}</div>
                 <div style="display:flex;align-items:center;gap:14px;margin-top:6px">
                   <span style="font-size:40px">${WEATHER_EMOJI[cur.icon] || "⛅"}</span>
                   <div>
                     <div class="weather-temp">${cur.temp_c}°C</div>
                     <div class="weather-cond">${esc(cur.condition)}</div>
                   </div>
                 </div>
               </div>
               <div class="weather-metrics">
                 <div><div class="weather-metric-label">Feels Like</div><div class="weather-metric-val">${cur.feels_like_c}°C</div></div>
                 <div><div class="weather-metric-label">Humidity</div><div class="weather-metric-val">${cur.humidity}%</div></div>
                 <div><div class="weather-metric-label">Wind</div><div class="weather-metric-val">${cur.wind_kmh} km/h</div></div>
               </div>
             </div>`
          : ""
      }
      ${fcHtml}
      <div class="card">
        <h3 class="card-title">Seasonal Outlook &amp; Sightseeing Hours</h3>
        <p style="margin:0 0 8px;color:var(--text-secondary)">${esc(w.seasonal_outlook || "")}</p>
        ${w.best_hours_tip ? `<p style="margin:0;font-size:12.5px;color:var(--accent)"><strong>Best Outdoor Hours:</strong> ${esc(w.best_hours_tip)}</p>` : ""}
      </div>
      <div class="card">
        <h3 class="card-title">Interactive Packing Checklist</h3>
        <div class="packing-list">
          ${packing
            .map(
              (item, idx) => `
            <label class="pack-item" data-idx="${idx}">
              <input type="checkbox" />
              <span>${esc(item)}</span>
            </label>`
            )
            .join("")}
        </div>
      </div>
    `;

    $("tab-weather").querySelectorAll(".pack-item input").forEach((cb) => {
      cb.addEventListener("change", () => cb.closest(".pack-item").classList.toggle("checked", cb.checked));
    });
  }

  function renderTabActivities(act) {
    const exps = act.experiences || [];
    const dining = act.dining || [];
    const cats = ["all", ...new Set(exps.map((e) => e.category).filter(Boolean))];
    const filtered = activityCatFilter === "all" ? exps : exps.filter((e) => e.category === activityCatFilter);

    $("tab-activities").innerHTML = `
      <div class="card" style="padding:14px 18px">
        <div class="filter-bar">
          ${cats
            .map((c) => `<button class="filter-pill ${activityCatFilter === c ? "active" : ""}" data-cat="${esc(c)}">${c === "all" ? "All Categories" : esc(c)}</button>`)
            .join("")}
        </div>
      </div>

      <div class="grid-2">
        ${filtered
          .map((e) => {
            const link = safeUrl(e.url);
            const overlay = `
              <div class="media-overlay">
                <span class="badge badge-dark">${esc(e.category || "Explore")}</span>
                <span class="price-pill">${e.cost_usd ? fmtMoney(e.cost_usd) : "Free"}</span>
              </div>`;
            return `
          <div class="hotel-card photo-card">
            ${imgBanner(e.image_url, e.name, overlay, "media-cover")}
            <div class="photo-card-body">
              <div class="hotel-top">
                <div>
                  <div class="hotel-name">${esc(e.name)}</div>
                  <div class="hotel-area">${esc(e.neighborhood)} · ${esc(e.duration)}</div>
                </div>
              </div>
              <div class="hotel-why">${esc(e.description)}</div>
              <div class="tag-row">
                <span class="mini-tag">Best: ${esc(e.best_time || "Anytime")}</span>
                ${e.tip ? `<span class="mini-tag" style="color:var(--accent-2)">💡 ${esc(e.tip)}</span>` : ""}
                ${link ? `<a class="mini-tag link-tag" href="${esc(link)}" target="_blank" rel="noopener noreferrer">Details ↗</a>` : ""}
              </div>
            </div>
          </div>`;
          })
          .join("")}
      </div>

      <div class="card">
        <h3 class="card-title">Recommended Dining &amp; Local Eats</h3>
        <div class="grid-2">
          ${dining
            .map((d) => {
              const link = safeUrl(d.url);
              const overlay = `
                <div class="media-overlay">
                  <span class="badge badge-dark">${esc(d.cuisine || "Dining")}</span>
                  <span class="price-pill">${esc(d.price_level || "$$")}</span>
                </div>`;
              return `
            <div class="hotel-card photo-card">
              ${imgBanner(d.image_url, d.name, overlay, "media-cover media-cover-sm")}
              <div class="photo-card-body">
                <div class="hotel-name">${esc(d.name)}</div>
                <div class="muted" style="font-size:11.5px">📍 ${esc(d.neighborhood)}</div>
                <div style="font-size:12.5px;margin-top:2px">Try: <strong>${esc(d.signature_dish)}</strong></div>
                <div class="muted" style="font-size:11.5px">${esc(d.note || "")}</div>
                <div class="tag-row">
                  ${d.source ? `<span class="mini-tag src-tag">${esc(d.source)}</span>` : ""}
                  ${link ? `<a class="mini-tag link-tag" href="${esc(link)}" target="_blank" rel="noopener noreferrer">Website ↗</a>` : ""}
                </div>
              </div>
            </div>`;
            })
            .join("")}
        </div>
      </div>

      ${
        (act.hidden_gems || []).length
          ? `<div class="card">
               <h3 class="card-title">Hidden Gems</h3>
               <ul style="margin:0;padding-left:18px;color:var(--text-secondary)">
                 ${act.hidden_gems.map((g) => `<li style="margin:6px 0">${esc(g)}</li>`).join("")}
               </ul>
             </div>`
          : ""
      }
    `;

    $("tab-activities").querySelectorAll("[data-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activityCatFilter = btn.dataset.cat;
        renderTabActivities(act);
      });
    });
  }

  function renderTabBudget(bb, brief) {
    const travelers = Math.max(1, Number(brief.travelers) || 1);
    const days = Math.max(1, Number(brief.duration_days) || 1);
    const div = budgetViewMode === "per_person" ? travelers : budgetViewMode === "per_day" ? days : 1;

    const cats = Object.keys(BUDGET_LABELS);
    const totalRaw = Math.max(1, bb.total || 1);

    // SVG Donut chart
    const r = 84;
    const circ = 2 * Math.PI * r;
    let offset = 0;
    const circles = cats
      .map((k) => {
        const val = Number(bb[k]) || 0;
        const frac = val / totalRaw;
        const dash = frac * circ;
        const svg = `<circle cx="120" cy="120" r="${r}" fill="none" stroke="${BUDGET_COLORS[k]}" stroke-width="26" stroke-dasharray="${dash.toFixed(2)} ${circ.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 120 120)" />`;
        offset += dash;
        return svg;
      })
      .join("");

    const rowsHtml = cats
      .map((k) => {
        const raw = Number(bb[k]) || 0;
        const pct = Math.round((raw / totalRaw) * 100);
        return `
          <div class="budget-row">
            <div class="budget-row-top">
              <span class="budget-row-name"><span class="swatch" style="background:${BUDGET_COLORS[k]}"></span>${BUDGET_LABELS[k]}</span>
              <span class="mono">${fmtMoney(raw / div)} <span class="muted">(${pct}%)</span></span>
            </div>
            <div class="budget-bar-bg">
              <div class="budget-bar-fill" style="width:${pct}%;background:${BUDGET_COLORS[k]}"></div>
            </div>
          </div>`;
      })
      .join("");

    const statusBadge =
      bb.status === "under"
        ? `<span class="badge badge-ok">Under Target (${fmtMoney(bb.target_budget)})</span>`
        : bb.status === "on_target"
        ? `<span class="badge badge-subtle">On Target (${fmtMoney(bb.target_budget)})</span>`
        : `<span class="badge badge-warn">Above Target (${fmtMoney(bb.target_budget)})</span>`;

    const viewLabel =
      budgetViewMode === "total" ? "Total Trip" : budgetViewMode === "per_person" ? "Per Person" : "Per Day";

    $("tab-budget").innerHTML = `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
            <h3 class="card-title" style="margin:0">Budget Breakdown</h3>
            ${statusBadge}
            ${fxRateNote() ? `<span class="badge badge-subtle">${esc(fxRateNote())}</span>` : ""}
          </div>
          <div class="filter-bar">
            ${[
              ["total", "Total Trip"],
              ["per_person", "Per Person"],
              ["per_day", "Per Day"],
            ]
              .map(([k, lbl]) => `<button class="filter-pill ${budgetViewMode === k ? "active" : ""}" data-bview="${k}">${lbl}</button>`)
              .join("")}
          </div>
        </div>
        <div class="budget-grid">
          <div class="donut-wrap">
            <svg viewBox="0 0 240 240" width="240" height="240">
              <circle cx="120" cy="120" r="${r}" fill="none" stroke="var(--bg-hover)" stroke-width="26" />
              ${circles}
            </svg>
            <div class="donut-center">
              <div class="donut-label">${viewLabel}</div>
              <div class="donut-total">${fmtMoney((bb.total || 0) / div)}</div>
            </div>
          </div>
          <div class="budget-rows">${rowsHtml}</div>
        </div>
      </div>

      ${
        (bb.saving_tips || []).length
          ? `<div class="card">
               <h3 class="card-title">Smart Saving Tips</h3>
               <ul style="margin:0;padding-left:18px;color:var(--text-secondary)">
                 ${bb.saving_tips.map((t) => `<li style="margin:6px 0">${esc(t)}</li>`).join("")}
               </ul>
             </div>`
          : ""
      }
    `;

    $("tab-budget").querySelectorAll("[data-bview]").forEach((btn) => {
      btn.addEventListener("click", () => {
        budgetViewMode = btn.dataset.bview;
        renderTabBudget(bb, brief);
      });
    });
  }

  function renderConversationLog() {
    const log = $("conversationLog");
    if (!currentMessages || currentMessages.length <= 2) {
      log.classList.add("hidden");
      return;
    }
    log.classList.remove("hidden");
    const userMsgs = currentMessages.filter((m) => m.role === "user");
    log.innerHTML =
      `<div style="font-size:11.5px;font-weight:700;color:var(--text-muted);text-transform:uppercase;margin-bottom:6px">Trip Refinement History</div>` +
      userMsgs.map((m, i) => `<div class="conv-msg"><strong>Turn ${i + 1}:</strong> ${esc(m.content)}</div>`).join("");
  }

  // ---- Tabs Switching ----
  function initTabs() {
    $("tabsBar").querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tab;
        $("tabsBar").querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${target}`));
      });
    });
  }

  // ---- Trip Builder ----
  function readBuilderValues() {
    const tierBtn = $("bTier").querySelector(".active");
    const paceBtn = $("bPace").querySelector(".active");
    const interests = [...$("bInterests").querySelectorAll(".chip.active")].map((c) => c.dataset.value);
    return {
      origin: $("bOrigin").value.trim(),
      destination: $("bDestination").value.trim(),
      travel_dates: $("bDates").value.trim(),
      duration_days: Number($("bDuration").value) || 5,
      travelers: Number($("bTravelers").value) || 2,
      budget_total_usd: Number($("bBudgetAmount").value) || 0,
      budget_tier: tierBtn ? tierBtn.dataset.value : "mid-range",
      pace: paceBtn ? paceBtn.dataset.value : "balanced",
      interests,
    };
  }

  function composePromptFromBuilder(b) {
    const parts = [`Plan a ${b.pace} ${b.duration_days}-day ${b.budget_tier} trip`];
    if (b.destination) parts.push(`to ${b.destination}`);
    if (b.origin) parts.push(`from ${b.origin}`);
    if (b.travel_dates) parts.push(`in ${b.travel_dates}`);
    parts.push(`for ${b.travelers} traveler${b.travelers > 1 ? "s" : ""}`);
    if (b.budget_total_usd > 0) parts.push(`with a total budget around $${b.budget_total_usd}`);
    if (b.interests.length) parts.push(`focusing on ${b.interests.join(", ")}`);
    return parts.join(" ");
  }

  // ---- Export helpers ----
  function downloadFile(content, filename, mime) {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  function autoSizeComposer() {
    const ta = $("promptInput");
    ta.style.height = "auto";
    ta.style.height = Math.min(140, ta.scrollHeight) + "px";
  }

  function closeSidebarMobile() {
    $("sidebar").classList.remove("open");
    $("sidebarBackdrop").classList.remove("open");
  }

  // ---- Event Wiring ----
  function bindEvents() {
    $("themeToggle").addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
    });

    $("currencySelect").addEventListener("change", async (e) => {
      activeCurrency = e.target.value || "USD";
      currencyManuallySet = true;
      localStorage.setItem("tb_currency", activeCurrency);
      localStorage.setItem("tb_currency_manual", "1");
      if (activeCurrency !== "USD" && !fxRates[activeCurrency]) {
        await loadCurrencyRates();
      }
      if (currentPlan) {
        renderPlan(currentPlan, $("topbarTitle").textContent);
      }
      const note = fxRateNote();
      showToast(note ? `Showing prices in ${activeCurrency} · ${note}` : `Showing prices in USD ($)`);
    });

    $("menuToggle").addEventListener("click", () => {
      $("sidebar").classList.add("open");
      $("sidebarBackdrop").classList.add("open");
    });
    $("sidebarBackdrop").addEventListener("click", closeSidebarMobile);

    $("newTripBtn").addEventListener("click", () => { resetToHome(); closeSidebarMobile(); });
    $("detachTripBtn").addEventListener("click", resetToHome);

    let searchTimer;
    $("tripSearch").addEventListener("input", (e) => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadTrips(e.target.value), 180);
    });

    $("agentPanelToggle").addEventListener("click", () => {
      agentPanelExpanded = !agentPanelExpanded;
      $("agentGrid").classList.toggle("hidden", !agentPanelExpanded);
      $("agentExpandBtn").textContent = agentPanelExpanded ? "Hide trace" : "Show trace";
    });

    document.querySelectorAll(".starter-card").forEach((card) => {
      card.addEventListener("click", () => {
        currentTripId = null;
        runPlanning(card.dataset.prompt, null, true);
      });
    });

    $("liveLocationBtn").addEventListener("click", () => detectLiveLocation());
    $("clearLocationBtn").addEventListener("click", () => {
      userLocation = null;
      updateLocationUI();
      showToast("Live location cleared");
    });
    $("builderUseLocBtn").addEventListener("click", () => {
      detectLiveLocation((loc) => {
        $("bOrigin").value = loc.city;
      });
    });

    $("composerForm").addEventListener("submit", (e) => {
      e.preventDefault();
      runPlanning($("promptInput").value);
    });

    $("promptInput").addEventListener("input", autoSizeComposer);
    $("promptInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        runPlanning($("promptInput").value);
      }
    });

    // Modals open/close
    $("openBuilderBtn").addEventListener("click", () => $("builderModal").classList.remove("hidden"));
    $("settingsBtn").addEventListener("click", () => { loadConfigStatus(); $("settingsModal").classList.remove("hidden"); });
    document.querySelectorAll("[data-close]").forEach((btn) => {
      btn.addEventListener("click", () => $(btn.dataset.close).classList.add("hidden"));
    });
    document.querySelectorAll(".modal-overlay").forEach((ov) => {
      ov.addEventListener("click", (e) => { if (e.target === ov) ov.classList.add("hidden"); });
    });

    // Builder controls
    $("bDuration").addEventListener("input", (e) => {
      $("bDurationLabel").textContent = `${e.target.value} day${e.target.value === "1" ? "" : "s"}`;
    });
    ["bTier", "bPace"].forEach((id) => {
      $(id).querySelectorAll("button").forEach((btn) => {
        btn.addEventListener("click", () => {
          $(id).querySelectorAll("button").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
        });
      });
    });
    $("bInterests").querySelectorAll(".chip").forEach((chip) => {
      chip.addEventListener("click", () => chip.classList.toggle("active"));
    });
    $("builderComposeBtn").addEventListener("click", () => {
      const b = readBuilderValues();
      if (!b.destination) { showToast("Please enter a destination"); return; }
      $("promptInput").value = composePromptFromBuilder(b);
      autoSizeComposer();
      $("builderModal").classList.add("hidden");
      $("promptInput").focus();
    });
    $("builderSubmitBtn").addEventListener("click", () => {
      const b = readBuilderValues();
      if (!b.destination) { showToast("Please enter a destination"); return; }
      currentTripId = null;
      $("builderModal").classList.add("hidden");
      runPlanning(composePromptFromBuilder(b), b, true);
    });

    // Settings save/reset
    $("settingsSaveBtn").addEventListener("click", async () => {
      $("settingsError").classList.add("hidden");
      const body = {
        preferred_provider: $("sProvider").value,
        openrouter_api_key: $("sOpenRouterKey").value || null,
        openrouter_model: $("sOpenRouterModel").value || null,
        openrouter_web_search: $("sOpenRouterWebSearch").checked,
        google_api_key: $("sGeminiKey").value || null,
        gemini_model: $("sGeminiModel").value || null,
        groq_api_key: $("sGroqKey").value || null,
        groq_model: $("sGroqModel").value || null,
        openai_api_key: $("sOpenAIKey").value || null,
        openai_model: $("sOpenAIModel").value || null,
        tavily_api_key: $("sTavilyKey").value || null,
        aviationstack_api_key: $("sAviationKey").value || null,
        openweather_api_key: $("sOpenWeatherKey").value || null,
        verify: false,
      };
      const res = await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (!res.ok) {
        $("settingsError").textContent = Object.values(data.errors || {}).join(" · ") || "Save failed";
        $("settingsError").classList.remove("hidden");
        return;
      }
      ["sOpenRouterKey", "sGeminiKey", "sGroqKey", "sOpenAIKey", "sTavilyKey", "sAviationKey", "sOpenWeatherKey"].forEach((id) => { $(id).value = ""; });
      loadConfigStatus();
      $("settingsModal").classList.add("hidden");
      showToast(`Saved · Active: ${data.active_provider_label}`);
    });
    $("settingsResetBtn").addEventListener("click", async () => {
      await fetch("/api/config", { method: "DELETE" });
      loadConfigStatus();
      showToast("Session keys cleared");
    });

    // Exports
    $("copyMdBtn").addEventListener("click", async () => {
      if (!currentPlan) return;
      await navigator.clipboard.writeText(currentPlan.answer || "");
      showToast("Markdown copied to clipboard");
    });
    $("downloadMdBtn").addEventListener("click", () => {
      if (!currentPlan) return;
      const slug = (currentPlan.trip_brief?.destination || "travel-plan").toLowerCase().replace(/[^a-z0-9]+/g, "-");
      downloadFile(currentPlan.answer || "", `travelbrain-${slug}.md`, "text/markdown");
    });
    $("downloadJsonBtn").addEventListener("click", () => {
      if (!currentPlan) return;
      const slug = (currentPlan.trip_brief?.destination || "travel-plan").toLowerCase().replace(/[^a-z0-9]+/g, "-");
      downloadFile(JSON.stringify(currentPlan, null, 2), `travelbrain-${slug}.json`, "application/json");
    });
    $("printBtn").addEventListener("click", () => window.print());
  }

  // Boot
  initTheme();
  initTabs();
  bindEvents();
  loadCurrencyRates();
  loadConfigStatus();
  loadTrips();
})();
