import { PauseCircleOutlined, SoundOutlined } from '@ant-design/icons';
import { Button, Tag } from 'antd';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { ExampleDay } from '../../types';
import { apiErrorCode } from '../../api';

/**
 * Uses MiniMax only after an explicit click from an authenticated user.  The
 * browser's own speech API remains a private fallback when cloud voice is not
 * configured or not available.
 */
export default function ItineraryNarrator({
  city, day, remoteEnabled, authenticated,
}: {
  city: string;
  day: ExampleDay;
  remoteEnabled: boolean;
  authenticated: boolean;
}) {
  const [speaking, setSpeaking] = useState(false);
  const [synthesizing, setSynthesizing] = useState(false);
  const [usingCloudVoice, setUsingCloudVoice] = useState(false);
  const [cloudError, setCloudError] = useState('');
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const supported = typeof window !== 'undefined' && 'speechSynthesis' in window;
  const narration = useMemo(() => [
    `${city}第${day.day}天，${day.theme}。`,
    ...day.items.map((item) => `${item.time}，${item.title}，${item.note}`),
  ].join('。'), [city, day]);

  const stopNarration = () => {
    if (supported) window.speechSynthesis.cancel();
    audioRef.current?.pause();
    audioRef.current = null;
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    audioUrlRef.current = null;
    setSpeaking(false);
    setUsingCloudVoice(false);
  };

  useEffect(() => () => { stopNarration(); }, []);

  const speakInBrowser = () => {
    if (!supported) return;
    const utterance = new SpeechSynthesisUtterance(narration);
    utterance.lang = 'zh-CN';
    utterance.rate = 1;
    utterance.onend = () => setSpeaking(false);
    utterance.onerror = () => setSpeaking(false);
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    setUsingCloudVoice(false);
    setSpeaking(true);
  };

  const speakWithMiniMax = async () => {
    setCloudError('');
    setSynthesizing(true);
    try {
      const response = await fetch('/api/multimodal/narration', {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: narration }),
      });
      if (!response.ok) throw new Error(apiErrorCode(await response.json().catch(() => null), 'MINIMAX_REQUEST_FAILED'));
      const blob = await response.blob();
      if (!blob.size) throw new Error('MINIMAX_REQUEST_FAILED');
      const url = URL.createObjectURL(blob);
      audioUrlRef.current = url;
      const audio = new Audio(url);
      audioRef.current = audio;
      audio.onended = () => stopNarration();
      audio.onerror = () => { setCloudError('云端语音暂不可用，已切换为本机播报。'); stopNarration(); speakInBrowser(); };
      await audio.play();
      setUsingCloudVoice(true);
      setSpeaking(true);
    } catch {
      stopNarration();
      setCloudError('云端语音暂不可用，已切换为本机播报。');
      speakInBrowser();
    } finally {
      setSynthesizing(false);
    }
  };

  const toggleNarration = () => {
    if (speaking) {
      stopNarration();
      return;
    }
    if (remoteEnabled && authenticated) {
      void speakWithMiniMax();
      return;
    }
    speakInBrowser();
  };

  return <div className="itinerary-narrator" aria-label="行程语音播报">
    <div><SoundOutlined /><span><b>行程语音播报</b><small>{remoteEnabled && authenticated ? '点击后将当天行程发送至 MiniMax 合成，不在本服务存储音频。' : '使用本机朗读当天安排，不上传个人行程内容。'}</small></span></div>
    <Button size="small" onClick={toggleNarration} loading={synthesizing} disabled={!supported || synthesizing} icon={speaking ? <PauseCircleOutlined /> : <SoundOutlined />}>
      {speaking ? '停止播报' : supported ? '播报当天' : '浏览器不支持'}
    </Button>
    <Tag>{usingCloudVoice ? 'MiniMax 云端语音' : supported ? '本机 TTS' : '不可用'}</Tag>
    {cloudError && <small className="narration-error" role="status">{cloudError}</small>}
  </div>;
}
