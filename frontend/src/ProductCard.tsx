import { RightOutlined, TeamOutlined } from '@ant-design/icons';
import { Button } from 'antd';
import { useState } from 'react';

import { CATEGORY_LABELS } from './categoryLabels';
import type { Product } from './types';

interface ProductCardProps {
  product: Product;
  onView: (product: Product) => void;
}

export function ProductCard({ product, onView }: ProductCardProps) {
  const [imageFailed, setImageFailed] = useState(false);

  return (
    <article
      className="product-card"
      onClick={() => onView(product)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onView(product);
        }
      }}
      tabIndex={0}
      role="button"
      aria-label={`查看 ${product.name} 详情`}
    >
      <div className="product-card__main">
        <div className="product-card__media">
          {!imageFailed && product.image_url ? (
            <img
              src={product.image_url}
              alt={product.name}
              width={92}
              height={92}
              loading="lazy"
              decoding="async"
              referrerPolicy="no-referrer"
              onError={() => setImageFailed(true)}
            />
          ) : (
            <span className="product-card__media-fallback">
              {CATEGORY_LABELS[product.category]}
            </span>
          )}
        </div>
        <div className="product-card__summary">
          <div className="product-card__badges">
            <span className={`category-tag category-tag--${product.category}`}>
              {CATEGORY_LABELS[product.category]}
            </span>
            <span className="product-card__insurer" title={product.insurer}>
              {product.insurer}
            </span>
          </div>
          <h3 title={product.name}>{product.name}</h3>
          <p className="product-card__description">{product.description}</p>
        </div>
      </div>

      <div className="product-card__meta">
        <div className="product-card__audience">
          <TeamOutlined aria-hidden="true" />
          <span>{product.target_group}</span>
        </div>
        <ul className="product-card__highlights">
          {product.highlights.slice(0, 3).map((highlight) => (
            <li key={highlight}>{highlight}</li>
          ))}
        </ul>
      </div>

      <div className="product-card__footer">
        <div className="product-card__price">
          <span>参考年费</span>
          <strong>¥{product.min_premium.toLocaleString('zh-CN')}</strong>
          <small>起</small>
        </div>
        <Button
          type="link"
          onClick={(event) => {
            event.stopPropagation();
            onView(product);
          }}
        >
          查看详情 <RightOutlined />
        </Button>
      </div>
    </article>
  );
}
