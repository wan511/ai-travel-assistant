import { useEffect, useState } from 'react';
import { Alert, Button, Tag } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import type { SharedTrip } from './types';
import { downloadItinerary, localTime, sharingRequest } from './sharing';

export default function SharedTripPage({ token }: { token: string }) {
  const [data, setData] = useState<SharedTrip | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [exportError, setExportError] = useState('');
  const [downloading, setDownloading] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    document.title = '分享行程 · AI 旅行助手';
    setData(null);
    setError('');
    setLoading(true);
    if (!/^(?:[A-Za-z0-9_-]{43}|[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43})$/.test(token)) {
      setError('分享链接格式不正确，请检查是否复制完整。');
      setLoading(false);
      return;
    }
    void sharingRequest<SharedTrip>(`/api/shares/${token}`)
      .then((result) => { if (active) { setData(result); document.title = `${result.title} · 分享行程`; } })
      .catch((reason: Error) => { if (active) setError(reason.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [token, attempt]);

  const download = async () => {
    setDownloading(true);
    setExportError('');
    try { await downloadItinerary(`/api/shares/${token}/export`); }
    catch (reason) { setExportError(reason instanceof Error ? reason.message : '导出失败，请重试。'); }
    finally { setDownloading(false); }
  };

  return <div className="travel-app shared-page">
    <header className="shared-header"><a className="brand" href="/">AI 旅行助手</a><Tag color="blue">只读分享</Tag></header>
    <main className="shared-main">
      {loading && <section className="shared-state" role="status">正在读取分享行程…</section>}
      {error && <section className="shared-state"><h1>暂时无法查看行程</h1><Alert type="error" showIcon title={error} /><Button onClick={() => setAttempt((value) => value + 1)}>重新加载</Button><a href="/">返回行程助手</a></section>}
      {data && <>
        <section className="shared-overview">
          <h1>{data.title}</h1>
          <p>{data.itinerary.city} · {data.itinerary.start_date} 至 {data.itinerary.end_date} · {data.itinerary.days.length} 天</p>
          <p>分享于 {localTime(data.created_at)}，有效至 {localTime(data.expires_at)}。这是创建链接时的快照，原行程的后续修改不会影响此页。</p>
          <p>地点和路线来自高德工具查询；实际开放时间、票价和路况请在出发前确认。</p>
          <Button type="primary" icon={<DownloadOutlined />} onClick={() => { void download(); }} loading={downloading}>导出这份快照文本</Button>
          {exportError && <Alert type="error" showIcon title={exportError} />}
        </section>
        {data.itinerary.days.map((day) => {
          const names = new Map(day.items.map((item) => [item.id, item.title]));
          const routes = data.itinerary.routes.filter((route) => names.has(route.from_activity_id) && names.has(route.to_activity_id));
          return <section className="shared-day" key={day.day}>
            <div className="shared-day-heading"><span>第 {day.day} 天</span><h2>{day.theme}</h2><p>{day.date} {day.weekday} · {day.summary}</p></div>
            <ol className="shared-activities">
              {day.items.map((item) => <li key={item.id}>
                <time>{item.time}</time><div><h3>{item.title} <Tag>{item.type}</Tag></h3>
                  <p>{item.duration} · {item.note}</p>
                  <p>地址：{item.place?.address || '暂无地址'}</p>
                  {item.place?.business_hours && <p>开放时间：{item.place.business_hours}</p>}
                  {(item.transport || item.cost) && <p>{[item.transport, item.cost].filter(Boolean).join(' · ')}</p>}
                </div>
              </li>)}
            </ol>
            {routes.length > 0 && <div className="shared-routes"><h3>当天路线</h3>{routes.map((route, index) => <div key={index}>
              <p><strong>{names.get(route.from_activity_id)} → {names.get(route.to_activity_id)}</strong> · 驾车 {route.distance_m} 米 / 约 {Math.ceil(route.duration_s / 60)} 分钟</p>
              {route.steps.map((step, stepIndex) => step.instruction && <p key={stepIndex}>{step.instruction}</p>)}
            </div>)}</div>}
          </section>;
        })}
      </>}
    </main>
  </div>;
}
