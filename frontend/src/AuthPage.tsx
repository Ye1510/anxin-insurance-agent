import { ArrowLeftOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { Button } from 'antd';

import { AuthForm } from './AuthModal';
import type { AuthMode } from './AuthModal';
import type { AuthSession } from './types';

interface AuthPageProps {
  mode: AuthMode;
  onModeChange: (mode: AuthMode) => void;
  onSuccess: (session: AuthSession) => void;
  onBack: () => void;
}

export function AuthPage({ mode, onModeChange, onSuccess, onBack }: AuthPageProps) {
  return (
    <div className="auth-page">
      <header className="auth-page__nav">
        <a className="brand" href="/" aria-label="安心保首页">
          <span className="brand__mark" aria-hidden="true">
            <SafetyCertificateOutlined />
          </span>
          <span className="brand__text">
            <strong>安心保</strong>
            <small>智能保险商城与顾问</small>
          </span>
        </a>
        <Button type="text" icon={<ArrowLeftOutlined />} onClick={onBack}>
          返回商城
        </Button>
      </header>
      <main className="auth-page__main">
        <div className="auth-card">
          <AuthForm mode={mode} onModeChange={onModeChange} onSuccess={onSuccess} />
        </div>
      </main>
    </div>
  );
}
