import { Alert, Button, Input, Tag } from 'antd';
import { MessageOutlined, RobotOutlined, SendOutlined } from '@ant-design/icons';
import type { ChatMessage } from '../../types';

export default function ChatPanel({
  messages, error, streaming, activity, agentTrail, messageText, onMessageTextChange, onSend, onRetry, onLoadExample,
}: {
  messages: ChatMessage[];
  error: string;
  streaming: boolean;
  activity: string;
  agentTrail: string[];
  messageText: string;
  onMessageTextChange: (value: string) => void;
  onSend: () => void;
  onRetry: () => void;
  onLoadExample: () => void;
}) {
  return <section className="chat-panel" aria-labelledby="chat-heading">
    <div className="workspace-heading"><div><h2 id="chat-heading"><RobotOutlined /> 旅行与使用助手 <Tag color="purple">{streaming ? '正在回复' : 'Kimi 对话'}</Tag></h2><p>可咨询使用方法、功能、订票步骤；明确指令可生成、保存、撤销、定位或搜索。涉及付款和购票只提供指导。</p></div></div>
    <div className="chat-shortcuts" aria-label="常用聊天示例">
      <Button size="small" type="text" onClick={() => onMessageTextChange('这个项目怎么使用？')}>如何使用</Button>
      <Button size="small" type="text" onClick={() => onMessageTextChange('帮我订票')}>订票帮助</Button>
      <Button size="small" type="text" onClick={() => onMessageTextChange('生成行程')}>生成当前行程</Button>
      <Button size="small" type="text" onClick={() => onMessageTextChange('保存行程')}>保存草稿</Button>
    </div>
    {agentTrail.length > 0 && <div className="agent-route-trace" aria-label="本次多智能体协作轨迹">
      <span>本次协作</span>{agentTrail.map((item) => <Tag key={item} color={item.startsWith('MCP') ? 'cyan' : 'geekblue'}>{item}</Tag>)}
    </div>}
    {activity && <div className="chat-activity" role="status"><span className={streaming ? 'is-working' : ''} />{activity}</div>}
    <div className="chat-list" aria-live="polite">
      {messages.map((message) => <article key={message.id} className={`chat-message ${message.role}`}>
        {message.role === 'assistant' && <span className="avatar"><RobotOutlined /></span>}
        <div><p>{message.text || (message.isStreaming ? '正在更新行程…' : '暂时无法生成回复。')}</p><small>{message.time}{message.isExample ? ' · 示例' : message.isStreaming ? ' · 正在更新' : message.isFailed ? ' · 未完成' : message.role === 'assistant' ? ' · 行程流程' : ' · 本地输入'}</small></div>
      </article>)}
    </div>
    {error && <div className="chat-recovery"><Alert className="chat-error" type="error" showIcon title={error} /><div><Button size="small" type="primary" onClick={onRetry} disabled={streaming}>重试刚才的问题</Button><Button size="small" onClick={onLoadExample} disabled={streaming}>使用示例行程</Button></div></div>}
    <div className="chat-input"><Input value={messageText} maxLength={500} onChange={(event) => onMessageTextChange(event.target.value)} onPressEnter={onSend} disabled={streaming} placeholder="例如：如何使用？帮我订票；生成行程；搜索外滩" prefix={<MessageOutlined />} aria-label="输入旅行问题或页面操作指令" /><Button type="primary" shape="circle" icon={<SendOutlined />} onClick={onSend} disabled={!messageText.trim() || streaming} loading={streaming} aria-label="发送消息" /></div>
  </section>;
}
