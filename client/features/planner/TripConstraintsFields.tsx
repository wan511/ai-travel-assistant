import { Checkbox, Form, Input, InputNumber, Select } from 'antd';

export default function TripConstraintsFields() {
  return (
    <details className="advanced-constraints">
      <summary>高级出行约束</summary>
      <p>这些条件会作为规则参与排程；必去、绝不去和锁定地点不会交给模型猜测。</p>
      <div className="constraint-fields">
        <Form.Item label="方案风格" name="plan_style">
          <Select options={[
            { value: 'classic', label: '经典版' }, { value: 'budget', label: '省钱版' },
            { value: 'relaxed', label: '轻松版' }, { value: 'family', label: '亲子版' },
            { value: 'food', label: '美食版' }, { value: 'rainy', label: '雨天版' },
          ]} />
        </Form.Item>
        <Form.Item label="出发地 / 集合点" name={['constraints', 'origin']}>
          <Input maxLength={160} placeholder="如：上海虹桥站" />
        </Form.Item>
        <Form.Item label="酒店 / 住宿" name={['constraints', 'accommodation']}>
          <Input maxLength={160} placeholder="如：人民广场附近酒店" />
        </Form.Item>
        <Form.Item label="返程交通" name={['constraints', 'return_transport']}>
          <Input maxLength={160} placeholder="如：虹桥站 18:00 高铁" />
        </Form.Item>
        <Form.Item label="每日强度" name={['constraints', 'daily_intensity']}>
          <Select options={[
            { value: 'relaxed', label: '轻松：少量地点、留出余量' },
            { value: 'standard', label: '标准' },
            { value: 'full', label: '充实：适量增加地点' },
          ]} />
        </Form.Item>
        <Form.Item label="成人" name={['constraints', 'adults']}>
          <InputNumber min={1} max={20} precision={0} />
        </Form.Item>
        <Form.Item label="长者" name={['constraints', 'seniors']}>
          <InputNumber min={0} max={20} precision={0} />
        </Form.Item>
        <Form.Item label="儿童" name={['constraints', 'children']}>
          <InputNumber min={0} max={20} precision={0} />
        </Form.Item>
      </div>
      <div className="constraint-fields constraint-tags">
        <Form.Item label="必去地点" name={['constraints', 'must_visit']}>
          <Select mode="tags" maxCount={6} tokenSeparators={[',', '，']} placeholder="输入地点后回车" />
        </Form.Item>
        <Form.Item label="绝不去地点" name={['constraints', 'avoid_places']}>
          <Select mode="tags" maxCount={6} tokenSeparators={[',', '，']} placeholder="输入地点后回车" />
        </Form.Item>
        <Form.Item label="饮食要求" name={['constraints', 'dietary_requirements']}>
          <Select mode="tags" maxCount={6} tokenSeparators={[',', '，']} placeholder="如：素食、清真、无辣" />
        </Form.Item>
      </div>
      <div className="constraint-toggles">
        <Form.Item name={['constraints', 'accessible']} valuePropName="checked"><Checkbox>无障碍优先</Checkbox></Form.Item>
        <Form.Item name={['constraints', 'reduced_walking']} valuePropName="checked"><Checkbox>尽量少走路</Checkbox></Form.Item>
        <Form.Item name={['constraints', 'lunch_break']} valuePropName="checked"><Checkbox>安排午间休息</Checkbox></Form.Item>
        <Form.Item name={['constraints', 'rainy_day_backup']} valuePropName="checked"><Checkbox>保留雨天备选提醒</Checkbox></Form.Item>
      </div>
    </details>
  );
}
