/* TravelMind web UI: talks to the FastAPI backend (same origin), renders trip plans
   and drives the 3D globe. */
(function () {
  'use strict';

  var P = window.TravelMindParsers;
  var esc = P.escapeHtml;

  // ---------- constants ----------
  var STEPS = [
    { id: 'understand', label: 'Understanding your request' },
    { id: 'flights', label: 'Checking flights', node: 'flight_agent' },
    { id: 'hotels', label: 'Finding hotels', node: 'hotel_agent' },
    { id: 'weather', label: 'Looking up weather', node: 'weather_agent' },
    { id: 'currency', label: 'Getting exchange rate', node: 'currency_agent' },
    { id: 'plan', label: 'Writing your plan', node: 'final_agent' }
  ];
  var DATA_STEPS = ['flights', 'hotels', 'weather', 'currency'];
  var TABS = ['plan', 'flights', 'hotels', 'weather'];
  var CLIENT_KEY = 'travelmind_client_id';
  var WEATHER_ICONS = {
    'Temperature': '🌡️', 'Feels Like': '🤒', 'Condition': '⛅', 'Humidity': '💧', 'Wind Speed': '💨',
    'Pressure': '🧭', 'Visibility': '👁️', 'UV Index': '😎', 'Local Time': '🕒', 'City': '📍', 'Country': '🌍',
    'Place': '📍', 'Month': '📅', 'Average daytime high': '☀️', 'Average night low': '🌙',
    'Coldest night seen': '❄️', 'Warmest day seen': '🔥'
  };
  var REDUCED_MOTION = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var CAN_HOVER = window.matchMedia && window.matchMedia('(hover: hover)').matches;
  var DEFAULT_CAPTION = 'Drag to spin the globe';

  // ---------- DOM ----------
  var $ = function (selector) { return document.querySelector(selector); };
  var el = {
    form: $('#plan-form'), prompt: $('#prompt'), counter: $('#counter'), submit: $('#submit'),
    examples: $('#examples'), status: $('#status'), results: $('#results'), history: $('#history'),
    newChat: $('#new-chat'), menuBtn: $('#menu-btn'), scrim: $('#scrim'), sidebar: $('#sidebar'),
    yourRequest: $('#your-request'), meta: $('#meta'), copyPlan: $('#copy-plan'),
    hero: $('#hero'), globe: $('#globe'), caption: $('#globe-caption'),
    panels: { plan: $('#panel-plan'), flights: $('#panel-flights'), hotels: $('#panel-hotels'), weather: $('#panel-weather') }
  };

  // ---------- state ----------
  var state = {
    clientId: getClientId(),
    activeThread: null,
    running: false,
    controller: null,
    planText: '',
    steps: {},
    runId: 0,
    startedAt: 0,
    timer: null
  };

  // ---------- 3D globe ----------
  var globe = null;
  try {
    if (window.TravelGlobe && window.TRAVELMIND_LAND && el.globe) globe = window.TravelGlobe.create(el.globe);
  } catch (error) {
    globe = null;  // the page works without the globe
  }

  function showRoute(route) {
    if (!globe) return;
    if (route && route.destination) {
      globe.setRoute(route);
      var from = route.origin ? route.origin.name + ' → ' : '';
      el.caption.textContent = from + route.destination.name;
    } else {
      clearRoute();
    }
  }

  function clearRoute() {
    if (globe) globe.clearRoute();
    el.caption.textContent = DEFAULT_CAPTION;
  }

  // ---------- small helpers ----------
  function getClientId() {
    try {
      var saved = localStorage.getItem(CLIENT_KEY);
      if (saved) return saved;
    } catch (e) { /* storage blocked: use a per-page id */ }
    var id = (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
      : 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
    try { localStorage.setItem(CLIENT_KEY, id); } catch (e) { /* ignore */ }
    return id;
  }

  function apiFetch(path, options) {
    options = options || {};
    options.headers = Object.assign({ 'X-Client-Id': state.clientId }, options.headers || {});
    return fetch(path, options);
  }

  function readJson(response) {
    return response.json().catch(function () { return null; });
  }

  /** Markdown -> sanitized HTML (falls back to escaped text if the CDN libraries didn't load). */
  function renderMarkdown(markdown) {
    var text = String(markdown || '');
    if (window.marked && window.DOMPurify) {
      var html = window.marked.parse(text, { gfm: true, breaks: false });
      html = window.DOMPurify.sanitize(html, { ADD_ATTR: ['target', 'rel'] });
      return html.replace(/<table/g, '<div class="table-wrap"><table').replace(/<\/table>/g, '</table></div>');
    }
    return '<p>' + esc(text).replace(/\n{2,}/g, '</p><p>').replace(/\n/g, '<br>') + '</p>';
  }

  if (window.DOMPurify) {
    window.DOMPurify.addHook('afterSanitizeAttributes', function (node) {
      if (node.tagName === 'A') {
        node.setAttribute('target', '_blank');
        node.setAttribute('rel', 'noopener noreferrer');
      }
    });
  }

  function futureMonth(offset) {
    var d = new Date(new Date().getFullYear(), new Date().getMonth() + offset, 1);
    return d.toLocaleString('en-US', { month: 'long', year: 'numeric' });
  }

  // ---------- 3D feel: tilt cards + hero parallax ----------
  function enableTilt(container) {
    if (REDUCED_MOTION || !CAN_HOVER) return;
    container.querySelectorAll('.tilt').forEach(function (card) {
      card.addEventListener('pointermove', function (event) {
        var rect = card.getBoundingClientRect();
        var px = (event.clientX - rect.left) / rect.width;
        var py = (event.clientY - rect.top) / rect.height;
        card.classList.add('is-tilting');
        card.style.setProperty('--ry', ((px - 0.5) * 9).toFixed(2) + 'deg');
        card.style.setProperty('--rx', ((0.5 - py) * 7).toFixed(2) + 'deg');
        card.style.setProperty('--gx', (px * 100).toFixed(1) + '%');
        card.style.setProperty('--gy', (py * 100).toFixed(1) + '%');
      });
      card.addEventListener('pointerleave', function () {
        card.classList.remove('is-tilting');
        card.style.setProperty('--rx', '0deg');
        card.style.setProperty('--ry', '0deg');
      });
    });
  }

  if (!REDUCED_MOTION && CAN_HOVER && el.hero) {
    el.hero.addEventListener('pointermove', function (event) {
      var rect = el.hero.getBoundingClientRect();
      el.hero.style.setProperty('--mx', (((event.clientX - rect.left) / rect.width) - 0.5).toFixed(3));
      el.hero.style.setProperty('--my', (((event.clientY - rect.top) / rect.height) - 0.5).toFixed(3));
    });
    el.hero.addEventListener('pointerleave', function () {
      el.hero.style.setProperty('--mx', '0');
      el.hero.style.setProperty('--my', '0');
    });
  }

  // ---------- examples ----------
  function renderExamples() {
    var examples = [
      '5-day trip from Delhi to Goa in ' + futureMonth(2) + ', budget ₹40,000',
      'Weekend in Jaipur from Mumbai, ' + futureMonth(3),
      'Honeymoon in Bali, 7 nights, from Bangalore in ' + futureMonth(4),
      'Family trip to Dubai from Delhi in ' + futureMonth(3) + ', 5 days'
    ];
    el.examples.innerHTML = examples.map(function (text) {
      return '<button type="button" class="chip" data-example="' + esc(text) + '">' + esc(text) + '</button>';
    }).join('');
  }

  // ---------- chat history ----------
  function renderHistory(sessions) {
    if (!sessions.length) {
      el.history.innerHTML = '<li class="history-empty">No trips yet. Plan one to see it here.</li>';
      return;
    }
    el.history.innerHTML = sessions.map(function (s) {
      var current = s.thread_id === state.activeThread ? 'true' : 'false';
      return '<li><button type="button" class="history-item" data-thread="' + esc(s.thread_id) + '" aria-current="' +
        current + '" title="' + esc(s.title) + '">' + esc(s.title || 'Untitled trip') + '</button></li>';
    }).join('');
  }

  function loadHistory() {
    return apiFetch('/api/threads')
      .then(readJson)
      .then(function (data) {
        if (data && data.success) renderHistory(data.sessions || []);
        else el.history.innerHTML = '<li class="history-empty">Trip history is unavailable right now.</li>';
      })
      .catch(function () {
        el.history.innerHTML = '<li class="history-empty">Trip history is unavailable right now.</li>';
      });
  }

  function markActiveThread() {
    el.history.querySelectorAll('.history-item').forEach(function (button) {
      button.setAttribute('aria-current', button.dataset.thread === state.activeThread ? 'true' : 'false');
    });
  }

  function openThread(threadId) {
    if (state.running) abortRun();
    closeDrawer();
    clearStatus();
    apiFetch('/api/threads/' + encodeURIComponent(threadId))
      .then(function (response) {
        return readJson(response).then(function (data) { return { ok: response.ok, data: data }; });
      })
      .then(function (result) {
        if (!result.ok || !result.data || !result.data.success) {
          showNotice('error', 'Could not open this trip', (result.data && result.data.error) || 'Please try again.');
          return;
        }
        var data = result.data;
        var last = (data.turns && data.turns.length) ? data.turns[data.turns.length - 1] : { user: '', assistant: '' };
        state.activeThread = threadId;
        markActiveThread();
        showResults({
          query: last.user,
          answer: last.assistant,
          flight_results: data.flight_results,
          hotel_results: data.hotel_results,
          weather_results: data.weather_results,
          currency_results: data.currency_results,
          route: data.route
        }, null);
      })
      .catch(function () {
        showNotice('error', 'Could not open this trip', 'Check your connection and try again.');
      });
  }

  // ---------- new chat ----------
  function newChat() {
    if (state.running) abortRun();
    state.activeThread = null;
    state.planText = '';
    el.prompt.value = '';
    updateCounter();
    clearStatus();
    el.results.hidden = true;
    Object.keys(el.panels).forEach(function (key) { el.panels[key].innerHTML = ''; });
    el.yourRequest.textContent = '';
    el.meta.textContent = '';
    selectTab('plan', false);
    clearRoute();
    markActiveThread();
    setRunning(false);
    closeDrawer();
    el.prompt.focus();
    window.scrollTo({ top: 0, behavior: REDUCED_MOTION ? 'auto' : 'smooth' });
  }

  // ---------- drawer (mobile) ----------
  function openDrawer() {
    document.body.classList.add('drawer-open');
    el.scrim.hidden = false;
    el.menuBtn.setAttribute('aria-expanded', 'true');
  }
  function closeDrawer() {
    document.body.classList.remove('drawer-open');
    el.scrim.hidden = true;
    el.menuBtn.setAttribute('aria-expanded', 'false');
  }

  // ---------- progress (a flight path) ----------
  function updateJourney() {
    var steps = el.status.querySelector('.steps');
    if (!steps) return;
    var done = STEPS.filter(function (s) { return state.steps[s.id] === 'done'; }).length;
    var running = STEPS.some(function (s) { return state.steps[s.id] === 'running'; }) ? 0.5 : 0;
    var progress = Math.min(1, Math.max(0, (done + running - 0.5) / (STEPS.length - 1)));
    steps.style.setProperty('--p', progress.toFixed(3));
  }

  function setStep(id, value) {
    state.steps[id] = value;
    var item = el.status.querySelector('[data-step="' + id + '"]');
    if (item) item.setAttribute('data-state', value);
    updateJourney();
  }

  function renderSteps() {
    state.steps = {};
    el.status.hidden = false;
    el.status.innerHTML = '<ol class="steps" aria-label="Progress"><span class="journey-plane" aria-hidden="true">✈</span>' +
      STEPS.map(function (step) {
        state.steps[step.id] = 'pending';
        return '<li class="step" data-step="' + step.id + '" data-state="pending"><span class="dot" aria-hidden="true"></span><span>' +
          esc(step.label) + '</span></li>';
      }).join('') + '</ol><p class="elapsed" id="elapsed" role="timer" aria-live="off">Starting...</p>';
    updateJourney();
    state.startedAt = Date.now();
    clearInterval(state.timer);
    state.timer = setInterval(function () {
      var node = $('#elapsed');
      if (node) node.textContent = 'Working... ' + P.formatSeconds((Date.now() - state.startedAt) / 1000);
    }, 1000);
  }

  function clearStatus() {
    clearInterval(state.timer);
    el.status.hidden = true;
    el.status.innerHTML = '';
  }

  function showNotice(kind, title, message, retry) {
    clearInterval(state.timer);
    el.status.hidden = false;
    var klass = kind === 'reject' ? 'notice-reject' : 'notice-error';
    el.status.innerHTML = '<div class="notice ' + klass + '" role="alert"><div><h2>' + esc(title) + '</h2><p>' + esc(message) + '</p>' +
      (retry ? '<button type="button" class="btn" id="retry">Edit and try again</button>' : '') + '</div></div>';
    var retryButton = $('#retry');
    if (retryButton) retryButton.addEventListener('click', function () { el.prompt.focus(); });
  }

  function onNode(node) {
    var step = STEPS.filter(function (s) { return s.node === node; })[0];
    if (step) setStep(step.id, 'done');
    if (DATA_STEPS.every(function (id) { return state.steps[id] === 'done'; }) && state.steps.plan === 'pending') {
      setStep('plan', 'running');
    }
  }

  // ---------- running a request ----------
  function setRunning(running) {
    state.running = running;
    el.submit.disabled = running;
    el.submit.querySelector('.btn-label').textContent = running ? 'Planning...' : 'Generate plan';
  }

  function abortRun() {
    if (state.controller) state.controller.abort();
    state.controller = null;
    setRunning(false);
  }

  function readStream(response, onEvent) {
    if (!response.body || !response.body.getReader) {
      return response.text().then(function (text) {
        text.split('\n').forEach(function (line) { if (line.trim()) onEvent(JSON.parse(line)); });
      });
    }
    var reader = response.body.getReader();
    var decoder = new TextDecoder();
    var buffer = '';
    function pump() {
      return reader.read().then(function (chunk) {
        if (chunk.done) {
          if (buffer.trim()) onEvent(JSON.parse(buffer));
          return;
        }
        buffer += decoder.decode(chunk.value, { stream: true });
        var newline;
        while ((newline = buffer.indexOf('\n')) >= 0) {
          var line = buffer.slice(0, newline).trim();
          buffer = buffer.slice(newline + 1);
          if (line) onEvent(JSON.parse(line));
        }
        return pump();
      });
    }
    return pump();
  }

  var paintQueued = false;
  function paintLivePlan() {
    if (paintQueued) return;
    paintQueued = true;
    requestAnimationFrame(function () {
      paintQueued = false;
      el.panels.plan.innerHTML = '<div class="prose typing">' + renderMarkdown(state.planText) + '</div>';
    });
  }

  function startRun(message) {
    abortRun();
    var runId = ++state.runId;
    state.controller = new AbortController();
    state.planText = '';
    state.activeThread = null;
    markActiveThread();
    setRunning(true);
    el.results.hidden = true;
    clearRoute();
    renderSteps();
    setStep('understand', 'running');

    var final = null;
    var sawEvent = false;

    fetch('/api/travel/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Client-Id': state.clientId },
      body: JSON.stringify({ message: message }),
      signal: state.controller.signal
    }).then(function (response) {
      if (!response.ok) {
        return readJson(response).then(function (data) {
          var error = new Error((data && data.error) || 'The request failed.');
          error.status = response.status;
          throw error;
        });
      }
      setStep('understand', 'done');
      DATA_STEPS.forEach(function (id) { setStep(id, 'running'); });
      return readStream(response, function (event) {
        sawEvent = true;
        if (event.type === 'route') {
          showRoute(event.route);
        } else if (event.type === 'node') {
          onNode(event.node);
        } else if (event.type === 'token' && event.node === 'final_agent') {
          if (state.steps.plan !== 'running') setStep('plan', 'running');
          state.planText += event.content;
          el.results.hidden = false;
          el.yourRequest.textContent = message;
          selectTab('plan', false);
          paintLivePlan();
        } else if (event.type === 'final') {
          final = event;
        } else if (event.type === 'error') {
          throw new Error(event.error || 'Something went wrong while planning your trip.');
        }
      });
    }).then(function () {
      if (!final) throw new Error(sawEvent
        ? 'The connection closed before the plan was finished. Please try again.'
        : 'No response from the server. Please try again.');
      setStep('plan', 'done');
      state.activeThread = final.thread_id;
      showResults({
        query: message,
        answer: final.answer,
        flight_results: final.flight_results,
        hotel_results: final.hotel_results,
        weather_results: final.weather_results,
        currency_results: final.currency_results,
        route: final.route
      }, (Date.now() - state.startedAt) / 1000);
      clearStatus();
      if (runId === state.runId) setRunning(false);  // ready for the next request right away
      return loadHistory();
    }).catch(function (error) {
      if (error.name === 'AbortError') return;
      el.results.hidden = true;
      if (error.status === 400) {
        showNotice('reject', "I can't plan this request", error.message, true);
      } else if (error.status === 503) {
        showNotice('error', 'Planner temporarily unavailable', error.message, true);
      } else {
        showNotice('error', 'Something went wrong', error.message || 'Please try again.', true);
      }
    }).then(function () {
      if (runId === state.runId) setRunning(false);  // ignore cleanup from a run that was replaced
    });
  }

  // ---------- rendering results ----------
  function flightCard(flight, index) {
    if (flight.note) {
      return '<div class="note prose">' + renderMarkdown(flight.note) + '</div>';
    }
    var ok = flight.status === 'active' || flight.status === 'landed';
    var badge = flight.status ? '<span class="badge' + (ok ? ' badge-ok' : '') + '">' + esc(flight.status) + '</span>' : '';
    function end(info, side) {
      return '<div class="pass-end ' + side + '"><div class="pass-code">' + esc(info.iata || '-') + '</div>' +
        '<div class="pass-city">' + esc(info.airport) + '</div><div class="pass-time">' + esc(info.time) + '</div></div>';
    }
    var delay = (flight.dep.delay && flight.dep.delay !== 'N/A') ? ' · Departure delay ' + esc(flight.dep.delay) : '';
    return '<article class="pass tilt"><div class="pass-main">' +
      '<div class="pass-top"><span class="pass-airline">✈ ' + esc(flight.airline) + '</span>' + badge +
      '<span class="pass-flight">' + esc(flight.flight || 'Flight ' + (index + 1)) + '</span></div>' +
      '<div class="pass-route">' + end(flight.dep, 'left') + '<div class="pass-path"><span aria-hidden="true">✈</span></div>' + end(flight.arr, 'right') + '</div>' +
      '<div class="pass-meta">Departs terminal ' + esc(flight.dep.terminal) + ' · Arrives terminal ' + esc(flight.arr.terminal) + delay + '</div>' +
      '</div><div class="pass-stub"><div><div class="stub-label">Gate</div><div class="stub-value">' + esc(flight.dep.gate) + '</div></div>' +
      '<div class="barcode" aria-hidden="true"></div></div></article>';
  }

  function renderFlights(value) {
    var entries = P.splitEntries(value);
    if (!entries.length) return '<p class="empty">No flight information for this trip.</p>';
    return '<div class="cards">' + entries.map(function (entry, i) { return flightCard(P.parseFlight(entry), i); }).join('') + '</div>';
  }

  function renderHotels(value) {
    var entries = P.splitEntries(value);
    if (!entries.length) return '<p class="empty">No hotel information for this trip.</p>';
    if (entries.length === 1 && /^no hotels found/i.test(entries[0])) return '<div class="note"><p>' + esc(entries[0]) + '</p></div>';
    return '<div class="hotel-grid">' + entries.map(function (entry, i) {
      var hotel = P.parseHotel(entry);
      return '<article class="hotel hotel-' + (i % 5) + ' tilt"><div class="hotel-photo"><span class="hotel-num">#' + (i + 1) +
        '</span><span aria-hidden="true">🏨</span></div><div class="hotel-body"><div class="hotel-name">' + esc(hotel.name) + '</div>' +
        (hotel.address ? '<p class="address">' + esc(hotel.address) + '</p>' : '') +
        (hotel.tags.length ? '<div class="tags">' + hotel.tags.map(function (t) { return '<span class="tag">' + esc(t) + '</span>'; }).join('') + '</div>' : '') +
        '</div></article>';
    }).join('') + '</div>';
  }

  function renderWeatherAndCurrency(weatherText, currencyText) {
    var html = '';
    var weather = P.parseWeather(weatherText);
    if (weather) {
      html += '<h3 class="section-title">' + esc(weather.title) + '</h3>';
      if (weather.typical) {
        html += '<p class="banner">Typical conditions from past years for that month. This is not a forecast.</p>';
      }
      html += '<dl class="facts">' + weather.rows.map(function (row) {
        return '<div class="fact tilt"><span class="fact-icon" aria-hidden="true">' + (WEATHER_ICONS[row.label] || '🌍') + '</span><div><dt>' +
          esc(row.label) + '</dt><dd>' + esc(row.value) + '</dd></div></div>';
      }).join('') + '</dl>';
    } else {
      html += '<p class="empty">No weather information for this trip.</p>';
    }

    html += '<h3 class="section-title section-gap">Currency</h3>';
    var rate = P.parseCurrency(currencyText);
    if (rate) {
      html += '<div class="exchange tilt"><div class="exchange-side"><small>You pay</small>' + esc(rate.amount) + ' ' + esc(rate.from) + '</div>' +
        '<span class="exchange-arrow" aria-hidden="true">⇄</span>' +
        '<div class="exchange-side"><small>You get</small>' + esc(rate.converted) + ' ' + esc(rate.to) + '</div>' +
        '<div class="exchange-rate">Live rate: ' + esc(rate.rate) + '</div></div>';
    } else {
      html += '<p class="empty">' + esc(currencyText || 'No currency information for this trip.') + '</p>';
    }
    return html;
  }

  function showResults(data, seconds) {
    state.planText = data.answer || '';
    el.results.hidden = false;
    el.yourRequest.textContent = data.query ? 'Your request: ' + data.query : '';
    el.meta.textContent = seconds != null ? 'Generated in ' + P.formatSeconds(seconds) : '';
    el.panels.plan.innerHTML = state.planText
      ? '<div class="prose">' + renderMarkdown(state.planText) + '</div>'
      : '<p class="empty">No plan was saved for this trip.</p>';
    el.panels.flights.innerHTML = renderFlights(data.flight_results);
    el.panels.hotels.innerHTML = renderHotels(data.hotel_results);
    el.panels.weather.innerHTML = renderWeatherAndCurrency(data.weather_results, data.currency_results);
    ['flights', 'hotels', 'weather'].forEach(function (name) { enableTilt(el.panels[name]); });
    if (data.route) showRoute(data.route);
    selectTab('plan', false);
    markActiveThread();
  }

  // ---------- tabs ----------
  function selectTab(name, focus) {
    TABS.forEach(function (tab) {
      var button = $('#tab-' + tab);
      var selected = tab === name;
      button.setAttribute('aria-selected', selected ? 'true' : 'false');
      button.tabIndex = selected ? 0 : -1;
      el.panels[tab].hidden = !selected;
      if (selected && focus) button.focus();
    });
  }

  function onTabKey(event) {
    var index = TABS.indexOf(event.target.dataset.tab);
    if (index < 0) return;
    var next = null;
    if (event.key === 'ArrowRight') next = (index + 1) % TABS.length;
    else if (event.key === 'ArrowLeft') next = (index - 1 + TABS.length) % TABS.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = TABS.length - 1;
    if (next !== null) {
      event.preventDefault();
      selectTab(TABS[next], true);
    }
  }

  // ---------- composer ----------
  function updateCounter() {
    el.counter.textContent = el.prompt.value.length + ' / 1000';
  }

  function onSubmit(event) {
    event.preventDefault();
    if (state.running) return;
    var message = el.prompt.value.trim();
    if (!message) {
      showNotice('reject', 'Tell me about your trip', 'Describe where you want to go, for example: 5-day trip from Delhi to Goa in ' + futureMonth(2) + '.', false);
      el.prompt.focus();
      return;
    }
    closeDrawer();
    startRun(message);
  }

  function copyPlan() {
    if (!state.planText) return;
    var done = function (ok) {
      el.copyPlan.textContent = ok ? 'Copied!' : 'Copy failed';
      setTimeout(function () { el.copyPlan.textContent = 'Copy plan'; }, 1800);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(state.planText).then(function () { done(true); }, function () { done(false); });
    } else {
      done(false);
    }
  }

  // ---------- wiring ----------
  el.form.addEventListener('submit', onSubmit);
  el.prompt.addEventListener('input', updateCounter);
  el.prompt.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      el.form.requestSubmit();
    }
  });
  el.examples.addEventListener('click', function (event) {
    var chip = event.target.closest('.chip');
    if (!chip) return;
    el.prompt.value = chip.dataset.example;
    updateCounter();
    el.prompt.focus();
  });
  el.history.addEventListener('click', function (event) {
    var item = event.target.closest('.history-item');
    if (item) openThread(item.dataset.thread);
  });
  el.newChat.addEventListener('click', newChat);
  el.menuBtn.addEventListener('click', openDrawer);
  el.scrim.addEventListener('click', closeDrawer);
  document.addEventListener('keydown', function (event) { if (event.key === 'Escape') closeDrawer(); });
  el.copyPlan.addEventListener('click', copyPlan);
  document.querySelector('.tabs').addEventListener('click', function (event) {
    var tab = event.target.closest('[role="tab"]');
    if (tab) selectTab(tab.dataset.tab, false);
  });
  document.querySelector('.tabs').addEventListener('keydown', onTabKey);

  // ---------- start ----------
  renderExamples();
  updateCounter();
  loadHistory();

  // Exposed for automated UI tests.
  window.TravelMindApp = { renderMarkdown: renderMarkdown, flightCard: flightCard, renderFlights: renderFlights,
    renderHotels: renderHotels, renderWeatherAndCurrency: renderWeatherAndCurrency, newChat: newChat,
    showResults: showResults, selectTab: selectTab, state: state, globe: globe };
})();
