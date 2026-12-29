const fs = require('fs');
const crypto = require('crypto');
const vm = require('vm');

const html = fs.readFileSync(require('path').join(__dirname, '..', 'web', 'index.html'), 'utf8');
const start = html.indexOf('    async function sha256Hex(blob) {');
const end = html.indexOf('    function formatBytes', start);
if (start < 0 || end < 0) throw new Error('sha256Hex function was not found');
const source = html.slice(start, end);
const context = { Blob, Uint8Array, DataView, Uint32Array, Math, Promise };
vm.runInNewContext(`${source}\nthis.hash = sha256Hex;`, context);

const negotiationStart = html.indexOf('    const CHUNK_SIZE = 2 * 1024 * 1024;');
const negotiationEnd = html.indexOf('    let activeTransfer = {', negotiationStart);
if (negotiationStart < 0 || negotiationEnd < 0) throw new Error('chunk negotiation helpers were not found');
const negotiationSource = html.slice(negotiationStart, negotiationEnd);
const negotiationContext = {};
vm.runInNewContext(`${negotiationSource}\nthis.chunkSize = () => negotiatedChunkSize; this.apply = applyChunkNegotiation; this.chunkCount = getChunkCount; this.chunkBounds = getChunkBounds; this.recoverable = getRecoverableChunkIndex;`, negotiationContext);

async function checkRepeatTransfers() {
  const assert = require('node:assert/strict');
  const ui = () => ({style: {}, classList: {add() {}, remove() {}}});
  const timers = [];
  const page = {
    Date: {now: () => 1000}, crypto: crypto.webcrypto, navigator: {}, pairingToken: 'test', apiBase: '',
    activeTransfer: {}, selectedFiles: [], currentX: 0, activeObjectUrl: null,
    playWhooshSound() {}, playSuccessChime() {}, setStatus() {}, connectionBadge() {},
    fetch: async () => ({}), setTimeout: fn => timers.push(fn)
  };
  for (const name of ['card', 'transferHud', 'hudPauseBtn', 'hudProgressFill', 'hudSpeed',
      'hudFileName', 'previewWrapper', 'placeholder', 'cardIcon', 'cardTitle', 'cardDesc',
      'extBadge', 'fileName', 'fileHint', 'fileInput', 'cardFileInput', 'cameraInput']) {
    page[name] = ui();
  }
  const requests = [];
  page.apiBase = 'http://localhost:5050';
  page.window = {location: new URL(page.apiBase)};
  page.FormData = FormData;
  page.XMLHttpRequest = class {
    constructor() { this.upload = {}; requests.push(this); }
    open() {}
    setRequestHeader(name, value) { (this.headers ??= {})[name] = value; }
    send(body) { this.body = body; }
    abort() {}
    respond(status, result) {
      this.status = status;
      this.responseText = JSON.stringify(result);
      this.onload();
    }
  };
  page.sha256Hex = context.hash;
  vm.runInNewContext(html.slice(end, html.indexOf('    function handleFiles(')), page);
  const sender = html.slice(html.indexOf('    function chunkDigest('), html.indexOf('    const GIST_ENDPOINT_RAW'));
  const recovery = html.slice(html.indexOf('    async function recoverAfterNetworkChange'), html.indexOf('    async function initServerConnection'));
  vm.runInNewContext([negotiationSource, sender, recovery].join('\n'), page);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const file = Object.assign(new Blob(['abc']), {name: 'one.txt'});
  const sha256 = crypto.createHash('sha256').update('abc').digest('hex');
  page.selectedFiles = [file];
  page.triggerFlickFly();
  page.triggerFlickFly();
  await settle();
  assert.equal(requests.length, 1, 'suppress a duplicate flick during upload');
  assert.equal(requests[0].body.get('chunk_sha256'), sha256);
  requests[0].respond(200, {status: 'completed', size: file.size, filename: file.name, sha256});
  page.triggerFlickFly();
  assert.equal(requests.length, 1, 'wait for the completion animation');
  timers.shift()();
  assert.equal(page.selectedFiles.length, 0);
  page.selectedFiles = [file];
  page.triggerFlickFly();
  await settle();
  assert.equal(requests.length, 2, 'allow another flick after completion');
  requests[1].respond(503, {});
  page.cancelActiveTransfer();
  page.triggerFlickFly();
  await settle();
  assert.equal(requests.length, 3, 'allow retry after cancellation');
  timers.shift()();
  assert.equal(requests.length, 3, 'discard the retry timer after cancellation');

  let reconnect;
  page.refreshLocalConnection = () => new Promise(resolve => { reconnect = resolve; });
  requests[2].onerror();
  page.cancelActiveTransfer();
  page.triggerFlickFly();
  reconnect(true);
  await settle();
  assert.equal(requests.length, 4, 'ignore a stale reconnect after a new flick');

  page.refreshLocalConnection = async () => true;
  for (let attempt = 0; attempt < 4; attempt++) {
    requests.at(-1).ontimeout();
    await settle();
  }
  assert.equal(requests.length, 7, 'limit retries even if the connection probe succeeds');
  assert.equal(page.activeTransfer.isRunning, false);
  page.triggerFlickFly();
  await settle();
  assert.equal(requests.length, 8, 'allow retry after failure');
  page.cancelActiveTransfer();
  page.applyChunkNegotiation({raw_chunks: true});
  page.triggerFlickFly();
  await settle();
  const request = requests.at(-1);
  assert.equal(request.headers['Content-Type'], 'application/octet-stream');
  const meta = JSON.parse(decodeURIComponent(request.headers['X-AirFlick-Meta']));
  assert.equal(meta.chunk_sha256, sha256);
  assert.equal(await request.body.text(), 'abc');
  request.upload.onprogress({lengthComputable: true, loaded: 1});
  const progress = page.hudProgressFill.style.width;
  request.upload.onprogress({lengthComputable: true, loaded: 2});
  assert.equal(page.hudProgressFill.style.width, progress);
  request.respond(401, {});
  assert.equal(page.activeTransfer.isRunning, false);
  assert.equal(timers.length, 0, 'do not retry a revoked credential');
  const nextFile = Object.assign(new Blob([Buffer.alloc(2 * 1024 * 1024 + 3, 0x51)]), {name:'next.bin'});
  const transfer = {file: nextFile, chunkSize: 2 * 1024 * 1024, hashes: []};
  const firstHash = page.chunkDigest(transfer, 0);
  const secondHash = page.chunkDigest(transfer, 1);
  assert.equal(page.chunkDigest(transfer, 0), firstHash);
  assert.equal(await secondHash, crypto.createHash('sha256').update('QQQ').digest('hex'));
  assert.equal(await firstHash, crypto.createHash('sha256').update(Buffer.alloc(2 * 1024 * 1024, 0x51)).digest('hex'));
  transfer.file = file;
  assert.equal(await page.chunkDigest(transfer, 0), sha256);

}

async function checkReconnect() {
  const assert = require('node:assert/strict');
  const token = 'c'.repeat(64);
  const id = crypto.createHash('sha256').update('AirFlick receiver:' + token).digest('hex').slice(0, 32);
  const name = 'http://home.local:5050';
  const first = 'http://192.168.2.10:5050';
  const second = 'http://192.168.2.20:5050';
  const saved = new Map();
  const storage = map => ({
    getItem: k => map.get(k), setItem: (k, v) => map.set(k, v), removeItem: k => map.delete(k)
  });
  const info = (lan, receiver_id = id) => ({status: 'online', receiver_id, lan_url: lan,
    mdns_available: true, mdns_url: name, raw_chunks: true, preferred_chunk_size: 8388608});
  const reachable = new Map([[first, info(first)]]);
  const probes = [];
  let historyPath;
  const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  const element = () => ({events: {}, style: {}, addEventListener(k, fn) { this.events[k] = fn; },
    showModal() { this.open = true; }});
  async function open(url, blocked = false) {
    const nodes = {};
    const document = Object.assign(element(), {getElementById: k => nodes[k] ??= element()});
    const window = Object.assign(element(), {navigator: {}, location: new URL(url),
      localStorage: storage(saved), sessionStorage: storage(new Map()), matchMedia: () => ({matches: false})});
    if (blocked) Object.defineProperty(window, 'localStorage', {get() { throw Error('storage denied'); }});
    const page = vm.createContext({window, document, navigator: window.navigator, Blob, URL, AbortController,
      history: {replaceState(a, b, path) {historyPath = path;}}, setTimeout: () => 1, clearTimeout() {},
      fetch: async (url, options) => {
        const origin = new URL(url).origin;
        probes.push({url, options});
        if (!reachable.has(origin)) throw Error('offline');
        return {ok: true, json: async () => reachable.get(origin)};
      }});
    vm.runInContext(script, page);
    await new Promise(resolve => setImmediate(resolve));
    return {nodes, window, document, value: expr => vm.runInContext(expr, page)};
  }
  const initial = await open(first + '/#token=' + token);
  assert.equal(initial.value("localOrigin('http://10.example.com:5050')"), '');
  assert.equal(initial.value("localOrigin('http://home.local:9999')"), '');
  assert.equal(historyPath, '/');
  assert.equal(saved.get('airflick_token'), token);
  assert.equal(initial.value('apiBase'), first);
  assert.equal(saved.get('airflick_mdns'), name);
  await initial.nodes.shortcutButton.events.click();
  assert.equal(initial.nodes.shortcutGuide.open, true);
  reachable.set(first, info(first, 'other-pc'));
  reachable.set(name, info(second));
  const reopened = await open(first);
  assert.equal(reopened.value('apiBase'), name, 'ignore wrong receiver at old DHCP address');
  assert.match(reopened.nodes.targetPc.textContent, /IP changed.*192.168.2.20/);
  assert.equal(reopened.value('pairingToken'), token);
  assert.equal(reopened.value('rawChunks'), true);
  reachable.clear();
  await reopened.window.events.online();
  assert.equal(reopened.value('apiBase'), '');
  reachable.set(second, info(second));
  reopened.document.events.visibilitychange();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(reopened.value('apiBase'), second, 'use remembered IP when mDNS is unavailable');
  assert.equal(saved.get('airflick_token'), token);
  const restricted = await open(second + '/#token=' + token, true);
  assert.equal(restricted.value('pairingToken'), token);
  assert.equal(restricted.value('pairingSaved'), false);
  assert.ok(probes.every(p => !JSON.stringify(p).includes(token)), 'never include token in discovery');
}

async function check(input) {
  const bytes = Buffer.from(input);
  const actual = await context.hash(new Blob([bytes]));
  const expected = crypto.createHash('sha256').update(bytes).digest('hex');
  if (actual !== expected) throw new Error(`hash mismatch for ${bytes.length} bytes`);
}

(async () => {
  await checkRepeatTransfers();
  await checkReconnect();
  await check(Buffer.alloc(0));
  await check(Buffer.from('abc'));
  await check(Buffer.alloc(2 * 1024 * 1024, 0x5a));
  const twoMiB = 2 * 1024 * 1024;
  const eightMiB = 8 * 1024 * 1024;
  const sixteenMiB = 16 * 1024 * 1024;
  const expectChunkSize = (value, expected, label) => {
    const actual = negotiationContext.apply(value);
    if (actual !== expected || negotiationContext.chunkSize() !== expected) {
      throw new Error(`${label}: expected ${expected}, got ${actual}`);
    }
  };
  expectChunkSize(null, twoMiB, 'missing capability preserves legacy clients');
  expectChunkSize({}, twoMiB, 'older receiver defaults to 2 MiB');
  expectChunkSize({ chunk_size: eightMiB }, eightMiB, 'fast 8 MiB capability');
  expectChunkSize({ recommended_chunk_size: sixteenMiB }, sixteenMiB, 'fast 16 MiB capability');
  expectChunkSize({ transfer_profile: 'fast', preferred_chunk_size: eightMiB }, eightMiB, 'server preferred fast size');
  expectChunkSize({ transfer_chunk_size: 3 * 1024 * 1024 }, 3 * 1024 * 1024, 'valid 3 MiB capability');
  for (const invalid of [0, 1, 17 * 1024 * 1024, 'not-a-number', 8.5 * 1024 * 1024]) {
    expectChunkSize({ chunk_size: invalid }, twoMiB, `invalid capability ${invalid}`);
  }
  expectChunkSize({ transfer_profile: 'conservative', preferred_chunk_size: twoMiB,
    fast_chunk_size: eightMiB }, twoMiB, 'server conservative profile');
  const fileSize = 23 * 1024 * 1024 + 7;
  for (const size of [twoMiB, eightMiB, sixteenMiB]) {
    const expectedCount = Math.ceil(fileSize / size);
    if (negotiationContext.chunkCount(fileSize, size) !== expectedCount) throw new Error(`bad chunk count at ${size}`);
    const last = negotiationContext.chunkBounds(fileSize, expectedCount - 1, size);
    if (last.end !== fileSize || last.end - last.start > size) throw new Error(`bad final chunk bounds at ${size}`);
  }
  if (negotiationContext.recoverable({ expected_chunk_index: 3 }, 5, 10) !== 3) {
    throw new Error('server durable resume index was not accepted');
  }
  for (const response of [
    { expected_chunk_index: -1 }, { expected_chunk_index: 6 },
    { expected_chunk_index: 'not-a-number' }, { expected_chunk_index: null },
    { expected_chunk_index: true }, { expected_chunk_index: 1.5 }
  ]) {
    if (negotiationContext.recoverable(response, 5, 6) !== null) {
      throw new Error(`unsafe resume index was accepted: ${JSON.stringify(response)}`);
    }
  }
  process.stdout.write('frontend saved pairing, reconnect, transfer lifecycle, SHA-256, chunk negotiation, and geometry checks passed\n');
})().catch(error => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
