import {
  DeleteOutlined,
  EditOutlined,
  MessageOutlined,
  PlusOutlined,
} from '@ant-design/icons';
import { Button, Empty, Popconfirm, Spin } from 'antd';

import type { ChatThread } from '../../types';
import { formatThreadTime } from './types';

interface ThreadSidebarProps {
  threads: ChatThread[];
  activeThreadId: string | null;
  loading: boolean;
  variant?: 'desktop' | 'drawer';
  onCreate: () => void;
  onSelect: (threadId: string) => void;
  onRenameRequest: (thread: ChatThread) => void;
  onDelete: (threadId: string) => void;
}

export function ThreadSidebar({
  threads,
  activeThreadId,
  loading,
  variant = 'desktop',
  onCreate,
  onSelect,
  onRenameRequest,
  onDelete,
}: ThreadSidebarProps) {
  return (
    <div className={`thread-panel thread-panel--${variant}`}>
      <Button block type="primary" icon={<PlusOutlined />} onClick={onCreate}>
        新建咨询
      </Button>
      <div className="thread-panel__heading">历史会话</div>
      <div className="thread-list" role="list" aria-label="历史会话列表">
        {loading ? (
          <div className="thread-list__loading">
            <Spin />
          </div>
        ) : null}
        {!loading && threads.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无会话记录" />
        ) : null}
        {threads.map((thread) => (
          <div
            className={thread.id === activeThreadId ? 'thread-item is-active' : 'thread-item'}
            key={thread.id}
            role="listitem"
          >
            <button
              className="thread-item__main"
              type="button"
              aria-current={thread.id === activeThreadId ? 'true' : undefined}
              onClick={() => onSelect(thread.id)}
            >
              <MessageOutlined />
              <span className="thread-text">
                <strong title={thread.title}>{thread.title}</strong>
                <small>{formatThreadTime(thread.created_at)}</small>
              </span>
            </button>
            <div className="thread-actions">
              <Button
                type="text"
                size="small"
                aria-label={`重命名会话 ${thread.title}`}
                icon={<EditOutlined />}
                onClick={() => onRenameRequest(thread)}
              />
              <Popconfirm
                title="删除会话"
                description="删除后会同时清理该会话的历史消息。"
                okText="删除"
                cancelText="取消"
                onConfirm={() => onDelete(thread.id)}
              >
                <Button
                  type="text"
                  danger
                  size="small"
                  aria-label={`删除会话 ${thread.title}`}
                  icon={<DeleteOutlined />}
                />
              </Popconfirm>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
