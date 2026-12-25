import {
  CheckCircleOutlined,
  SafetyCertificateOutlined,
  ShoppingCartOutlined,
  StopOutlined,
} from '@ant-design/icons';
import { Button } from 'antd';
import { useState } from 'react';

import { formatCategoryLabel } from '../../categoryLabels';
import type { AdditionalInfo, AdditionalPolicy, AdditionalProduct, PlanInterrupt } from '../../types';
import {
  extractPlanItems,
  hasOwn,
  planIdOf,
  PRODUCT_STATUS_LABELS,
  productIdOf,
  productPlanStatus,
  textOf,
} from './types';
import type { ApplyProductTarget, ProductPlanStatus } from './types';

interface PlanInterruptCardProps {
  interrupt: PlanInterrupt;
  loading: boolean;
  onApprove: () => void;
  onReject: () => void;
  onApplyProduct: (target: ApplyProductTarget) => void;
  planItemStatuses: Record<string, ProductPlanStatus>;
}

export function PlanInterruptCard({
  interrupt,
  loading,
  onApprove,
  onReject,
  onApplyProduct,
  planItemStatuses,
}: PlanInterruptCardProps) {
  const items = extractPlanItems(interrupt.plan);
  const planId = planIdOf(interrupt.plan);
  return (
    <div className="plan-interrupt">
      <div className="plan-interrupt__header">
        <div>
          <span>方案确认</span>
          <h3>{interrupt.confirm_info}</h3>
        </div>
        <SafetyCertificateOutlined />
      </div>
      <PlanSummary plan={interrupt.plan} itemCount={items.length} />
      {items.length ? (
        <div className="plan-items">
          {items.map((item, index) => {
            const status = productPlanStatus(item.status);
            const productId = productIdOf(item);
            const itemPlanId = textOf(item.plan_id).trim() || planId;
            const itemId = textOf(item.id).trim() || null;
            const displayStatus = itemId ? planItemStatuses[itemId] ?? status : status;
            return (
              <div className="plan-item" key={textOf(item.id ?? item.product_id ?? index)}>
                <div className="plan-item__top">
                  <strong>{textOf(item.name ?? item.product_name ?? `产品 ${index + 1}`)}</strong>
                  <span>{formatCategoryLabel(item.category ?? item.insurance_category)}</span>
                </div>
                {item.annual_premium_budget ? (
                  <small>预算参考：¥{textOf(item.annual_premium_budget)} / 年</small>
                ) : null}
                {item.recommendation_reason || item.reason ? (
                  <p>{textOf(item.recommendation_reason ?? item.reason)}</p>
                ) : null}
                {displayStatus ? (
                  <ProductStatusAction
                    productId={productId}
                    planId={itemPlanId}
                    itemId={itemId}
                    status={displayStatus}
                    onApplyProduct={onApplyProduct}
                  />
                ) : null}
              </div>
            );
          })}
        </div>
      ) : (
        <pre>{JSON.stringify(interrupt.plan, null, 2)}</pre>
      )}
      <div className="plan-actions">
        <Button
          type="primary"
          icon={<CheckCircleOutlined />}
          loading={loading}
          disabled={!interrupt.action.includes('approve')}
          onClick={onApprove}
        >
          确认保存方案
        </Button>
        <Button
          danger
          icon={<StopOutlined />}
          disabled={loading || !interrupt.action.includes('reject')}
          onClick={onReject}
        >
          继续调整
        </Button>
      </div>
    </div>
  );
}

export function ProductInfoPanel({
  info,
  onApplyProduct,
  planItemStatuses,
}: {
  info: AdditionalInfo[] | undefined;
  onApplyProduct: (target: ApplyProductTarget) => void;
  planItemStatuses: Record<string, ProductPlanStatus>;
}) {
  const groups = (info ?? []).filter(
    (item): item is Extract<AdditionalInfo, { type: 'products' }> => item.type === 'products',
  );
  if (groups.length === 0) return null;
  return (
    <div className="additional-products">
      {groups.map((group, groupIndex) => (
        <section key={`${group.title}-${groupIndex}`}>
          <h4>{group.title}</h4>
          <div className="additional-product-grid">
            {group.products.map((product, index) => (
              <ProductInfoCard
                product={product}
                key={textOf(product.product_id ?? product.id ?? index)}
                onApplyProduct={onApplyProduct}
                planItemStatuses={planItemStatuses}
              />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

export function PolicyInfoPanel({ info }: { info: AdditionalInfo[] | undefined }) {
  const groups = (info ?? []).filter(
    (item): item is Extract<AdditionalInfo, { type: 'policies' }> => item.type === 'policies',
  );
  if (groups.length === 0) return null;
  return (
    <div className="additional-policies">
      {groups.map((group, groupIndex) => (
        <section key={`${group.title}-${groupIndex}`}>
          <h4>{group.title}</h4>
          <div className="policy-card-grid">
            {group.policies.map((policy, index) => (
              <PolicyInfoCard
                policy={policy}
                key={textOf(policy.id ?? policy.policy_number ?? index)}
              />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

function ProductInfoCard({
  product,
  onApplyProduct,
  planItemStatuses,
}: {
  product: AdditionalProduct;
  onApplyProduct: (target: ApplyProductTarget) => void;
  planItemStatuses: Record<string, ProductPlanStatus>;
}) {
  const name = textOf(product.name ?? product.product_name ?? '保险产品');
  const premium = product.annual_premium_budget ?? product.min_premium;
  const reason = product.recommendation_reason ?? product.reason;
  const status = productPlanStatus(product.status);
  const productId = productIdOf(product);
  const planId = textOf(product.plan_id).trim() || null;
  const itemId = textOf(product.id).trim() || null;
  const showApplyStatus = hasOwn(product, 'status') && hasOwn(product, 'plan_id') && status !== null;
  const displayStatus = showApplyStatus
    ? itemId
      ? planItemStatuses[itemId] ?? status
      : status
    : null;
  return (
    <article className="additional-product-card">
      <ProductInfoImage imageUrl={product.image_url} name={name} category={product.category} />
      <div className="additional-product-card__body">
        <div className="additional-product-card__title">
          <strong>{name}</strong>
          {product.category ? <span>{formatCategoryLabel(product.category)}</span> : null}
        </div>
        {product.description ? <p>{textOf(product.description)}</p> : null}
        {reason ? <p>{textOf(reason)}</p> : null}
        {Array.isArray(product.highlights) && product.highlights.length ? (
          <ul>
            {product.highlights.slice(0, 3).map((highlight) => (
              <li key={highlight}>{highlight}</li>
            ))}
          </ul>
        ) : null}
        {premium ? <small>预算参考：¥{textOf(premium)} / 年</small> : null}
        {displayStatus ? (
          <ProductStatusAction
            productId={productId}
            planId={planId}
            itemId={itemId}
            status={displayStatus}
            onApplyProduct={onApplyProduct}
          />
        ) : null}
      </div>
    </article>
  );
}

function ProductInfoImage({
  imageUrl,
  name,
  category,
}: {
  imageUrl?: string | null;
  name: string;
  category?: string;
}) {
  const [imageFailed, setImageFailed] = useState(false);
  const fallback = category ? formatCategoryLabel(category) : name.slice(0, 4);
  return (
    <div className="additional-product-card__image">
      {imageUrl && !imageFailed ? (
        <img
          src={imageUrl}
          alt={name}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setImageFailed(true)}
        />
      ) : (
        <span>{fallback}</span>
      )}
    </div>
  );
}

function PolicyInfoCard({ policy }: { policy: AdditionalPolicy }) {
  const productName = textOf(
    policy.product?.name ?? policy.policy_snapshot?.product_name ?? '保险产品',
  );
  const category = textOf(policy.product?.category ?? policy.policy_snapshot?.category);
  const coverageAmount =
    policy.coverage_amount ??
    policy.coverage_snapshot?.coverage_amount ??
    policy.coverage_snapshot?.annual_limit;
  return (
    <article className="policy-card">
      <div className="policy-card__top">
        <div>
          <strong>{productName}</strong>
          {policy.policy_number ? <span>{textOf(policy.policy_number)}</span> : null}
        </div>
        <em className={`policy-status policy-status--${textOf(policy.status || 'active')}`}>
          {formatPolicyStatus(policy.status)}
        </em>
      </div>
      <dl>
        {category ? <PolicyField label="险种" value={formatCategoryLabel(category)} /> : null}
        <PolicyField label="被保人" value={textOf(policy.insured_name || '未提供')} />
        {policy.insured_phone ? (
          <PolicyField label="联系电话" value={textOf(policy.insured_phone)} />
        ) : null}
        <PolicyField label="保障期间" value={policyPeriod(policy)} />
        {coverageAmount ? (
          <PolicyField label="保额/限额" value={`¥${formatMoney(coverageAmount)}`} />
        ) : null}
        {policy.premium_amount ? (
          <PolicyField label="保费" value={`¥${formatMoney(policy.premium_amount)} / 年`} />
        ) : null}
      </dl>
    </article>
  );
}

function PolicyField({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function ProductStatusAction({
  productId,
  planId,
  itemId,
  status,
  onApplyProduct,
}: {
  productId: string | null;
  planId: string | null;
  itemId: string | null;
  status: ProductPlanStatus;
  onApplyProduct: (target: ApplyProductTarget) => void;
}) {
  const canApply =
    status !== 'insured' && productId !== null && planId !== null && itemId !== null;
  return (
    <div className="product-status-row">
      <span className={`product-status product-status--${status}`}>
        {PRODUCT_STATUS_LABELS[status]}
      </span>
      {status === 'insured' ? (
        <span className="product-status-note">已完成投保</span>
      ) : (
        <Button
          size="small"
          type={status === 'uninsured' ? 'primary' : 'default'}
          icon={<ShoppingCartOutlined />}
          disabled={!canApply}
          onClick={() => {
            if (productId && planId && itemId) onApplyProduct({ productId, planId, itemId });
          }}
        >
          {status === 'uninsured' ? '去投保' : '继续投保'}
        </Button>
      )}
    </div>
  );
}

function PlanSummary({ plan, itemCount }: { plan: unknown; itemCount: number }) {
  if (!plan || typeof plan !== 'object') return null;
  const record = plan as Record<string, unknown>;
  const name = record.name ?? record.plan_name ?? record.title;
  const summary = record.summary ?? record.budget_note ?? record.recommendation_reason;
  const budget = record.annual_premium_budget;
  if (!name && !summary && !budget && itemCount === 0) return null;
  return (
    <div className="plan-summary">
      <div>
        {name ? <strong>{textOf(name)}</strong> : null}
        {summary ? <p>{textOf(summary)}</p> : null}
      </div>
      <dl>
        <div>
          <dt>产品数</dt>
          <dd>{itemCount}</dd>
        </div>
        {budget ? (
          <div>
            <dt>预算参考</dt>
            <dd>¥{textOf(budget)} / 年</dd>
          </div>
        ) : null}
      </dl>
    </div>
  );
}

function policyPeriod(policy: AdditionalPolicy): string {
  const start = formatDate(policy.effective_at);
  const end = formatDate(policy.expires_at);
  if (start && end) return `${start} 至 ${end}`;
  return start || end || '未提供';
}

function formatDate(value: unknown): string {
  const text = textOf(value);
  return text ? text.slice(0, 10) : '';
}

function formatMoney(value: unknown): string {
  const amount = Number(value);
  return Number.isFinite(amount) ? amount.toLocaleString('zh-CN') : textOf(value);
}

function formatPolicyStatus(value: unknown): string {
  switch (textOf(value)) {
    case 'active':
      return '生效中';
    case 'pending':
      return '待生效';
    case 'expired':
      return '已失效';
    case 'terminated':
      return '已终止';
    default:
      return textOf(value || '未知');
  }
}
