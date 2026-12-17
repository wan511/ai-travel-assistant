import { Button, Tag } from 'antd';
import type { GeneratedItinerary } from '../../types';

const labels: Record<GeneratedItinerary['plan_style'], string> = {
  classic: '经典版', budget: '省钱版', relaxed: '轻松版', family: '亲子版', food: '美食版', rainy: '雨天版',
};

function routeDistance(itinerary: GeneratedItinerary) {
  return itinerary.map.routes.reduce((total, route) => total + route.distance_m, 0);
}

export default function PlanVariantComparison({ variants, activeStyle, onSelect }: {
  variants: GeneratedItinerary[];
  activeStyle: GeneratedItinerary['plan_style'];
  onSelect: (itinerary: GeneratedItinerary) => void;
}) {
  if (variants.length < 2) return null;
  return <section className="plan-variant-comparison" aria-label="多方案对比">
    <div className="variant-heading"><strong>多方案对比</strong><span>每一版均使用独立的地图查询与排程结果</span></div>
    <div className="variant-cards">
      {variants.map((itinerary) => <article key={itinerary.plan_style} className={itinerary.plan_style === activeStyle ? 'is-active' : ''}>
        <div><strong>{labels[itinerary.plan_style]}</strong><Tag color={itinerary.budget_status === 'over_budget' ? 'red' : itinerary.budget_status === 'within_budget' ? 'green' : 'gold'}>{itinerary.budget_status === 'within_budget' ? '预算内' : itinerary.budget_status === 'over_budget' ? '超预算' : '待确认'}</Tag></div>
        <span>估算 ¥{itinerary.estimated_cost_yuan.toLocaleString('zh-CN')} · 转场 {routeDistance(itinerary).toLocaleString('zh-CN')} 米</span>
        <small>{itinerary.days.reduce((total, day) => total + day.items.length, 0)} 个活动 · {itinerary.warnings.length ? `${itinerary.warnings.length} 项提醒` : '无额外提醒'}</small>
        <Button size="small" type={itinerary.plan_style === activeStyle ? 'primary' : 'default'} onClick={() => onSelect(itinerary)}>{itinerary.plan_style === activeStyle ? '当前方案' : '查看此方案'}</Button>
      </article>)}
    </div>
  </section>;
}
