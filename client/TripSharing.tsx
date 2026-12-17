import { useEffect, useState } from 'react';
import { Alert, Button, Input, Popconfirm } from 'antd';
import { CalendarOutlined, CopyOutlined, DownloadOutlined, EnvironmentOutlined, ExportOutlined, FilePdfOutlined, ShareAltOutlined } from '@ant-design/icons';
import type { TripShare } from './types';
import { downloadItinerary, localTime, sharingRequest } from './sharing';

export default function TripSharing({ tripId, title, headers, disabled }: {
  tripId?: string;
  title?: string;
  headers: Record<string, string>;
  disabled: boolean;
}) {
  const [shares, setShares] = useState<TripShare[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let active = true;
    if (!tripId) return;
    setLoading(true);
    void sharingRequest<{ shares: TripShare[] }>(`/api/trips/${tripId}/shares`, { headers })
      .then((data) => { if (active) setShares(data.shares); })
      .catch((reason: Error) => { if (active) setError(reason.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [tripId, headers]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError('');
    setNotice('');
    try { await action(); } catch (reason) {
      setError(reason instanceof Error ? reason.message : '操作未完成，请重试。');
    } finally { setBusy(false); }
  };

  const createShare = () => run(async () => {
    const share = await sharingRequest<TripShare>(`/api/trips/${tripId}/shares`, { method: 'POST', headers });
    setShares((current) => [share, ...current]);
    setNotice('分享链接已生成，可以复制或在新窗口查看。');
  });

  const revoke = (token: string) => run(async () => {
    await sharingRequest(`/api/trips/${tripId}/shares/${token}`, { method: 'DELETE', headers });
    setShares((current) => current.filter((share) => share.token !== token));
    setNotice('链接已撤销，之后无法再通过该链接查看或导出。已下载的文本不会被收回。');
  });

  const exportTrip = (format: 'txt' | 'ics' | 'pdf' | 'geojson', label: string) => run(async () => {
    const filenames = { txt: '旅行行程.txt', ics: '旅行行程.ics', pdf: '旅行行程.pdf', geojson: '旅行地点.geojson' };
    await downloadItinerary(`/api/trips/${tripId}/export?export_format=${format}`, headers, filenames[format]);
    setNotice(`已开始下载${label}。`);
  });

  return <div className="trip-sharing" aria-label="行程分享和导出">
    <h3>{title ? `分享与导出：${title}` : '分享与导出'}</h3>
    <p>分享和导出使用所选行程已保存的版本。链接公开展示每日安排、景点和路线，不包含聊天记录与个人偏好。</p>
    <p>每次分享会生成独立快照，后续修改不会更新旧链接；链接默认 30 天后失效，也可随时撤销。删除原行程会使全部链接失效。</p>
    <div className="sharing-actions">
      <Button icon={<ShareAltOutlined />} onClick={() => { void createShare(); }} disabled={!tripId || disabled || busy || loading}>生成分享链接</Button>
      <Button icon={<DownloadOutlined />} onClick={() => { void exportTrip('txt', '行程文本'); }} disabled={!tripId || disabled || busy}>文本</Button>
      <Button icon={<CalendarOutlined />} onClick={() => { void exportTrip('ics', 'iCal 日历'); }} disabled={!tripId || disabled || busy}>iCal</Button>
      <Button icon={<FilePdfOutlined />} onClick={() => { void exportTrip('pdf', 'PDF 行程单'); }} disabled={!tripId || disabled || busy}>PDF</Button>
      <Button icon={<EnvironmentOutlined />} onClick={() => { void exportTrip('geojson', '地图收藏清单'); }} disabled={!tripId || disabled || busy}>地图清单</Button>
    </div>
    {!tripId && <p className="sharing-hint">先生成行程，再从历史记录中选择需要分享或导出的行程。</p>}
    {loading && <p role="status">正在读取分享链接…</p>}
    {error && <Alert type="error" showIcon title={error} />}
    {notice && <p role="status" className="sharing-notice">{notice}</p>}
    <div className="share-list">
      {shares.map((share) => {
        const url = new URL(share.path, window.location.origin).href;
        return <article className="share-link-card" key={share.token}>
          <div><strong>只读快照 · {localTime(share.created_at)}</strong><p>原行程版本：{localTime(share.source_updated_at)}</p><p>有效至：{localTime(share.expires_at)}</p></div>
          <Input aria-label="分享链接" readOnly value={url} onFocus={(event) => event.target.select()} />
          <div className="sharing-actions">
            <Button icon={<CopyOutlined />} onClick={() => { void run(async () => {
              try { await navigator.clipboard.writeText(url); setNotice('链接已复制。'); }
              catch { setNotice('无法自动复制，请选中上方链接后按 Ctrl+C。'); }
            }); }} disabled={busy}>复制链接</Button>
            <Button href={url} target="_blank" rel="noopener noreferrer" icon={<ExportOutlined />}>新窗口查看</Button>
            <Popconfirm title="撤销此分享链接？" description="此链接将立即失效，已下载的文本不会被收回。" onConfirm={() => revoke(share.token)} okText="撤销分享" cancelText="取消">
              <Button danger disabled={busy || disabled}>撤销分享</Button>
            </Popconfirm>
          </div>
        </article>;
      })}
    </div>
  </div>;
}
