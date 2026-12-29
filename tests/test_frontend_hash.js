const fs = require('fs');
const crypto = require('crypto');
const vm = require('vm');

const html = fs.readFileSync(require('path').join(__dirname, '..', 'web', 'index.html'), 'utf8');
for (const required of [
  "localStorage.getItem('airflick_token')",
  "localStorage.setItem('airflick_token', pairingToken)",
  'function refreshLocalConnection',
  'function recoverAfterNetworkChange',
  "localStorage.setItem('airflick_mdns', mdnsBase)",
  "setStatus(pairingToken",
  "navigator.serviceWorker.register('sw.js?v=11')"
]) {
  if (!html.includes(required)) throw new Error(`persistent pairing/reconnect guard missing: ${required}`);
}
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

async function check(input) {
  const bytes = Buffer.from(input);
  const actual = await context.hash(new Blob([bytes]));
  const expected = crypto.createHash('sha256').update(bytes).digest('hex');
  if (actual !== expected) throw new Error(`hash mismatch for ${bytes.length} bytes`);
}

(async () => {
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
  process.stdout.write('frontend SHA-256, chunk negotiation, and geometry checks passed\n');
})().catch(error => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
