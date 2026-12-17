const messages: Record<string, string> = {
  TRIP_NOT_FOUND: '未找到这份行程，请刷新历史记录。',
  SHARE_NOT_FOUND: '分享链接不存在或已失效。',
  STORAGE_UNAVAILABLE: '暂时无法读取或保存数据，请稍后重试。',
  USER_ID_REQUIRED: '无法识别本地用户，请刷新页面后重试。',
};

async function checkedFetch(url: string, init?: RequestInit) {
  let response: Response;
  try {
    response = await fetch(url, { ...init, signal: AbortSignal.timeout(15_000) });
  } catch (error) {
    throw new Error(error instanceof DOMException && error.name === 'TimeoutError'
      ? '请求超时，请稍后重试。' : '无法连接服务，请检查服务是否已启动。');
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const code = body?.code ?? body?.detail?.code;
    throw new Error(messages[code] ?? '操作未完成，请稍后重试。');
  }
  return response;
}

export async function sharingRequest<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await checkedFetch(url, init);
  const payload = await response.json();
  return payload.data as T;
}

export async function downloadItinerary(url: string, headers?: Record<string, string>, filename = '旅行行程.txt') {
  const response = await checkedFetch(url, { headers });
  const blobUrl = URL.createObjectURL(await response.blob());
  const anchor = document.createElement('a');
  anchor.href = blobUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
}

export function localTime(value: string) {
  return new Date(value).toLocaleString('zh-CN', { hour12: false });
}
