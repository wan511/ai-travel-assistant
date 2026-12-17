import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn, spawnSync } from 'node:child_process';
import net from 'node:net';

export const root = dirname(dirname(fileURLToPath(import.meta.url)));
export const python = join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');

export function checkRuntime() {
  if (!existsSync(python)) throw new Error('Missing .venv. Run setup.cmd first.');
  if (Number(process.versions.node.split('.')[0]) !== 24) {
    throw new Error('Please use start-dev.cmd or Node.js 24.');
  }
}

export async function checkPort(port, host) {
  await new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', () => reject(new Error(`Port ${port} is occupied. Stop the existing service before starting.`)));
    server.listen({ port, host, exclusive: true }, () => server.close(resolve));
  });
}

export function supervise(commands) {
  const children = [];
  let stopping = false;
  const interactive = Boolean(process.stdin.isTTY);
  const stop = (code = 0) => {
    if (stopping) return;
    stopping = true;
    if (interactive) process.stdin.setRawMode(false);
    process.stdin.pause();
    const active = children.filter(child => child.pid && child.exitCode === null);
    if (active.length) {
      const result = spawnSync(python, [join(root, 'scripts/stop_processes.py'), ...active.map(child => String(child.pid))],
        { stdio: 'inherit', windowsHide: true, timeout: 10_000, env: { ...process.env, PYTHONUTF8: '1' } });
      if (result.error || result.status !== 0) {
        console.error('Could not stop every child process. Check the startup window.');
        process.exitCode = 1;
      }
    }
    process.exitCode = process.exitCode || code;
  };
  for (const [command, args, env = {}] of commands) {
    const child = spawn(command, args, { cwd: root, stdio: ['ignore', 'inherit', 'inherit'], windowsHide: true,
      env: { ...process.env, PYTHONUTF8: '1', ...env } });
    children.push(child);
    child.once('error', (error) => { console.error(error.message); stop(1); });
    child.once('exit', (code) => { if (!stopping) stop(code ?? 1); });
  }
  process.on('SIGINT', () => stop(0));
  process.on('SIGTERM', () => stop(0));
  if (interactive) {
    process.stdin.setRawMode(true);
    process.stdin.resume();
    process.stdin.on('data', (chunk) => {
      const text = chunk.toString();
      if (text.includes('\u0003') || text.trim().toLowerCase() === 'q') stop(0);
    });
  }
}
