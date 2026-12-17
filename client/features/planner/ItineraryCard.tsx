import { Tag } from 'antd';
import { EnvironmentOutlined, RightOutlined } from '@ant-design/icons';
import type { ItineraryItem } from '../../types';

function itemIcon(type: ItineraryItem['type']) {
  if (type === '餐饮') return '☕';
  if (type === '交通') return '↔';
  if (type === '休息') return '☾';
  return '♧';
}

export default function ItineraryCard({ item, selected, locked, change, editable = false, canMoveToNextDay = false, onSelect, onReplace, onRemove, onMoveToNextDay }: {
  item: ItineraryItem;
  selected: boolean;
  locked?: boolean;
  change?: 'added';
  editable?: boolean;
  canMoveToNextDay?: boolean;
  onSelect: () => void;
  onReplace?: () => void;
  onRemove?: () => void;
  onMoveToNextDay?: () => void;
}) {
  return (
    <article className={`itinerary-card ${selected ? 'is-selected' : ''} ${change ? `is-${change}` : ''}`}>
      <button className="itinerary-card-main" type="button" onClick={onSelect}>
        <span className={`itinerary-icon itinerary-icon-${item.type}`}>{itemIcon(item.type)}</span>
        <span className="itinerary-content">
          <span className="itinerary-title-row"><strong>{item.title}</strong><Tag>{item.type}</Tag>{change === 'added' && <Tag color="green">本次新增</Tag>}{locked && <Tag color="gold">已锁定</Tag>}</span>
          <span className="itinerary-meta">{item.duration} · {item.note}</span>
          {item.opening_conflict && <span className="itinerary-meta"><Tag color="orange">营业时间待确认</Tag> {item.opening_note}</span>}
          <span className="itinerary-details">
            {item.transport && <span><EnvironmentOutlined /> {item.transport}</span>}
            {item.estimated_cost_yuan !== undefined && item.estimated_cost_yuan !== null && <span>预计 ¥{item.estimated_cost_yuan}</span>}
            {item.cost && <span>{item.cost}</span>}
          </span>
        </span>
        <RightOutlined className="itinerary-arrow" />
      </button>
      {editable && <div className="item-quick-actions" aria-label={`${item.title} 快捷操作`}>
        <button type="button" onClick={onReplace}>替换</button>
        {canMoveToNextDay && <button type="button" onClick={onMoveToNextDay}>移到明天</button>}
        <button type="button" className="is-danger" onClick={onRemove}>删除</button>
      </div>}
    </article>
  );
}
