import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import { mkdir, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const version = '24.21.0';
const archiveName = `node-v${version}-win-x64.zip`;
const expectedHash = '158f7685b44de51f6c0df1d153526cbcd3e1bc739a8dfc607721cef75de9e541';
const tools = join(root, '.tools');
const executable = join(tools, `node-v${version}-win-x64`, 'node.exe');
if (process.platform !== 'win32' || process.arch !== 'x64') {
  throw new Error('This helper is for Windows x64. Install Node.js 24 for your platform.');
}
if (existsSync(executable)) {
  console.log(`Project Node.js is ready: ${executable}`);
} else {
  await mkdir(tools, { recursive: true });
  console.log(`Downloading official Node.js ${version} into .tools ...`);
  const response = await fetch(`https://nodejs.org/dist/v${version}/${archiveName}`, {
    signal: AbortSignal.timeout(180_000),
  });
  if (!response.ok) throw new Error(`Node.js download failed: HTTP ${response.status}`);
  const data = Buffer.from(await response.arrayBuffer());
  if (createHash('sha256').update(data).digest('hex') !== expectedHash) {
    throw new Error('Node.js archive checksum mismatch. Nothing was extracted.');
  }
  const archive = join(tools, archiveName);
  await writeFile(archive, data);
  const quote = (value) => "'" + value.replaceAll("'", "''") + "'";
  const result = spawnSync('powershell.exe', ['-NoProfile', '-Command',
    `Expand-Archive -LiteralPath ${quote(archive)} -DestinationPath ${quote(tools)} -Force`],
    { stdio: 'inherit', windowsHide: true });
  if (result.status !== 0) throw new Error('Node.js extraction failed.');
  console.log(`Project Node.js is ready: ${executable}`);
}
