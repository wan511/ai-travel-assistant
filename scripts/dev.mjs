import { join } from 'node:path';
import { checkPort, checkRuntime, python, root, supervise } from './runtime.mjs';

checkRuntime();
await checkPort(3001, '127.0.0.1');
await checkPort(5173, 'localhost');
console.log('City Travel Assistant: http://localhost:5173');
console.log('Health: http://localhost:5173/api/health | Press Ctrl+C or q to stop both services.');
supervise([
  [python, ['-m', 'uvicorn', 'backend.app.main:app', '--host', '127.0.0.1', '--port', '3001',
    '--reload', '--reload-dir', 'backend', '--no-use-colors']],
  [process.execPath, [join(root, 'node_modules/vite/bin/vite.js')]],
]);
