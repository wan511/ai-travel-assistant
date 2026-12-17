import { useEffect, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Segmented } from 'antd';
import type { AuthSession } from './types';

export default function AuthPanel({ user, openRequest = 0, onAuthenticated, onLogout }: {
  user: AuthSession | null;
  openRequest?: number;
  onAuthenticated: (session: AuthSession) => void;
  onLogout: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [form] = Form.useForm<{ email: string; password: string }>();

  useEffect(() => {
    if (openRequest > 0 && !user) {
      setMode('login');
      setError('');
      setOpen(true);
    }
  }, [openRequest, user]);

  const submit = async (values: { email: string; password: string }) => {
    setBusy(true);
    setError('');
    try {
      const response = await fetch(`/api/auth/${mode}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
        body: JSON.stringify(values),
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok || !payload || typeof payload !== 'object' || !('data' in payload)) {
        const text = payload && typeof payload === 'object' && 'message' in payload ? String(payload.message) : '登录未完成，请重试。';
        throw new Error(text);
      }
      onAuthenticated((payload as { data: AuthSession }).data);
      form.resetFields();
      setOpen(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '登录未完成，请重试。');
    } finally {
      setBusy(false);
    }
  };

  const exportAccount = async () => {
    setBusy(true);
    setError('');
    try {
      const response = await fetch('/api/account/export', { credentials: 'same-origin' });
      if (!response.ok) throw new Error('数据导出暂时不可用，请稍后重试。');
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'city-travel-account-export.json';
      link.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '数据导出未完成，请稍后重试。');
    } finally {
      setBusy(false);
    }
  };

  const deleteAccount = async () => {
    if (!window.confirm('删除账号会永久清除所有已保存的行程、分享和偏好，且无法恢复。确定继续吗？')) return;
    setBusy(true);
    setError('');
    try {
      const response = await fetch('/api/account', { method: 'DELETE', credentials: 'same-origin' });
      if (!response.ok) throw new Error('账号删除暂时不可用，请稍后重试。');
      onLogout();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '账号删除未完成，请稍后重试。');
    } finally {
      setBusy(false);
    }
  };

  if (user) {
    return <div className="auth-status">
      <span title={user.email}>已登录</span>
      <Button type="text" disabled={busy} onClick={() => void exportAccount()}>导出数据</Button>
      <Button type="text" danger disabled={busy} onClick={() => void deleteAccount()}>删除账号</Button>
      <Button type="text" disabled={busy} onClick={onLogout}>退出</Button>
      {error && <Alert type="error" showIcon title={error} />}
    </div>;
  }

  return <>
    <Button onClick={() => setOpen(true)}>登录 / 注册</Button>
    <Modal title="登录后生成并保存你的行程" open={open} onCancel={() => !busy && setOpen(false)} footer={null} destroyOnHidden>
      <Segmented block value={mode} onChange={(value) => setMode(value as 'login' | 'register')} options={[
        { label: '登录', value: 'login' }, { label: '注册', value: 'register' },
      ]} />
      <p className="auth-help">登录后才能生成和保存真实行程；浏览器只保存 HttpOnly 登录会话，密码仅以加盐哈希形式保存在服务端。</p>
      <Form form={form} layout="vertical" requiredMark={false} onFinish={submit} style={{ marginTop: 16 }}>
        <Form.Item name="email" label="邮箱" rules={[{ required: true, type: 'email', message: '请输入有效邮箱' }]}><Input autoComplete="email" /></Form.Item>
        <Form.Item name="password" label="密码" rules={[{ required: true, min: 8, message: '密码至少 8 个字符' }]}><Input.Password autoComplete={mode === 'login' ? 'current-password' : 'new-password'} /></Form.Item>
        {error && <Alert type="error" showIcon title={error} />}
        <Button style={{ marginTop: 16 }} type="primary" htmlType="submit" loading={busy} block>{mode === 'login' ? '登录' : '创建账号并登录'}</Button>
      </Form>
    </Modal>
  </>;
}
