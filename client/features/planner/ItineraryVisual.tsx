import { PictureOutlined, ReloadOutlined } from '@ant-design/icons';
import { Button, Tag } from 'antd';
import { useEffect, useRef, useState } from 'react';
import type { ExampleDay } from '../../types';
import { apiErrorCode } from '../../api';

/** A temporary MiniMax visual layer for the currently visible itinerary day. */
export default function ItineraryVisual({
  city, day, enabled, authenticated,
}: {
  city: string;
  day: ExampleDay;
  enabled: boolean;
  authenticated: boolean;
}) {
  const [imageUrl, setImageUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const objectUrl = useRef('');

  const clearImage = () => {
    if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
    objectUrl.current = '';
    setImageUrl('');
  };

  useEffect(() => () => { clearImage(); }, []);
  useEffect(() => { clearImage(); setError(''); }, [city, day.day]);

  const generate = async () => {
    if (!enabled || !authenticated || busy) return;
    setBusy(true);
    setError('');
    try {
      const response = await fetch('/api/multimodal/trip-cover', {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ city: city.trim(), theme: day.theme, places: day.items.slice(0, 4).map((item) => item.title) }),
      });
      if (!response.ok) throw new Error(apiErrorCode(await response.json().catch(() => null), 'MINIMAX_REQUEST_FAILED'));
      const blob = await response.blob();
      if (!blob.size) throw new Error('MINIMAX_REQUEST_FAILED');
      clearImage();
      const nextUrl = URL.createObjectURL(blob);
      objectUrl.current = nextUrl;
      setImageUrl(nextUrl);
    } catch {
      setError('视觉封面暂未生成，请稍后重试。');
    } finally {
      setBusy(false);
    }
  };

  return <section className="itinerary-visual" aria-label="AI 景点视觉封面">
    <div className="itinerary-visual-heading">
      <div><PictureOutlined /><span><b>AI 景点视觉</b><small>为当天已展示的地点生成临时旅行封面，不保存至行程或分享链接。</small></span></div>
      <Tag color={enabled ? 'purple' : 'default'}>{enabled ? 'MiniMax 图像' : '待配置'}</Tag>
    </div>
    {imageUrl ? <img src={imageUrl} alt={`${city} ${day.theme} AI 旅行封面`} /> : <div className="itinerary-visual-placeholder"><PictureOutlined /><span>{enabled ? '生成一张与当天主题相匹配的旅行封面' : '配置 MiniMax 图像服务后即可生成旅行封面'}</span></div>}
    <div className="itinerary-visual-actions">
      <Button size="small" onClick={() => { void generate(); }} loading={busy} disabled={!enabled || !authenticated} icon={imageUrl ? <ReloadOutlined /> : <PictureOutlined />}>
        {imageUrl ? '重新生成' : '生成封面'}
      </Button>
      {!authenticated && <small>登录后可按需调用云端视觉生成。</small>}
      {error && <small className="narration-error" role="status">{error}</small>}
    </div>
  </section>;
}
