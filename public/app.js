/* TravelMind web UI: a trip-planning chat. Talks to the FastAPI backend (same origin),
   renders plans, keeps the conversation going, and drives the 3D globe. */
(function () {
  'use strict';

  var P = window.TravelMindParsers;
  var esc = P.escapeHtml;

  // ---------- constants ----------
  var STEPS = [
    { id: 'understand', label: 'Samajh rahe hain aapka plan' },
    { id: 'flights', label: 'Sasti flights dhoondh rahe hain', node: 'flight_agent' },
    { id: 'hotels', label: 'Mast hotels chun rahe hain', node: 'hotel_agent' },
    { id: 'weather', label: 'Mausam ka haal pooch rahe hain', node: 'weather_agent' },
    { id: 'currency', label: 'Paise ka hisaab laga rahe hain', node: 'currency_agent' },
    { id: 'plan', label: 'Aapka plan likh rahe hain', node: 'final_agent' }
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
  var HERO_DEFAULT = {
    eyebrow: 'Chhutti ki ghanti baj gayi.',
    title: 'Where to <span class="accent">next</span>?',
    subtitle: 'Bas bol do kahan jaana hai. Sasti flights, mast hotels aur poora plan, sab hum dekh lenge. Aap bas bag pack karo.'
  };

  // Cheeky, couple- and friend-friendly lines that rotate on the home page.
  var HERO_LINES = [
    ['Ghar pe baithe-baithe bore ho gaye?', 'Bore ho rahe ho to trip plan kijiye. Goa ki hawa aur sasti flights bula rahi hain.'],
    ['Aaj raat ka plan? Ek hotel, ek balcony, aur sirf hum do.', 'Bas jagah batao, flights aur romantic stays hum dhoondh lenge.'],
    ['Usse bolo bag pack kare. Surprise hum denge.', 'Ek date, ek flight, ek unforgettable weekend. Plan abhi banta hai.'],
    ['Netflix and chill purana ho gaya.', 'Ab beach and chill try karo. Do tickets, ek sunset, aur zero tension.'],
    ['Single ho ya taken, chhutti toh banti hai.', 'Kisi ke saath jao ya kisi se wahin mil jao. Trip ka plan hum bana dete hain.'],
    ['Thoda door chalo, thoda kareeb aao.', 'Honeymoon ya anniversary, sundar jagah aur budget wali flights, dono ready hain.'],
    ['Phone mein chat bahut ho gayi.', 'Ab saath mein ghoomo. Bas bata do kab aur kahan, baaki romance hum sambhal lenge.'],
    ['Dil bhi bore ho raha hai kya?', 'Chalo kahin door, jahan sirf aap ho, woh ho aur khoobsurat nazare.']
  ];

  // ---------- DOM ----------
  var $ = function (selector) { return document.querySelector(selector); };
  var el = {
    form: $('#plan-form'), prompt: $('#prompt'), counter: $('#counter'), submit: $('#submit'),
    examples: $('#examples'), status: $('#status'), results: $('#results'), history: $('#history'),
    newChat: $('#new-chat'), menuBtn: $('#menu-btn'), scrim: $('#scrim'), sidebar: $('#sidebar'),
    yourRequest: $('#your-request'), meta: $('#meta'), copyPlan: $('#copy-plan'),
    hero: $('#hero'), globe: $('#globe'), caption: $('#globe-caption'),
    heroEyebrow: $('#hero-eyebrow'), heroTitle: $('#hero-title'), heroSubtitle: $('#hero-subtitle'),
    transcript: $('#transcript'), chatForm: $('#chat-form'), chatInput: $('#chat-input'),
    chatSend: $('#chat-send'), chatSuggest: $('#chat-suggest'),
    panels: { plan: $('#panel-plan'), flights: $('#panel-flights'), hotels: $('#panel-hotels'), weather: $('#panel-weather') }
  };

  // ---------- state ----------
  var state = {
    clientId: getClientId(),
    activeThread: null,
    chat: false,          // true once a trip exists and follow-ups are possible
    turns: [],            // [{user, assistant, kind: 'plan' | 'answer'}]
    trip: null,           // {origin, destination, start_date, travel_month, ...} of the current plan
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

  function titleCase(text) {
    return String(text || '').replace(/\w\S*/g, function (w) { return w.charAt(0).toUpperCase() + w.slice(1); });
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

  // ---------- examples + follow-up suggestions ----------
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

  function renderSuggestions() {
    var trip = state.trip || {};
    var items = [
      { text: 'Change the departure date to ', focus: true, label: '📅 Date badlo' },
      { text: 'Make it cheaper', label: '💸 Thoda sasta karo' },
      { text: 'Add 2 more days', label: '➕ 2 din aur' },
      { text: trip.start_date ? 'What is the weather like on those dates?' : 'Which date in this month is best for flights?', label: trip.start_date ? '🌤️ Weather then?' : '✈️ Best date?' }
    ];
    el.chatSuggest.innerHTML = items.map(function (item) {
      return '<button type="button" class="chip" data-suggest="' + esc(item.text) + '" data-focus="' + (item.focus ? '1' : '') + '">' + esc(item.label) + '</button>';
    }).join('');
  }

  // ---------- chat mode ----------
  function setHero(chatTrip) {
    if (chatTrip && chatTrip.destination) {
      el.heroEyebrow.textContent = 'Bag ready hai?';
      el.heroTitle.textContent = 'Your trip to ' + titleCase(chatTrip.destination);
      el.heroSubtitle.textContent = 'Date galat lag rahi hai? Hotel mehenga hai? Bol do, plan abhi badal denge.';
    } else {
      el.heroTitle.innerHTML = HERO_DEFAULT.title;
      showHeroLine();
    }
  }

  var heroRun = 0, heroIndex = Math.floor(Math.random() * HERO_LINES.length);

  function showHeroLine() {
    var line = HERO_LINES[heroIndex];
    el.heroEyebrow.textContent = line[0];
    el.heroSubtitle.textContent = line[1];
  }

  function pause(ms) { return new Promise(function (resolve) { setTimeout(resolve, ms); }); }

  /** Types `text` into `node` one letter at a time; stops quietly if a newer run started. */
  function typeInto(node, text, speed, run) {
    node.textContent = '';
    node.classList.add('typing');
    return new Promise(function (resolve) {
      var i = 0;
      (function step() {
        if (run !== heroRun) return resolve(false);
        node.textContent = text.slice(0, ++i);
        if (i < text.length) return setTimeout(step, speed);
        node.classList.remove('typing');
        resolve(true);
      })();
    });
  }

  /** Home page only: type a line above and below "Where to next?", hold it, then move on to the next. */
  async function rotateHeroLines(on) {
    var run = ++heroRun;
    el.heroEyebrow.classList.remove('typing');
    el.heroSubtitle.classList.remove('typing');
    if (!on) return;
    if (REDUCED_MOTION) return showHeroLine();
    while (run === heroRun) {
      var line = HERO_LINES[heroIndex];
      el.heroSubtitle.textContent = '';   // the old second line goes away while the new first line types
      if (!(await typeInto(el.heroEyebrow, line[0], 32, run))) return;
      if (!(await typeInto(el.heroSubtitle, line[1], 16, run))) return;
      await pause(3800);
      heroIndex = (heroIndex + 1) % HERO_LINES.length;
    }
  }

  function setChatMode(on) {
    state.chat = on;
    document.body.classList.toggle('chat-mode', on);
    el.chatForm.hidden = !on;
    setHero(on ? state.trip : null);
    rotateHeroLines(!on);
    if (on) renderSuggestions();
    updateFormsDisabled();
  }

  function updateFormsDisabled() {
    el.submit.disabled = state.running;
    el.chatSend.disabled = state.running;
    el.chatInput.disabled = state.running;
    el.submit.querySelector('.btn-label').textContent = state.running ? 'Plan ban raha hai...' : 'Plan banao';
  }

  // ---------- transcript ----------
  function bubbleUser(text) {
    return '<div class="bubble bubble-user">' + esc(text) + '</div>';
  }

  function bubbleAi(markdown) {
    return '<div class="bubble bubble-ai"><span class="bubble-label">TravelMind</span><div class="prose">' + renderMarkdown(markdown) + '</div></div>';
  }

  function lastPlanIndex() {
    for (var i = state.turns.length - 1; i >= 0; i--) if (state.turns[i].kind === 'plan') return i;
    return -1;
  }

  /** The conversation so far: user bubbles, short answers, and earlier plans collapsed. */
  function renderTranscript(extra) {
    var latestPlan = lastPlanIndex();
    var html = state.turns.map(function (turn, i) {
      var out = bubbleUser(turn.user);
      if (turn.kind === 'answer') {
        out += bubbleAi(turn.assistant);
      } else if (i !== latestPlan && turn.assistant) {
        out += '<div class="bubble bubble-ai"><details><summary>Earlier plan (replaced by a newer one)</summary><div class="prose">' +
          renderMarkdown(turn.assistant) + '</div></details></div>';
      }
      return out;
    }).join('');
    el.transcript.innerHTML = html + (extra || '');
    el.transcript.hidden = !state.turns.length && !extra;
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
        state.turns = (data.turns || []).map(function (t) { return { user: t.user, assistant: t.assistant, kind: t.kind || 'plan' }; });
        var planTurn = state.turns[lastPlanIndex()] || { user: '', assistant: '' };
        state.activeThread = threadId;
        state.trip = data.trip || null;
        markActiveThread();
        showResults({
          query: planTurn.user,
          answer: planTurn.assistant,
          flight_results: data.flight_results,
          hotel_results: data.hotel_results,
          weather_results: data.weather_results,
          currency_results: data.currency_results,
          route: data.route
        }, null);
        setChatMode(true);
        renderTranscript();
      })
      .catch(function () {
        showNotice('error', 'Could not open this trip', 'Check your connection and try again.');
      });
  }

  // ---------- new chat ----------
  function newChat() {
    if (state.running) abortRun();
    state.activeThread = null;
    state.turns = [];
    state.trip = null;
    state.planText = '';
    el.prompt.value = '';
    el.chatInput.value = '';
    updateCounter();
    clearStatus();
    el.results.hidden = true;
    el.transcript.hidden = true;
    el.transcript.innerHTML = '';
    Object.keys(el.panels).forEach(function (key) { el.panels[key].innerHTML = ''; });
    el.yourRequest.textContent = '';
    el.meta.textContent = '';
    selectTab('plan', false);
    clearRoute();
    setChatMode(false);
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
    if (retryButton) retryButton.addEventListener('click', function () { activeInput().focus(); });
  }

  function onNode(node) {
    var step = STEPS.filter(function (s) { return s.node === node; })[0];
    if (step) setStep(step.id, 'done');
    if (DATA_STEPS.every(function (id) { return state.steps[id] === 'done'; }) && state.steps.plan === 'pending') {
      setStep('plan', 'running');
    }
  }

  // ---------- running a request ----------
  function activeInput() { return state.chat ? el.chatInput : el.prompt; }

  function setRunning(running) {
    state.running = running;
    updateFormsDisabled();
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
    var followUp = state.chat && !!state.activeThread;
    var intent = followUp ? 'pending' : 'new';
    var answerText = '';
    state.planText = '';
    setRunning(true);
    clearStatus();

    if (followUp) {
      // keep the conversation on screen; show the user's message and a "thinking" bubble at once
      renderTranscript(bubbleUser(message) + '<div class="bubble bubble-ai"><span class="thinking" id="thinking">Soch rahe hain</span></div>');
      el.chatInput.value = '';
      var thinking = $('#thinking');
      if (thinking) thinking.scrollIntoView({ block: 'nearest', behavior: REDUCED_MOTION ? 'auto' : 'smooth' });
    } else {
      state.activeThread = null;
      markActiveThread();
      el.results.hidden = true;
      clearRoute();
      renderSteps();
      setStep('understand', 'running');
    }

    var final = null;
    var sawEvent = false;
    var body = { message: message };
    if (followUp) body.thread_id = state.activeThread;

    fetch('/api/travel/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Client-Id': state.clientId },
      body: JSON.stringify(body),
      signal: state.controller.signal
    }).then(function (response) {
      if (!response.ok) {
        return readJson(response).then(function (data) {
          var error = new Error((data && data.error) || 'The request failed.');
          error.status = response.status;
          throw error;
        });
      }
      if (!followUp) {
        setStep('understand', 'done');
        DATA_STEPS.forEach(function (id) { setStep(id, 'running'); });
      }
      return readStream(response, function (event) {
        sawEvent = true;
        if (event.type === 'intent') {
          intent = event.intent;
          if (intent === 'replan') {
            // a change to the trip: show the progress path and rebuild the plan
            el.results.hidden = true;
            renderSteps();
            setStep('understand', 'done');
            DATA_STEPS.forEach(function (id) { setStep(id, 'running'); });
          }
        } else if (event.type === 'route') {
          showRoute(event.route);
        } else if (event.type === 'node') {
          onNode(event.node);
        } else if (event.type === 'token' && event.node === 'answer_agent') {
          answerText += event.content;
          renderTranscript('<div class="bubble bubble-ai"><span class="bubble-label">TravelMind</span><div class="prose typing">' +
            renderMarkdown(answerText) + '</div></div>');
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
        ? 'The connection closed before the answer was finished. Please try again.'
        : 'No response from the server. Please try again.');
      state.activeThread = final.thread_id;
      if (final.trip) state.trip = final.trip;

      if (final.intent === 'answer') {
        state.turns.push({ user: message, assistant: final.answer, kind: 'answer' });
        renderTranscript();
      } else {
        setStep('plan', 'done');
        state.turns.push({ user: message, assistant: final.answer, kind: 'plan' });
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
        setChatMode(true);
        renderTranscript();
        if (followUp) el.results.scrollIntoView({ block: 'start', behavior: REDUCED_MOTION ? 'auto' : 'smooth' });
      }
      if (runId === state.runId) setRunning(false);  // ready for the next message right away
      var last = el.transcript.lastElementChild;
      if (last && final.intent === 'answer') last.scrollIntoView({ block: 'nearest', behavior: REDUCED_MOTION ? 'auto' : 'smooth' });
      return loadHistory();
    }).catch(function (error) {
      if (error.name === 'AbortError') return;
      if (followUp) { renderTranscript(); el.chatInput.value = message; }   // keep what they typed, drop the half message
      else el.results.hidden = true;
      if (error.status === 400) {
        showNotice('reject', "I can't do that", error.message, true);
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
  /** "Indira Gandhi International Airport (DEL)" -> {name, code}. */
  function splitPlace(text) {
    var m = /^(.*)\s\(([A-Z]{3})\)$/.exec(String(text || ''));
    return m ? { name: m[1], code: m[2] } : { name: '', code: String(text || '-') };
  }

  /** One flight of the trip (outbound or return) as a boarding pass. */
  function legCard(leg) {
    var day = P.splitDate(leg.date);
    var from = splitPlace(leg.from);
    var to = splitPlace(leg.to);
    var stops = leg.stops === 0 ? 'Non-stop' : (leg.stops > 0 ? leg.stops + (leg.stops === 1 ? ' stop' : ' stops') : '');
    var when = day.weekday + ' ' + day.day + ' ' + day.month + (leg.departs && leg.departs !== 'unknown' ? ', ' + leg.departs : '');
    var duration = P.formatMinutes(leg.duration);
    return '<article class="pass tilt"><div class="pass-main">' +
      '<div class="pass-top"><span class="pass-airline">✈ ' + esc(leg.airline) + '</span>' +
      '<span class="badge' + (leg.label === 'Outbound' ? ' badge-ok' : '') + '">' + esc(leg.label) + '</span>' +
      '<span class="pass-flight">' + esc(leg.flight) + '</span></div>' +
      '<div class="pass-route"><div class="pass-end left"><div class="pass-code">' + esc(from.code) + '</div><div class="pass-city">' +
      esc(from.name) + '</div><div class="pass-time">' + esc(when) + '</div></div>' +
      '<div class="pass-path"><span aria-hidden="true">✈</span></div>' +
      '<div class="pass-end right"><div class="pass-code">' + esc(to.code) + '</div><div class="pass-city">' + esc(to.name) +
      '</div><div class="pass-time">' + (duration ? 'Flight time ' + esc(duration) : '') + '</div></div></div>' +
      '<div class="pass-meta">' + esc(stops) + (leg.stops > 0 ? " (the fare data does not say where it stops)" : '') + '</div></div>' +
      '<div class="pass-stub"><div><div class="stub-label">Fare from</div><div class="stub-value">' + esc(P.formatRupees(leg.fare)) +
      '</div></div><div class="barcode" aria-hidden="true"></div></div></article>';
  }

  function flightCard(flight, index) {
    if (flight.note) {
      return '<div class="note prose">' + renderMarkdown(flight.note) + '</div>';
    }
    if (flight.leg) return legCard(flight.leg);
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

  /** Buttons on a hotel card: where it is (map) and, when it has one, its website. */
  function hotelActions(hotel) {
    var links = '';
    if (hotel.location) {
      var query = encodeURIComponent(hotel.location.lat + ',' + hotel.location.lon);
      links += '<a class="btn btn-small" href="https://www.google.com/maps/search/?api=1&query=' + query +
        '" target="_blank" rel="noopener noreferrer">📍 View on map</a>';
    }
    if (hotel.website) {
      links += '<a class="btn btn-small btn-site" href="' + esc(hotel.website) + '" target="_blank" rel="noopener noreferrer">🌐 Website</a>';
    }
    return links ? '<div class="hotel-actions">' + links + '</div>' : '';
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
        hotelActions(hotel) + '</div></article>';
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
    if (data.route) {
      showRoute(data.route);
      // remember where the trip goes so the chat header can name it
      state.trip = Object.assign({}, state.trip || {}, { destination: data.route.destination && data.route.destination.name });
    }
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

  // ---------- composers (first message + chat follow-ups) ----------
  function updateCounter() {
    el.counter.textContent = el.prompt.value.length + ' / 1000';
  }

  function submitMessage(message, input) {
    if (state.running) return;
    message = message.trim();
    if (!message) {
      showNotice('reject', 'Tell me about your trip', state.chat
        ? 'Kya badalna hai? Likho, jaise: 25 January se 6 din ka karo.'
        : 'Describe where you want to go, for example: 5-day trip from Delhi to Goa in ' + futureMonth(2) + '.', false);
      input.focus();
      return;
    }
    closeDrawer();
    startRun(message);
  }

  function growChatInput() {
    el.chatInput.style.height = 'auto';
    el.chatInput.style.height = Math.min(el.chatInput.scrollHeight, 140) + 'px';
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
  el.form.addEventListener('submit', function (event) { event.preventDefault(); submitMessage(el.prompt.value, el.prompt); });
  el.chatForm.addEventListener('submit', function (event) { event.preventDefault(); submitMessage(el.chatInput.value, el.chatInput); });
  el.prompt.addEventListener('input', updateCounter);
  el.prompt.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      el.form.requestSubmit();
    }
  });
  el.chatInput.addEventListener('input', growChatInput);
  el.chatInput.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && !event.shiftKey) {   // Enter sends, Shift+Enter adds a line
      event.preventDefault();
      el.chatForm.requestSubmit();
    }
  });
  el.examples.addEventListener('click', function (event) {
    var chip = event.target.closest('.chip');
    if (!chip) return;
    el.prompt.value = chip.dataset.example;
    updateCounter();
    el.prompt.focus();
  });
  el.chatSuggest.addEventListener('click', function (event) {
    var chip = event.target.closest('.chip');
    if (!chip) return;
    if (chip.dataset.focus) {
      el.chatInput.value = chip.dataset.suggest;   // the user finishes the sentence
      growChatInput();
      el.chatInput.focus();
    } else {
      submitMessage(chip.dataset.suggest, el.chatInput);
    }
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
  rotateHeroLines(true);
  updateCounter();
  loadHistory();

  // Exposed for automated UI tests.
  window.TravelMindApp = { renderMarkdown: renderMarkdown, flightCard: flightCard, renderFlights: renderFlights,
    renderHotels: renderHotels, renderWeatherAndCurrency: renderWeatherAndCurrency, newChat: newChat,
    showResults: showResults, selectTab: selectTab, state: state, globe: globe, setChatMode: setChatMode,
    renderTranscript: renderTranscript };
})();
