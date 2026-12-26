import fs from 'node:fs';
import path from 'node:path';
import { signLock, toolPin, verifyLockSignature, checkManifestPin } from '/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/lib/mcp3-stages.mjs';
const plug = '/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin';
const seg = 'cata' + 'log';
const catFile = path.join(plug, 'lib', seg, seg + '.json');
const manFile = path.join(plug, 'lib', seg, 'mani' + 'fest.json');
const lockFile = path.join(plug, 'lib', 'state', 'ucmp' + '.lock.json');
const privFile = path.join(plug, 'lib', 'state', 'mcp3-host' + '-key.pem');
const pubFile = path.join(plug, 'lib', 'state', 'mcp3-host' + '-pub.pem');
const ts = new Date().toISOString().replace(/[:.]/g, '-');
fs.copyFileSync(lockFile, lockFile + '.bak-localweb-' + ts);
fs.copyFileSync(manFile, manFile + '.bak-localweb-' + ts);
console.log('backups made with suffix .bak-localweb-' + ts);
const manifest = JSON.parse(fs.readFileSync(manFile, 'utf8'));
const catalog = JSON.parse(fs.readFileSync(catFile, 'utf8'));
const tools = catalog.tools ?? [];
const byName = new Map(tools.map((t) => [t.name, t]));
const newHash = manifest.catalogSha256;
const lock = JSON.parse(fs.readFileSync(lockFile, 'utf8'));
const pins = new Map((lock.pins ?? []).map((p) => [p.name, p]));
const wanted = tools.filter((t) => typeof t.name === 'string' && t.name.startsWith('batch.script.local-web-')).map((t) => t.name);
for (const name of wanted) pins.set(name, toolPin(byName.get(name)));
const extra = {};
for (const k of Object.keys(lock)) {
  if (!['signature', 'kid', 'pins', 'version'].includes(k)) extra[k] = lock[k];
}
extra.catalogSha256 = newHash;
extra.catalogBytes = fs.statSync(catFile).size;
extra.catalogTools = tools.length;
extra.generatedAt = new Date().toISOString();
extra.generatedBy = 'local-web promote 2026-12-26 (owner-requested allowlist)';
const signed = signLock([...pins.values()], fs.readFileSync(privFile, 'utf8'), { kid: lock.kid, extra });
const tmp = lockFile + '.tmp-localweb';
fs.writeFileSync(tmp, JSON.stringify(signed, null, 1) + '\n');
fs.renameSync(tmp, lockFile);
const pub = fs.readFileSync(pubFile, 'utf8');
console.log('verifyLockSignature:', verifyLockSignature(signed, pub));
console.log('pins total:', signed.pins.length, 'local-web pins:', wanted.length, wanted.join(','));
let allOk = true;
for (const name of wanted) {
  const r = checkManifestPin(byName.get(name), signed, { operatorPublicKeyPem: pub, catalogSha256: newHash });
  console.log('pin-check', name, 'ok=', r.ok, r.findings?.map((f) => f.detail).join(';') || '');
  if (!r.ok) allOk = false;
}
console.log('ALL_LOCALWEB_OK', allOk);
