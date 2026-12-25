import type { ClauseSource } from '../../types';

export interface ApplyProductTarget {
  productId: string;
  planId: string;
  itemId: string;
}

export type ProductPlanStatus = 'uninsured' | 'applying' | 'insured';

export interface SelectedSource {
  source: ClauseSource;
  answerContent: string;
}

export interface StarterPrompt {
  tag: string;
  question: string;
}

export const PRODUCT_STATUS_LABELS: Record<ProductPlanStatus, string> = {
  uninsured: '未投保',
  applying: '投保中',
  insured: '已投保',
};

export const STARTER_PROMPTS: StarterPrompt[] = [
  {
    tag: '重疾险 · 条款核验',
    question: '达尔文12号重大疾病保险的等待期是多久？等待期内出险怎么处理？',
  },
  {
    tag: '百万医疗 · 免赔比例',
    question: '众安尊享e生百万医疗险2026版的免赔额和报销比例是怎么规定的？',
  },
  {
    tag: '方案规划 · 家庭配置',
    question: '30岁有医保，预算每年3000元，想配医疗险和重疾险怎么选？',
  },
  {
    tag: '意外险 · 责任边界',
    question: '太平洋小蜜蜂6号综合意外险包含猝死保障吗？有什么限制条件？',
  },
];

export function textOf(value: unknown): string {
  if (value === null || value === undefined) return '';
  return typeof value === 'string' ? value : String(value);
}

export function hasOwn(record: Record<string, unknown>, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(record, key);
}

export function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function productPlanStatus(value: unknown): ProductPlanStatus | null {
  const status = textOf(value).toLowerCase();
  if (status === 'uninsured' || status === 'applying' || status === 'insured') return status;
  return null;
}

export function productIdOf(record: Record<string, unknown>): string | null {
  const productId = textOf(record.product_id).trim();
  return productId || null;
}

export function planIdOf(plan: unknown): string | null {
  if (!plan || typeof plan !== 'object') return null;
  const planId = textOf((plan as Record<string, unknown>).id).trim();
  return planId || null;
}

export function extractPlanItems(plan: unknown): Array<Record<string, unknown>> {
  if (!plan || typeof plan !== 'object') return [];
  const record = plan as Record<string, unknown>;
  const rawItems = record.items ?? record.plan_items ?? record.products;
  return Array.isArray(rawItems)
    ? rawItems.filter((item): item is Record<string, unknown> =>
        Boolean(item) && typeof item === 'object',
      )
    : [];
}

export function formatThreadTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (num: number) => String(num).padStart(2, '0');
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
