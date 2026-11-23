const http = require('http');

// ── Config ────────────────────────────────────────────────────────
const PORT = 8080;
const HOST = '0.0.0.0';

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

  // Routes
  if (req.url === '/fire/power') {
    const payload = { ...events.power, ts: new Date().toISOString() };
    res.writeHead(200);
    res.end(JSON.stringify(payload));
    console.log('[MOCK] Fired: POWER_STATION_ATTACK');

  } else if (req.url === '/fire/water') {
    const payload = { ...events.water, ts: new Date().toISOString() };
    res.writeHead(200);
    res.end(JSON.stringify(payload));
    console.log('[MOCK] Fired: WATER_ATTACK');

  } else if (req.url === '/fire/clear') {
    const payload = { ...events.clear, ts: new Date().toISOString() };
    res.writeHead(200);
    res.end(JSON.stringify(payload));
    console.log('[MOCK] Fired: CLEAR_ALL');

  } else if (req.url === '/status') {
    res.writeHead(200);
    res.end(JSON.stringify({ status: 'online', version: '1.0.0', mock: true }));
    console.log('[MOCK] Status checked');

  } else {
    res.writeHead(200);
    res.end(JSON.stringify({
      message: 'Dreemar Mock Event Emitter running',
      routes: {
        '/fire/power' : 'Fire POWER_STATION_ATTACK event',
        '/fire/water' : 'Fire WATER_ATTACK event',
        '/fire/clear' : 'Clear all AR overlays',
        '/status'     : 'Check server status'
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
  console.log(`  http://localhost:${PORT}/status      <- Check status`);
  console.log('');
  console.log('  Waiting for requests...');
  console.log('===========================================');
});


