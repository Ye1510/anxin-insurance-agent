import { SendOutlined, StopOutlined } from '@ant-design/icons';
import { Button, Input } from 'antd';

interface ChatComposerProps {
  value: string;
  sending: boolean;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
}

export function ChatComposer({ value, sending, onChange, onSend, onStop }: ChatComposerProps) {
  return (
    <div className="chat-composer-wrap">
      <div className="chat-composer-inner">
        <div className="chat-composer">
          <Input.TextArea
            value={value}
            autoSize={{ minRows: 1, maxRows: 5 }}
            aria-label="咨询输入框"
            placeholder="提问保险条款细节，或描述年龄、医保、预算获取配置建议..."
            disabled={sending}
            onChange={(event) => onChange(event.target.value)}
            onPressEnter={(event) => {
              if (!event.shiftKey) {
                event.preventDefault();
                if (!sending) onSend();
              }
            }}
          />
          {sending ? (
            <Button
              danger
              type="primary"
              icon={<StopOutlined />}
              aria-label="停止生成"
              onClick={onStop}
            >
              停止
            </Button>
          ) : (
            <Button
              type="primary"
              icon={<SendOutlined />}
              disabled={!value.trim()}
              aria-label="发送消息"
              onClick={onSend}
            >
              发送
            </Button>
          )}
        </div>
        <div className="chat-composer__hint">
          <span>Enter 发送 · Shift + Enter 换行</span>
          <span>回答基于已入库条款检索，具体责任以保险合同为准</span>
        </div>
      </div>
    </div>
  );
}
