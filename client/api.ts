export type SseEvent = {
  event: string;
  data: unknown;
};

/** Return only an allowlisted server error code; never surface arbitrary text. */
export function apiErrorCode(value: unknown, fallback = 'MODEL_REQUEST_FAILED') {
  if (!value || typeof value !== 'object') return fallback;
  const code = (value as { code?: unknown }).code;
  return typeof code === 'string' ? code : fallback;
}

function parseSseBlock(block: string): SseEvent | null {
  let event = 'message';
  const dataLines: string[] = [];
  for (const line of block.split(/\r?\n/)) {
    if (!line || line.startsWith(':')) continue;
    const separator = line.indexOf(':');
    const field = separator === -1 ? line : line.slice(0, separator);
    const value = separator === -1 ? '' : line.slice(separator + 1).replace(/^ /, '');
    if (field === 'event') event = value;
    if (field === 'data') dataLines.push(value);
  }
  if (!dataLines.length) return null;
  try {
    return { event, data: JSON.parse(dataLines.join('\n')) };
  } catch {
    return null;
  }
}

/**
 * Consume standards-compliant server-sent events, including CRLF streams and
 * multi-line `data:` payloads. Keeping this in one module prevents the chat
 * and planning flows from drifting apart as new stream event types are added.
 */
export async function consumeSse(response: Response, onEvent: (event: SseEvent) => void) {
  if (!response.body) throw new Error('STREAM_UNAVAILABLE');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const consumeCompleteBlocks = () => {
    const blocks = buffer.split(/\r?\n\r?\n/);
    buffer = blocks.pop() ?? '';
    blocks.forEach((block) => {
      const event = parseSseBlock(block);
      if (event) onEvent(event);
    });
  };

  while (true) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done });
    consumeCompleteBlocks();
    if (done) break;
  }
  buffer += decoder.decode();
  if (buffer.trim()) {
    const event = parseSseBlock(buffer);
    if (event) onEvent(event);
  }
}
