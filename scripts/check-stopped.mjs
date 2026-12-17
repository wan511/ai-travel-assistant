import { checkPort } from './runtime.mjs';

await checkPort(3001, '127.0.0.1');
await checkPort(5173, 'localhost');
