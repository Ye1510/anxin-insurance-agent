import {
  ArrowLeftOutlined,
  CustomerServiceOutlined,
  MenuOutlined,
  SafetyCertificateOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { Alert, Button, Drawer, Input, Modal, Spin } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';

import { attachInfoToLastAssistantMessage, normalizeAdditionalInfo } from './additionalInfo';
import {
  ApiError,
  createChatThread,
  deleteChatThread,
  getChatHistory,
  listChatThreads,
  renameChatThread,
  streamChat,
} from './api';
import { ChatComposer } from './components/advisor/ChatComposer';
import { ChatMessageItem } from './components/advisor/ChatMessageItem';
import { ClauseSourceDetail } from './components/advisor/ClauseSourceDrawer';
import { PlanInterruptCard } from './components/advisor/PlanInterruptCard';
import { ThreadSidebar } from './components/advisor/ThreadSidebar';
import { STARTER_PROMPTS } from './components/advisor/types';
import type {
  ApplyProductTarget,
  ProductPlanStatus,
  SelectedSource,
} from './components/advisor/types';
import type { AuthSession, ChatMessage, ChatThread, ClauseSource, PlanInterrupt } from './types';

interface AdvisorPageProps {
  session: AuthSession;
  onBack: () => void;
  onSessionExpired: () => void;
  onApplyProduct: (target: ApplyProductTarget) => void;
}

const EMPTY_STATUSES: Record<string, ProductPlanStatus> = {};

export function AdvisorPage({
  session,
  onBack,
  onSessionExpired,
  onApplyProduct,
}: AdvisorPageProps) {
  const [threads, setThreads] = useState<ChatThread[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [loadingThreads, setLoadingThreads] = useState(true);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [sending, setSending] = useState(false);
  const [statusText, setStatusText] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [pendingInterrupt, setPendingInterrupt] = useState<PlanInterrupt | null>(null);
  const [renamingThread, setRenamingThread] = useState<ChatThread | null>(null);
  const [renameTitle, setRenameTitle] = useState('');
  const [rejectReasonOpen, setRejectReasonOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState('');
  const [selectedSource, setSelectedSource] = useState<SelectedSource | null>(null);
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);

  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const isNearBottomRef = useRef(true);
  const abortControllerRef = useRef<AbortController | null>(null);

  const userId = session.user.id;

  // Prefill question when navigated from product detail modal (/advisor?q=...)
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const prefill = params.get('q')?.trim();
    if (prefill) {
      setInput(prefill);
      params.delete('q');
      const nextSearch = params.toString();
      window.history.replaceState(
        {},
        '',
        `${window.location.pathname}${nextSearch ? `?${nextSearch}` : ''}`,
      );
    }
  }, []);

  // Abort any active stream on unmount
  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  const loadMessages = useCallback(
    async (threadId: string) => {
      setLoadingMessages(true);
      setError(null);
      try {
        const history = await getChatHistory(threadId);
        setMessages(normalizeHistoryMessages(history.messages));
        setPendingInterrupt(history.interrupt);
        isNearBottomRef.current = true;
      } catch (reason) {
        if (isUnauthorized(reason)) {
          onSessionExpired();
          return;
        }
        setError(reason instanceof Error ? reason.message : '会话历史加载失败');
      } finally {
        setLoadingMessages(false);
      }
    },
    [onSessionExpired],
  );

  const openThread = useCallback(
    async (threadId: string) => {
      abortControllerRef.current?.abort();
      setSending(false);
      setActiveThreadId(threadId);
      setMobileDrawerOpen(false);
      await loadMessages(threadId);
    },
    [loadMessages],
  );

  const createThread = useCallback(async () => {
    const thread = await createChatThread();
    setThreads((current) => [thread, ...current]);
    setActiveThreadId(thread.id);
    setMessages([]);
    setPendingInterrupt(null);
    return thread;
  }, []);

  async function startNewThread() {
    abortControllerRef.current?.abort();
    setSending(false);
    setError(null);
    setMobileDrawerOpen(false);
    try {
      await createThread();
    } catch (reason) {
      if (isUnauthorized(reason)) {
        onSessionExpired();
        return;
      }
      setError(reason instanceof Error ? reason.message : '新建会话失败');
    }
  }

  async function renameThread() {
    if (!renamingThread) return;
    const title = renameTitle.trim();
    if (!title) return;
    setError(null);
    try {
      const updated = await renameChatThread(renamingThread.id, title);
      setThreads((current) =>
        current.map((thread) => (thread.id === updated.id ? updated : thread)),
      );
      setRenamingThread(null);
      setRenameTitle('');
    } catch (reason) {
      if (isUnauthorized(reason)) {
        onSessionExpired();
        return;
      }
      setError(reason instanceof Error ? reason.message : '重命名会话失败');
    }
  }

  async function deleteThread(threadId: string) {
    setError(null);
    try {
      await deleteChatThread(threadId);
      const nextThreads = threads.filter((thread) => thread.id !== threadId);
      setThreads(nextThreads);
      if (activeThreadId === threadId) {
        abortControllerRef.current?.abort();
        setSending(false);
        const nextActive = nextThreads[0];
        setActiveThreadId(nextActive?.id ?? null);
        setMessages([]);
        setPendingInterrupt(null);
        if (nextActive) await loadMessages(nextActive.id);
      }
    } catch (reason) {
      if (isUnauthorized(reason)) {
        onSessionExpired();
        return;
      }
      setError(reason instanceof Error ? reason.message : '删除会话失败');
    }
  }

  useEffect(() => {
    let ignore = false;
    async function loadThreads() {
      setLoadingThreads(true);
      setError(null);
      try {
        const loaded = await listChatThreads();
        if (ignore) return;
        if (loaded.length === 0) {
          const thread = await createChatThread();
          if (ignore) return;
          setThreads([thread]);
          setActiveThreadId(thread.id);
          setMessages([]);
          setPendingInterrupt(null);
          return;
        }
        setThreads(loaded);
        setActiveThreadId(loaded[0].id);
        await loadMessages(loaded[0].id);
      } catch (reason) {
        if (!ignore) {
          if (isUnauthorized(reason)) {
            onSessionExpired();
            return;
          }
          setError(reason instanceof Error ? reason.message : '会话加载失败');
        }
      } finally {
        if (!ignore) setLoadingThreads(false);
      }
    }
    void loadThreads();
    return () => {
      ignore = true;
    };
  }, [loadMessages, onSessionExpired, userId]);

  // Smart auto-scroll: only scroll when user is near the bottom
  useEffect(() => {
    if (isNearBottomRef.current) {
      bottomRef.current?.scrollIntoView({ behavior: sending ? 'auto' : 'smooth', block: 'end' });
    }
  }, [messages, sending]);

  function handleScroll() {
    const container = scrollContainerRef.current;
    if (!container) return;
    const distanceToBottom =
      container.scrollHeight - container.scrollTop - container.clientHeight;
    isNearBottomRef.current = distanceToBottom < 110;
  }

  const handleSourceClick = useCallback((source: ClauseSource, answerContent: string) => {
    setSelectedSource({ source, answerContent });
  }, []);

  const appendAssistantChunk = useCallback((chunk: string) => {
    setStatusText('');
    setMessages((current) => {
      const next = [...current];
      const last = next[next.length - 1];
      if (last?.role === 'assistant') {
        next[next.length - 1] = { ...last, content: last.content + chunk };
      }
      return next;
    });
  }, []);

  const appendAdditionalInfo = useCallback((raw: unknown) => {
    const info = normalizeAdditionalInfo(raw);
    setMessages((current) => attachInfoToLastAssistantMessage(current, info));
  }, []);

  const removeEmptyAssistantMessage = useCallback(() => {
    setMessages((current) => {
      const last = current[current.length - 1];
      if (last?.role === 'assistant' && last.content === '') {
        return current.slice(0, -1);
      }
      return current;
    });
  }, []);

  function stopGenerating() {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    setSending(false);
    setStatusText('');
    removeEmptyAssistantMessage();
  }

  async function sendMessage(overrideText?: string) {
    const content = (overrideText ?? input).trim();
    if (!content || sending) return;
    if (!overrideText) setInput('');
    setSending(true);
    setStatusText('');
    setError(null);
    setPendingInterrupt(null);
    isNearBottomRef.current = true;

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const threadId = activeThreadId ?? (await createThread()).id;
      const currentThread = threads.find((item) => item.id === threadId);
      const shouldAutoRename = !currentThread || currentThread.title === '保险咨询';
      const autoTitle = content.slice(0, 20);

      setMessages((current) => [
        ...current,
        { role: 'user', content },
        { role: 'assistant', content: '' },
      ]);

      if (shouldAutoRename) {
        setThreads((current) =>
          current.map((thread) =>
            thread.id === threadId ? { ...thread, title: autoTitle } : thread,
          ),
        );
        void renameChatThread(threadId, autoTitle).catch(() => {
          // Best-effort persistence; ignore rename failures during chat
        });
      }

      await streamChat(
        threadId,
        { message: content },
        {
          onMessage: appendAssistantChunk,
          onStatus: setStatusText,
          onAdditionalInfo: appendAdditionalInfo,
          onInterrupt: (interrupt) => {
            setPendingInterrupt(interrupt);
            removeEmptyAssistantMessage();
          },
        },
        controller.signal,
      );
      if (controller.signal.aborted) {
        removeEmptyAssistantMessage();
      }
    } catch (reason) {
      if (controller.signal.aborted) {
        removeEmptyAssistantMessage();
        return;
      }
      if (isUnauthorized(reason)) {
        onSessionExpired();
        return;
      }
      setError(reason instanceof Error ? reason.message : '消息发送失败');
      removeEmptyAssistantMessage();
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      setSending(false);
      setStatusText('');
    }
  }

  async function submitDecision(action: 'approve' | 'reject', reason?: string) {
    if (!activeThreadId || sending) return;
    const decision =
      action === 'approve'
        ? { action: 'approve' }
        : { action: 'reject', reject_reason: reason?.trim() || '用户未填写原因' };
    setPendingInterrupt(null);
    setSending(true);
    setError(null);
    isNearBottomRef.current = true;

    const controller = new AbortController();
    abortControllerRef.current = controller;

    setMessages((current) => [
      ...current,
      {
        role: 'user',
        content: action === 'approve' ? '确认保存保险方案' : '取消保存保险方案',
      },
      { role: 'assistant', content: '' },
    ]);
    try {
      await streamChat(
        activeThreadId,
        { decision },
        {
          onMessage: appendAssistantChunk,
          onAdditionalInfo: appendAdditionalInfo,
          onInterrupt: (interrupt) => {
            setPendingInterrupt(interrupt);
            removeEmptyAssistantMessage();
          },
        },
        controller.signal,
      );
    } catch (reason) {
      if (controller.signal.aborted) {
        removeEmptyAssistantMessage();
        return;
      }
      if (isUnauthorized(reason)) {
        onSessionExpired();
        return;
      }
      setError(reason instanceof Error ? reason.message : '操作提交失败');
      removeEmptyAssistantMessage();
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      setSending(false);
    }
  }

  const sidebarProps = {
    threads,
    activeThreadId,
    loading: loadingThreads,
    onCreate: () => void startNewThread(),
    onSelect: (threadId: string) => void openThread(threadId),
    onRenameRequest: (thread: ChatThread) => {
      setRenamingThread(thread);
      setRenameTitle(thread.title);
    },
    onDelete: (threadId: string) => void deleteThread(threadId),
  };

  return (
    <div className="advisor-page">
      <header className="advisor-header">
        <div className="advisor-header__left">
          <Button
            className="advisor-menu-btn"
            type="text"
            icon={<MenuOutlined />}
            aria-label="打开历史会话"
            onClick={() => setMobileDrawerOpen(true)}
          />
          <div className="brand">
            <span className="brand__mark" aria-hidden="true">
              <SafetyCertificateOutlined />
            </span>
            <span className="brand__text">
              <strong>安心保</strong>
              <small>AI 智能保险顾问</small>
            </span>
          </div>
        </div>
        <div className="advisor-header__right">
          <span className="user-pill">
            <UserOutlined />
            <span>{session.user.displayName || session.user.username}</span>
          </span>
          <Button icon={<ArrowLeftOutlined />} onClick={onBack}>
            返回商城
          </Button>
        </div>
      </header>

      <main className="advisor-workspace">
        <aside className="thread-panel--desktop" aria-label="会话管理">
          <ThreadSidebar {...sidebarProps} variant="desktop" />
        </aside>

        <section className="chat-panel">
          {error ? (
            <Alert
              className="chat-alert"
              type="error"
              showIcon
              closable
              message={error}
              onClose={() => setError(null)}
            />
          ) : null}

          <div
            className="chat-scroll"
            ref={scrollContainerRef}
            onScroll={handleScroll}
          >
            {loadingMessages ? (
              <div className="chat-loading">
                <Spin tip="正在加载历史对话">
                  <div className="auth-status__loading" />
                </Spin>
              </div>
            ) : messages.length === 0 ? (
              <div className="chat-empty">
                <span className="chat-empty__icon" aria-hidden="true">
                  <CustomerServiceOutlined />
                </span>
                <h1>今天想了解哪些保障？</h1>
                <p>
                  基于已入库的 12 款保险产品条款，支持等待期、免赔额、报销比例核验与家庭保障方案梳理。
                </p>
                <div className="starter-grid">
                  {STARTER_PROMPTS.map((item) => (
                    <button
                      className="starter-chip"
                      key={item.question}
                      type="button"
                      onClick={() => void sendMessage(item.question)}
                    >
                      <span className="starter-chip__tag">{item.tag}</span>
                      <span className="starter-chip__text">{item.question}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="chat-stream-inner">
                {messages.map((message, index) => (
                  <ChatMessageItem
                    key={`${message.role}-${index}`}
                    message={message}
                    statusText={
                      sending && index === messages.length - 1 && message.role === 'assistant'
                        ? statusText
                        : undefined
                    }
                    planItemStatuses={EMPTY_STATUSES}
                    onApplyProduct={onApplyProduct}
                    onSourceClick={handleSourceClick}
                  />
                ))}
                {pendingInterrupt ? (
                  <PlanInterruptCard
                    interrupt={pendingInterrupt}
                    loading={sending}
                    onApprove={() => void submitDecision('approve')}
                    onReject={() => {
                      setRejectReason('');
                      setRejectReasonOpen(true);
                    }}
                    onApplyProduct={onApplyProduct}
                    planItemStatuses={EMPTY_STATUSES}
                  />
                ) : null}
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          <ChatComposer
            value={input}
            sending={sending}
            onChange={setInput}
            onSend={() => void sendMessage()}
            onStop={stopGenerating}
          />
        </section>
      </main>

      <Drawer
        open={mobileDrawerOpen}
        title="历史会话"
        placement="left"
        width={290}
        styles={{ body: { padding: 0 } }}
        onClose={() => setMobileDrawerOpen(false)}
      >
        <ThreadSidebar {...sidebarProps} variant="drawer" />
      </Drawer>

      <Modal
        open={renamingThread !== null}
        title="重命名会话"
        okText="保存"
        cancelText="取消"
        onOk={() => void renameThread()}
        onCancel={() => {
          setRenamingThread(null);
          setRenameTitle('');
        }}
      >
        <Input
          value={renameTitle}
          maxLength={80}
          placeholder="请输入会话名称"
          onChange={(event) => setRenameTitle(event.target.value)}
          onPressEnter={() => void renameThread()}
        />
      </Modal>

      <Modal
        open={rejectReasonOpen}
        title="取消保存方案"
        okText="提交"
        cancelText="返回"
        okButtonProps={{ disabled: !rejectReason.trim() }}
        onOk={() => {
          setRejectReasonOpen(false);
          void submitDecision('reject', rejectReason);
        }}
        onCancel={() => setRejectReasonOpen(false)}
      >
        <Input.TextArea
          value={rejectReason}
          autoSize={{ minRows: 3, maxRows: 5 }}
          maxLength={200}
          showCount
          placeholder="请填写取消原因，例如：费用太高了，我想换一个预算更低的方案"
          onChange={(event) => setRejectReason(event.target.value)}
        />
      </Modal>

      <Drawer
        open={selectedSource !== null}
        title="条款引用原文"
        width={Math.min(680, window.innerWidth)}
        onClose={() => setSelectedSource(null)}
      >
        {selectedSource ? (
          <ClauseSourceDetail
            answerContent={selectedSource.answerContent}
            source={selectedSource.source}
          />
        ) : null}
      </Drawer>
    </div>
  );
}

function normalizeHistoryMessages(messages: ChatMessage[]): ChatMessage[] {
  return messages.map((message) => ({
    role: message.role,
    content: message.content,
    additionalInfo: normalizeAdditionalInfo(message.additional_info),
  }));
}

function isUnauthorized(reason: unknown): boolean {
  return reason instanceof ApiError && reason.status === 401;
}
