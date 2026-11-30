const http = require('http');

// ── Config ────────────────────────────────────────────────────────
// Port 8080 by default; override with GATEWAY_PORT so the launcher can
// run the mock beside the real gateway or on a non-default port.
const PORT = parseInt(process.env.GATEWAY_PORT, 10) || 8080;
const HOST = '0.0.0.0';

// ── Event queue (mirrors tlr_gateway.py) ──────────────────────────
// Unity's EventListener.cs polls /status every second and expects the
// pending event to come back on the poll, not on the fire call. So the
// mock must hold events in a queue, exactly like the real gateway:
//   * an event stays available for EVENT_TTL seconds;
//   * each client IP receives each event exactly once.
const EVENT_TTL = 15; // seconds an event stays available to devices that haven't seen it

const recentEvents = [];   // { event, queuedAt }
const consumedByIp = new Map();  // client ip -> Set of delivered eventIds

function queueEvent(event) {
  recentEvents.push({ event, queuedAt: Date.now() });
}

function nextEventFor(ip) {
  const now = Date.now();
  // Purge expired events.
  while (recentEvents.length && now - recentEvents[0].queuedAt > EVENT_TTL * 1000) {
    recentEvents.shift();
  }
  const currentIds = new Set(recentEvents.map((e) => e.event.eventId));
  let seen = consumedByIp.get(ip);
  if (!seen) {
    seen = new Set();
    consumedByIp.set(ip, seen);
  }
  // Drop ids of events that have already expired.
  for (const id of Array.from(seen)) {
    if (!currentIds.has(id)) seen.delete(id);
  }
  for (const entry of recentEvents) {
    if (!seen.has(entry.event.eventId)) {
      seen.add(entry.event.eventId);
      return entry.event;
    }
  }
  return null;
}

// ── Mock event payloads ───────────────────────────────────────────
const events = {
  power: {
    eventId: "mock-001",
    type: "POWER_STATION_ATTACK",
    severity: "HIGH",
    source: "TLR_RANGE_MOCK",
    ts: new Date().toISOString(),
    geo: [
      { anchorId: "SUBSTATION_A", weight: 0.7 },
      { anchorId: "CBD_FEEDER_1", weight: 0.3 }
    ],
    meta: {
      team: "RED",
      note: "breaker_trip_cascade",
      advisory: "Stay clear of downed lines"
    }
  },
  water: {
    eventId: "mock-002",
    type: "WATER_ATTACK",
    severity: "HIGH",
    source: "TLR_RANGE_MOCK",
    ts: new Date().toISOString(),
    geo: [
      { anchorId: "WTR_PLANT", weight: 0.7 },
      { anchorId: "RES_ZONE_A", weight: 0.3 }
    ],
    meta: {
      team: "RED",
      advisory: "Boil water immediately",
      note: "chlorination_bypass"
    }
  },
  clear: {
    eventId: "mock-003",
    type: "CLEAR_ALL",
    severity: "NONE",
    source: "TLR_RANGE_MOCK",
    ts: new Date().toISOString(),
    geo: [],
    meta: { note: "all_clear" }
  }
};

// ── HTTP Server ───────────────────────────────────────────────────
const server = http.createServer((req, res) => {

  // Allow requests from Unity on local network
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, OPTIONS');
  res.setHeader('Content-Type', 'application/json');

  if (req.method === 'OPTIONS') {
    res.writeHead(204);
    res.end();
    return;
  }

  // ── POST /announce ──────────────────────────────────────────────
  // The CMS pushes TV announcements to Unity through the gateway.
  // Same contract as tlr_gateway.py's /announce.
  if (req.method === 'POST' && req.url === '/announce') {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      let parsed;
      try {
        parsed = JSON.parse(body || '{}');
      } catch (e) {
        res.writeHead(400, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ ok: false, error: 'invalid JSON body' }));
        return;
      }
      const event = {
        eventId: `mock-announce-${Date.now()}`,
        type: 'ANNOUNCEMENT',
        severity: parsed.severity || 'LOW',
        source: 'CMS',
        ts: new Date().toISOString(),
        geo: [],
        meta: {
          advisory: parsed.text || '',
          note: 'cms_announcement'
        }
      };
      queueEvent(event);
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ ok: true }));
      console.log(`[MOCK] /announce (${event.severity}): ${event.meta.advisory.slice(0, 60)}`);
    });
    return;
  }

  // Routes
  if (req.url === '/fire/power') {
    const payload = { ...events.power, eventId: `mock-power-${Date.now()}`, ts: new Date().toISOString() };
    queueEvent(payload);
    res.writeHead(200);
    res.end(JSON.stringify(payload));
    console.log('[MOCK] Fired: POWER_STATION_ATTACK');

  } else if (req.url === '/fire/water') {
    const payload = { ...events.water, eventId: `mock-water-${Date.now()}`, ts: new Date().toISOString() };
    queueEvent(payload);
    res.writeHead(200);
    res.end(JSON.stringify(payload));
    console.log('[MOCK] Fired: WATER_ATTACK');

  } else if (req.url === '/fire/clear') {
    const payload = { ...events.clear, eventId: `mock-clear-${Date.now()}`, ts: new Date().toISOString() };
    queueEvent(payload);
    res.writeHead(200);
    res.end(JSON.stringify(payload));
    console.log('[MOCK] Fired: CLEAR_ALL');

  } else if (req.url === '/status') {
    // Unity polls here every second — hand it the next pending event for
    // this client IP, or a heartbeat when the queue is empty.
    const event = nextEventFor(req.socket.remoteAddress);
    if (event) {
      res.writeHead(200);
      res.end(JSON.stringify(event));
      console.log(`[MOCK] Delivered: ${event.type}`);
    } else {
      res.writeHead(200);
      res.end(JSON.stringify({ status: 'online', version: '1.0.0', mock: true }));
      console.log('[MOCK] Status checked');
    }

  } else {
    res.writeHead(200);
    res.end(JSON.stringify({
      message: 'Dreemar Mock Event Emitter running',
      routes: {
        '/fire/power' : 'Fire POWER_STATION_ATTACK event',
        '/fire/water' : 'Fire WATER_ATTACK event',
        '/fire/clear' : 'Clear all AR overlays',
        '/announce'   : 'POST {text, severity} -> custom TV announcement',
        '/status'     : 'Check server status / poll for pending event'
      }
    }));
  }
});

server.listen(PORT, HOST, () => {
  console.log('');
  console.log('===========================================');
  console.log('  Dreemar Mock Event Emitter');
  console.log('  Version 1.0.0');
  console.log('===========================================');
  console.log(`  Running on http://localhost:${PORT}`);
  console.log('');
  console.log('  Available routes:');
  console.log(`  http://localhost:${PORT}/fire/power  <- Fire power attack`);
  console.log(`  http://localhost:${PORT}/fire/water  <- Fire water attack`);
  console.log(`  http://localhost:${PORT}/fire/clear  <- Clear all overlays`);
  console.log(`  http://localhost:${PORT}/announce    <- POST TV announcement`);
  console.log(`  http://localhost:${PORT}/status      <- Check status / poll event`);
  console.log('');
  console.log('  Waiting for requests...');
  console.log('===========================================');
});


