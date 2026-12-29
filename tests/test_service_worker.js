const fs = require('fs');
const vm = require('vm');
const path = require('path');
const source = fs.readFileSync(path.join(__dirname, '..', 'web', 'sw.js'), 'utf8');

const handlers = {};
const matches = new Map();
const writes = [];
let cacheDeletes = [];
const cache = {
  async put(key, response) {
    writes.push(String(key));
    matches.set(String(key), response);
  },
  async match(key) { return matches.get(String(key)); }
};
const scopeUrl = 'http://192.168.43.10:5050/';
const scope = {
  registration: { scope: scopeUrl },
  location: { origin: 'http://192.168.43.10:5050' },
  URL,
  Request,
  Response,
  caches: {
    async open() { return cache; },
    async keys() { return ['other-app-cache', 'airflick-shell-old']; },
    async delete(key) { cacheDeletes.push(key); return true; }
  },
  clients: { async claim() {} },
  skipWaiting: async () => {},
  addEventListener(name, callback) { handlers[name] = callback; }
};
scope.self = scope;
vm.runInNewContext(source, scope);

async function main() {
  let navigationFetches = 0;
  scope.fetch = async (request) => {
    navigationFetches++;
    return new Response(`<html>live-${navigationFetches}</html>`, { status: 200 });
  };
  let installPromise;
  handlers.install({ waitUntil(promise) { installPromise = promise; } });
  await installPromise;
  if (writes.length !== 1 || !writes[0].endsWith('/')) {
    throw new Error('install must cache only the local app navigation shell');
  }

  let activationPromise;
  handlers.activate({ waitUntil(promise) { activationPromise = promise; } });
  await activationPromise;
  if (cacheDeletes.includes('other-app-cache') || !cacheDeletes.includes('airflick-shell-old')) {
    throw new Error('activation must only remove older AirFlick shell caches');
  }

  const navigationEvent = {
    request: { method: 'GET', mode: 'navigate', url: scopeUrl },
    respondWith(promise) { this.promise = promise; }
  };
  handlers.fetch(navigationEvent);
  const liveResponse = await navigationEvent.promise;
  if (!(await liveResponse.text()).includes('live-2')) {
    throw new Error('app navigation must prefer the current local receiver');
  }

  scope.fetch = async () => { throw new Error('receiver offline'); };
  const offlineNavigation = {
    request: { method: 'GET', mode: 'navigate', url: scopeUrl },
    respondWith(promise) { this.promise = promise; }
  };
  handlers.fetch(offlineNavigation);
  const cachedResponse = await offlineNavigation.promise;
  if (!(await cachedResponse.text()).includes('live-2')) {
    throw new Error('offline navigation should use the cached app shell');
  }

  for (const url of [`${scopeUrl}api/upload_chunk`, `${scopeUrl}assets/app.js`]) {
    const event = {
      request: { method: 'GET', mode: 'cors', url },
      respondWith(promise) { this.promise = promise; }
    };
    handlers.fetch(event);
    try { await event.promise; } catch (_error) {}
  }
  if (writes.length !== 2) {
    throw new Error('API and asset requests must not be written into the cache');
  }
  process.stdout.write('service worker navigation cache and live transfer bypass checks passed\n');
}

main().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
