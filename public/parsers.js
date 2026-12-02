/* Pure helpers that turn the API's text results into structured data (no DOM access). */
(function (root) {
  'use strict';

  var ENTRY_MARKER = '@@@ENTRY@@@';
  var NO_FLIGHTS_PREFIX = 'No live flight data available';
  var NOTE_PREFIX = 'NOTE:';
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

  /** Escape text for safe insertion into HTML. */
  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) { return HTML_ESCAPES[c]; });
  }

  /** Split a flights/hotels result (string, array or null) into separate entries. */
  function splitEntries(value) {
    if (value == null) return [];
    if (Array.isArray(value)) {
      return value.map(function (v) { return String(v).trim(); }).filter(Boolean);
    }
    var text = String(value).trim();
    if (!text) return [];
    return text.split(ENTRY_MARKER).map(function (part) { return part.trim(); }).filter(Boolean);
  }

  /** "2026-12-01T21:30:00+00:00" -> "01 Dec 2026, 21:30" (no timezone conversion). */
  function formatTime(iso) {
    var match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(iso || ''));
    if (!match) return iso && iso !== 'Unknown' ? String(iso) : '-';
    return match[3] + ' ' + MONTHS[Number(match[2]) - 1] + ' ' + match[1] + ', ' + match[4] + ':' + match[5];
  }

  /** Parse "Key: value" lines, grouped by the "Departure:" / "Arrival:" headers. */
  function parseKeyValues(text) {
    var sections = { top: {} };
    var current = 'top';
    String(text || '').split(/\r?\n/).forEach(function (raw) {
      var line = raw.trim();
      if (!line) return;
      if ((line === 'Departure:' || line === 'Arrival:')) {
        current = line.slice(0, -1);
        sections[current] = sections[current] || {};
        return;
      }
      var cleaned = line.replace(/^-+\s*/, '');
      var idx = cleaned.indexOf(':');
      if (idx > 0) {
        sections[current] = sections[current] || {};
        sections[current][cleaned.slice(0, idx).trim()] = cleaned.slice(idx + 1).trim();
      }
    });
    return sections;
  }

  /** One flight block -> {note} for "no flights" messages, else a structured flight. */
  function parseFlight(entry) {
    if (String(entry).indexOf(NOTE_PREFIX) === 0) return { note: String(entry).slice(NOTE_PREFIX.length).trim() };
    if (String(entry).indexOf(NO_FLIGHTS_PREFIX) === 0) return { note: String(entry) };
    var p = parseKeyValues(entry);
    var top = p.top || {};
    if (top.Kind === 'leg') {
      return {
        note: null,
        leg: {
          label: top.Leg, date: top.Date, from: top.From, to: top.To, airline: top.Airline, flight: top.Flight,
          departs: top.Departs, stops: Number(top.Stops), duration: Number(top.Duration), fare: Number(top.Fare)
        }
      };
    }
    var dep = p.Departure || {};
    var arr = p.Arrival || {};
    return {
      note: null,
      airline: top.Airline || 'Unknown airline',
      flight: top.Flight || '',
      status: top.Status || '',
      dep: {
        airport: dep.Airport || '', iata: dep.IATA || '', terminal: dep.Terminal || 'N/A',
        gate: dep.Gate || 'N/A', time: formatTime(dep.Scheduled), delay: dep.Delay || ''
      },
      arr: {
        airport: arr.Airport || '', iata: arr.IATA || '', terminal: arr.Terminal || 'N/A',
        gate: arr.Gate || 'N/A', time: formatTime(arr.Scheduled), delay: arr.Delay || ''
      }
    };
  }

  /** One hotel block ("1. Name / Address: ... / Categories: ...") -> {name, address, tags}. */
  function parseHotel(entry) {
    var lines = String(entry).split(/\r?\n/).map(function (l) { return l.trim(); }).filter(Boolean);
    if (!lines.length) return { name: 'Hotel', address: '', tags: [], location: null, website: null };
    var hotel = { name: lines[0].replace(/^\d+\.\s*/, ''), address: '', tags: [], location: null, website: null };
    lines.slice(1).forEach(function (line) {
      var lower = line.toLowerCase();
      if (lower.indexOf('address:') === 0) {
        hotel.address = line.slice(line.indexOf(':') + 1).trim();
      } else if (lower.indexOf('location:') === 0) {
        var coords = line.slice(line.indexOf(':') + 1).split(',').map(Number);
        if (coords.length === 2 && isFinite(coords[0]) && isFinite(coords[1])) hotel.location = { lat: coords[0], lon: coords[1] };
      } else if (lower.indexOf('website:') === 0) {
        var url = line.slice(line.indexOf(':') + 1).trim();
        if (/^https?:\/\//i.test(url)) hotel.website = url;   // never link anything but http(s)
      } else if (lower.indexOf('categories:') === 0) {
        hotel.tags = line.slice(line.indexOf(':') + 1).split(',').map(function (t) { return t.trim(); })
          .filter(function (t) { return t && t !== 'accommodation' && t !== 'accommodation.hotel'; });
      }
    });
    return hotel;
  }

  /** Weather text -> {title, typical, rows:[{label, value}]}. */
  function parseWeather(text) {
    var lines = String(text || '').split(/\r?\n/).map(function (l) { return l.trim(); }).filter(Boolean);
    if (!lines.length) return null;
    var rows = [];
    lines.slice(1).forEach(function (line) {
      var idx = line.indexOf(':');
      if (idx > 0) rows.push({ label: line.slice(0, idx).trim(), value: line.slice(idx + 1).trim() });
    });
    return { title: lines[0], typical: lines[0].indexOf('Typical') === 0, rows: rows };
  }

  /** "1 INR = 0.0398 AED (rate: 0.0397)" -> parts, or null when it isn't that shape. */
  function parseCurrency(text) {
    var m = /^([\d.,]+)\s+([A-Z]{3})\s*=\s*([\d.,]+)\s+([A-Z]{3})\s*\(rate:\s*([\d.eE+-]+)\)/.exec(String(text || '').trim());
    return m ? { amount: m[1], from: m[2], converted: m[3], to: m[4], rate: m[5] } : null;
  }

  /** "2027-02-04" -> {weekday: "Thu", day: "04", month: "Feb 2027"} (no timezone shifts). */
  function splitDate(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ''));
    if (!m) return { weekday: '', day: String(iso || '-'), month: '' };
    var weekday = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).getUTCDay()];
    return { weekday: weekday, day: m[3], month: MONTHS[+m[2] - 1] + ' ' + m[1] };
  }

  /** 12345 -> "₹12,345" (Indian digit grouping). */
  function formatRupees(amount) {
    return '₹' + Number(amount).toLocaleString('en-IN');
  }

  /** 375 -> "6h 15m". */
  function formatMinutes(minutes) {
    if (!minutes || minutes < 0) return '';
    return Math.floor(minutes / 60) + 'h ' + String(minutes % 60).padStart(2, '0') + 'm';
  }

  /** 18.4 -> "18s", 75 -> "1m 15s". */
  function formatSeconds(seconds) {
    var s = Math.max(0, Math.round(seconds));
    return s < 60 ? s + 's' : Math.floor(s / 60) + 'm ' + (s % 60) + 's';
  }

  var api = {
    ENTRY_MARKER: ENTRY_MARKER,
    NO_FLIGHTS_PREFIX: NO_FLIGHTS_PREFIX,
    escapeHtml: escapeHtml,
    splitEntries: splitEntries,
    formatTime: formatTime,
    parseKeyValues: parseKeyValues,
    parseFlight: parseFlight,
    parseHotel: parseHotel,
    parseWeather: parseWeather,
    parseCurrency: parseCurrency,
    formatSeconds: formatSeconds,
    splitDate: splitDate,
    formatRupees: formatRupees,
    formatMinutes: formatMinutes
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.TravelMindParsers = api;
})(typeof window !== 'undefined' ? window : globalThis);
