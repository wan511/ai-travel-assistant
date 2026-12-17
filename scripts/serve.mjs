import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { checkPort, checkRuntime, python, root, supervise } from './runtime.mjs';

checkRuntime();
if (!existsSync(join(root, 'dist/index.html'))) throw new Error('Build the frontend first: build.cmd');
await checkPort(5173, 'localhost');
console.log('City Travel Assistant: http://localhost:5173 | Press Ctrl+C or q to stop.');
supervise([[python, ['-m', 'uvicorn', 'backend.app.main:app', '--host', 'localhost', '--port', '5173',
  '--no-use-colors'], { APP_ENV: 'local' }]]);
