import { FilePdfOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { memo, useMemo } from 'react';

import { MarkdownMessage } from '../../MarkdownMessage';
import type { AdditionalInfo, ChatMessage, ClauseSource } from '../../types';
import { sourceReferenceLabel } from './ClauseSourceDrawer';
import { PolicyInfoPanel, ProductInfoPanel } from './PlanInterruptCard';
import { escapeRegExp } from './types';
import type { ApplyProductTarget, ProductPlanStatus } from './types';

interface ChatMessageItemProps {
  message: ChatMessage;
  statusText?: string;
  planItemStatuses: Record<string, ProductPlanStatus>;
  onApplyProduct: (target: ApplyProductTarget) => void;
  onSourceClick: (source: ClauseSource, answerContent: string) => void;
}

export const ChatMessageItem = memo(function ChatMessageItem({
  message,
  statusText,
  planItemStatuses,
  onApplyProduct,
  onSourceClick,
}: ChatMessageItemProps) {
  const sources = useMemo(
    () => extractClauseSources(message.additionalInfo),
    [message.additionalInfo],
  );
  const sourceRefs = useMemo(
    () => buildSourceRefs(message.content, sources),
    [message.content, sources],
  );
  const sourceById = useMemo(
    () => new Map(sources.map((source) => [source.source_id, source])),
    [sources],
  );

  return (
    <div className={`chat-message chat-message--${message.role}`}>
      {message.role === 'assistant' ? (
        <span className="chat-avatar" aria-hidden="true">
          <SafetyCertificateOutlined />
        </span>
      ) : null}
      <div className="chat-bubble">
        {message.content ? (
          <>
            <MarkdownMessage
              content={message.content}
              sourceRefs={sourceRefs.map((item) => ({
                sourceId: item.source.source_id,
                number: item.number,
              }))}
              onSourceClick={(sourceId) => {
                const source = sourceById.get(sourceId);
                if (source) onSourceClick(source, message.content);
              }}
            />
            {sourceRefs.length ? (
              <div className="source-list">
                <strong>引用来源</strong>
                {sourceRefs.map((item) => (
                  <button
                    key={item.source.source_id}
                    type="button"
                    onClick={() => onSourceClick(item.source, message.content)}
                  >
                    <span>[{item.number}]</span>
                    <FilePdfOutlined />
                    <span>{sourceReferenceLabel(item.source)}</span>
                  </button>
                ))}
              </div>
            ) : null}
            <ProductInfoPanel
              info={message.additionalInfo}
              onApplyProduct={onApplyProduct}
              planItemStatuses={planItemStatuses}
            />
            <PolicyInfoPanel info={message.additionalInfo} />
          </>
        ) : (
          <span className="typing-indicator" aria-live="polite">
            <span className="typing-dots" aria-hidden="true">
              <span />
              <span />
              <span />
            </span>
            {statusText || '正在检索条款并整理回复...'}
          </span>
        )}
      </div>
    </div>
  );
});

function extractClauseSources(info: AdditionalInfo[] | undefined): ClauseSource[] {
  return (info ?? [])
    .filter(
      (item): item is Extract<AdditionalInfo, { type: 'clause_sources' }> =>
        item.type === 'clause_sources',
    )
    .flatMap((item) => item.sources);
}

function buildSourceRefs(content: string, sources: ClauseSource[]) {
  const uniqueSources: ClauseSource[] = [];
  const seen = new Set<string>();
  for (const source of sources) {
    if (!seen.has(source.source_id)) {
      seen.add(source.source_id);
      uniqueSources.push(source);
    }
  }
  const matched = uniqueSources
    .map((source) => {
      const index = findSourceIndex(content, source.source_id);
      return index >= 0 ? { source, index } : null;
    })
    .filter((item): item is { source: ClauseSource; index: number } => item !== null)
    .sort((left, right) => left.index - right.index);

  const matchedIds = new Set(matched.map((item) => item.source.source_id));
  const unmatched = uniqueSources
    .filter((source) => !matchedIds.has(source.source_id))
    .map((source) => ({ source, index: Number.MAX_SAFE_INTEGER }));

  return [...matched, ...unmatched].map((item, index) => ({
    ...item,
    number: index + 1,
  }));
}

function findSourceIndex(content: string, sourceId: string): number {
  const pattern = new RegExp(`\\[?${escapeRegExp(sourceId)}\\]?`);
  return content.search(pattern);
}
