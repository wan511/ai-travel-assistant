import { Checkbox, Tag } from 'antd';
import { useMemo, useState } from 'react';
import type { GeneratedItinerary, PreTripCheck } from '../../types';

const factorLabels: Record<string, string> = {
  constraints: '约束', route: '路线', opening_hours: '营业时间', budget: '预算',
  weather: '天气', preference: '偏好', data: '数据',
};

const checkLabels: Record<PreTripCheck['category'], string> = {
  reservation: '预约', tickets: '门票', documents: '证件', transport: '交通',
  weather: '天气', opening_hours: '营业', payment: '支付',
};

function timeLabel(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false });
}

export default function PlanningInsights({ itinerary }: { itinerary: GeneratedItinerary }) {
  const checkKey = useMemo(() => `${itinerary.city}-${itinerary.start_date}-${itinerary.end_date}-${itinerary.estimated_cost_yuan}`, [itinerary]);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const summary = itinerary.change_summary;

  return (
    <section className="planning-insights" aria-label="规划依据、修改差异与出行前检查">
      <div className="insight-section">
        <div className="insight-heading"><strong>为什么这样排</strong><span>只展示可核实的规则与数据影响</span></div>
        <div className="explanation-list">
          {itinerary.explanations.map((explanation, index) => (
            <div className="explanation-item" key={`${explanation.factor}-${index}`}>
              <Tag>{factorLabels[explanation.factor]}</Tag><span>{explanation.effect}</span>
            </div>
          ))}
        </div>
      </div>

      {summary && <div className="insight-section change-summary">
        <div className="insight-heading"><strong>本次修改差异</strong><span>与上一版行程比较</span></div>
        <div className="change-metrics">
          <span>新增：{summary.added_places.join('、') || '无'}</span>
          <span>移除：{summary.removed_places.join('、') || '无'}</span>
          {summary.walking_distance_change_m !== null && <span>步行变化：{summary.walking_distance_change_m >= 0 ? '+' : ''}{summary.walking_distance_change_m} 米</span>}
          {summary.estimated_cost_change_yuan !== null && <span>预算变化：¥{summary.estimated_cost_change_yuan >= 0 ? '+' : ''}{summary.estimated_cost_change_yuan}</span>}
        </div>
        {summary.affected_locked_places.length > 0 && <Tag color="orange">受影响的锁定地点：{summary.affected_locked_places.join('、')}</Tag>}
        {summary.notes.map((note) => <small key={note}>{note}</small>)}
      </div>}

      <div className="insight-section pretrip-checklist">
        <div className="insight-heading"><strong>出行前检查</strong><span>勾选仅保存在当前页面</span></div>
        <div className="check-list">
          {itinerary.pre_trip_checks.map((check, index) => {
            const id = `${checkKey}-${index}`;
            return <Checkbox key={id} checked={checked.has(id)} onChange={(event) => {
              setChecked((current) => {
                const next = new Set(current);
                if (event.target.checked) next.add(id); else next.delete(id);
                return next;
              });
            }}>
              <b>{checkLabels[check.category]}</b><span>{check.text}</span>
            </Checkbox>;
          })}
        </div>
      </div>

      <div className="data-sources" aria-label="数据来源与获取时间">
        {itinerary.data_sources.map((source) => <div key={source.name} className={source.status}>
          <b>{source.name}</b><span>{source.status === 'verified' ? '已核实' : source.status === 'partial' ? '部分可用' : '待确认'} · {timeLabel(source.retrieved_at)}</span><small>{source.note}</small>
        </div>)}
      </div>
    </section>
  );
}
