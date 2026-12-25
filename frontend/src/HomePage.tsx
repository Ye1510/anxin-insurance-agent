import {
  CustomerServiceOutlined,
  FileTextOutlined,
  LoginOutlined,
  LogoutOutlined,
  SafetyCertificateOutlined,
  SearchOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { Alert, Button, Empty, Input, Modal, Segmented, Skeleton } from 'antd';
import { useEffect, useMemo, useState } from 'react';

import { listProducts } from './api';
import { AuthModal } from './AuthModal';
import { CATEGORY_LABELS } from './categoryLabels';
import { ProductCard } from './ProductCard';
import type { AuthSession, InsuranceCategory, Product } from './types';

type CategoryFilter = InsuranceCategory | 'all';

const CATEGORY_OPTIONS: Array<{ label: string; value: CategoryFilter }> = [
  { label: '全部', value: 'all' },
  { label: '医疗险', value: 'medical' },
  { label: '重疾险', value: 'critical_illness' },
  { label: '寿险', value: 'life' },
  { label: '意外险', value: 'accident' },
];

const HERO_QUICK_PROMPTS = [
  {
    label: '查达尔文12号等待期',
    question: '达尔文12号重大疾病保险的等待期是多久？等待期内出险怎么处理？',
  },
  {
    label: '查尊享e生免赔额',
    question: '众安尊享e生百万医疗险2026版的免赔额和报销比例是怎么规定的？',
  },
  {
    label: '30岁预算3000配方案',
    question: '30岁有医保，预算每年3000元，想配医疗险和重疾险怎么选？',
  },
];

interface HomePageProps {
  session: AuthSession | null;
  initialAuthOpen?: boolean;
  onAuthenticated: (session: AuthSession) => void;
  onLogout: () => void;
  onConsult: (initialQuestion?: string) => void;
}

export function HomePage({
  session,
  initialAuthOpen = false,
  onAuthenticated,
  onLogout,
  onConsult,
}: HomePageProps) {
  const [category, setCategory] = useState<CategoryFilter>('all');
  const [keyword, setKeyword] = useState('');
  const [products, setProducts] = useState<Product[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [authOpen, setAuthOpen] = useState(initialAuthOpen);
  const [pendingConsultQuestion, setPendingConsultQuestion] = useState<string | null>(
    initialAuthOpen ? '' : null,
  );
  const [selectedProduct, setSelectedProduct] = useState<Product | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const githubUrl = (import.meta.env.VITE_GITHUB_URL as string | undefined)?.trim();
  const docsUrl = (import.meta.env.VITE_DOCS_URL as string | undefined)?.trim();

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    listProducts(category, controller.signal)
      .then(setProducts)
      .catch((reason) => {
        if (reason instanceof DOMException && reason.name === 'AbortError') return;
        setError(reason instanceof Error ? reason.message : '产品加载失败');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [category, reloadKey]);

  const filteredProducts = useMemo(() => {
    const term = keyword.trim().toLowerCase();
    if (!term) return products;
    return products.filter((product) => {
      const haystack = [
        product.name,
        product.insurer,
        product.description,
        product.target_group,
        ...product.highlights,
      ]
        .join(' ')
        .toLowerCase();
      return haystack.includes(term);
    });
  }, [products, keyword]);

  function openAuth(questionAfterLogin: string | null = null) {
    setPendingConsultQuestion(questionAfterLogin);
    setAuthOpen(true);
  }

  function consult(question?: string) {
    setSelectedProduct(null);
    if (session) {
      onConsult(question);
      return;
    }
    openAuth(question ?? '');
  }

  function authenticated(nextSession: AuthSession) {
    onAuthenticated(nextSession);
    setAuthOpen(false);
    if (pendingConsultQuestion !== null) {
      onConsult(pendingConsultQuestion || undefined);
    }
    setPendingConsultQuestion(null);
  }

  return (
    <div className="page-shell">
      <header className="site-header">
        <div className="site-header__inner">
          <a className="brand" href="/" aria-label="安心保首页">
            <span className="brand__mark" aria-hidden="true">
              <SafetyCertificateOutlined />
            </span>
            <span className="brand__text">
              <strong>安心保</strong>
              <small>智能保险商城</small>
            </span>
          </a>

          <nav className="site-nav" aria-label="主导航">
            <a className="is-active" href="#products">
              保险产品
            </a>
            <button type="button" onClick={() => consult()}>
              智能顾问
            </button>
            <a href="#workflow">核验方式</a>
          </nav>

          <div className="site-actions">
            {session ? (
              <>
                <span className="user-pill">
                  <UserOutlined />
                  <span>{session.user.displayName || session.user.username}</span>
                </span>
                <Button type="primary" icon={<CustomerServiceOutlined />} onClick={() => consult()}>
                  进入顾问
                </Button>
                <Button
                  type="text"
                  icon={<LogoutOutlined />}
                  aria-label="退出登录"
                  onClick={onLogout}
                >
                  退出
                </Button>
              </>
            ) : (
              <>
                <Button type="text" icon={<LoginOutlined />} onClick={() => openAuth(null)}>
                  登录
                </Button>
                <Button type="primary" icon={<CustomerServiceOutlined />} onClick={() => consult()}>
                  智能顾问
                </Button>
              </>
            )}
          </div>
        </div>
      </header>

      <main>
        <section className="hero-section">
          <div className="hero-inner">
            <div className="hero-content">
              <span className="hero-eyebrow">安心保 · 独立条款核验与智能顾问</span>
              <h1>
                每一份保障，
                <br />
                都有<span>条款原文可依</span>
              </h1>
              <p>
                严选 12 款主流医疗、重疾、寿险与意外险条款。在投保之前，用几分钟把等待期、免赔额、报销比例和免责边界问清楚。
              </p>
              <div className="hero-actions">
                <Button
                  className="hero-cta-primary"
                  type="primary"
                  size="large"
                  icon={<CustomerServiceOutlined />}
                  onClick={() => consult()}
                >
                  体验智能顾问
                </Button>
                <Button className="hero-cta-secondary" size="large" href="#products">
                  浏览精选产品
                </Button>
              </div>
              <div className="hero-footnote">
                <span>
                  <i aria-hidden="true" />
                  免注册 1 秒体验演示账号
                </span>
                <span>
                  <i aria-hidden="true" />
                  按单产品锁定条款防串台
                </span>
                <span>
                  <i aria-hidden="true" />
                  条款外问题诚实拒答
                </span>
              </div>
            </div>

            <aside className="hero-preview-card" aria-label="条款实时核验示例">
              <div className="hero-preview-card__head">
                <strong>条款实时核验示例</strong>
                <span className="hero-preview-card__pill">已入库 12 款主条款</span>
              </div>
              <div className="preview-qa">
                <blockquote className="preview-qa__question">
                  「达尔文 12 号重疾险等待期是多久？等待期内出险怎么赔？」
                </blockquote>
                <div className="preview-qa__answer">
                  <p>
                    等待期为 <strong>180 日</strong>（因意外导致的无等待期）。等待期内因非意外确诊重疾，不承担赔付责任，无息退还已交保费并终止合同；确诊中症或轻症则不承担该项责任，合同继续有效。
                  </p>
                  <div className="preview-qa__source">
                    <FileTextOutlined aria-hidden="true" />
                    <span>依据：复星联合优选K重疾险(达尔文12号)条款 · 混合检索 + 重排</span>
                  </div>
                </div>
              </div>
              <div className="preview-try">
                <span className="preview-try__label">试试直接向顾问提问：</span>
                <div className="preview-try__chips">
                  {HERO_QUICK_PROMPTS.map((item) => (
                    <button
                      className="preview-chip"
                      key={item.label}
                      type="button"
                      onClick={() => consult(item.question)}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              </div>
            </aside>
          </div>
        </section>

        <section className="products-section" id="products">
          <div className="products-toolbar">
            <div className="products-heading">
              <h2>
                精选保障产品
                <span className="products-count">
                  {loading ? '加载中' : `${filteredProducts.length} 款`}
                </span>
              </h2>
              <p>点击任意产品查看承保详情，或直接向 AI 顾问核验条款细节</p>
            </div>
            <div className="products-controls">
              <Input
                className="products-search"
                prefix={<SearchOutlined style={{ color: '#5D7276' }} />}
                placeholder="搜索产品、保司或关键词..."
                allowClear
                value={keyword}
                aria-label="搜索保险产品"
                onChange={(event) => setKeyword(event.target.value)}
              />
              <div className="category-filter" aria-label="按保险类型筛选">
                <Segmented<CategoryFilter>
                  value={category}
                  options={CATEGORY_OPTIONS}
                  onChange={setCategory}
                />
              </div>
            </div>
          </div>

          {error ? (
            <Alert
              className="products-alert"
              type="error"
              showIcon
              message="产品加载失败"
              description={error}
              action={<Button onClick={() => setReloadKey((value) => value + 1)}>重新加载</Button>}
            />
          ) : null}

          {loading ? (
            <div className="product-grid" aria-label="产品加载中">
              {Array.from({ length: 6 }, (_, index) => (
                <div className="product-skeleton" key={index}>
                  <Skeleton active paragraph={{ rows: 4 }} />
                </div>
              ))}
            </div>
          ) : filteredProducts.length ? (
            <div className="product-grid">
              {filteredProducts.map((product) => (
                <ProductCard key={product.id} product={product} onView={setSelectedProduct} />
              ))}
            </div>
          ) : (
            <Empty
              description={keyword.trim() ? '未找到匹配的产品，请尝试其他关键词' : '该类型暂时没有可展示的产品'}
            >
              {keyword.trim() ? (
                <Button onClick={() => setKeyword('')}>清空搜索词</Button>
              ) : null}
            </Empty>
          )}
        </section>

        <section className="editorial-band" id="workflow">
          <div className="editorial-band__inner">
            <div className="editorial-band__head">
              <div>
                <span className="editorial-band__eyebrow">HOW IT WORKS</span>
                <h2>像耐心顾问一样核验每一行条款</h2>
              </div>
              <p>不制造焦虑，不替你做决定；只把散落在几十页合同里的关键约定摊开讲清楚。</p>
            </div>
            <div className="editorial-steps">
              <div className="editorial-step">
                <span className="editorial-step__num">01</span>
                <strong>按产品锁定条款</strong>
                <span>严格按单款产品过滤条款库，避免不同险种与不同版本条款相互串台。</span>
              </div>
              <div className="editorial-step">
                <span className="editorial-step__num">02</span>
                <strong>原文检索与重排</strong>
                <span>结合向量语义、中文关键词与语义重排，精准还原父级完整条款段落。</span>
              </div>
              <div className="editorial-step">
                <span className="editorial-step__num">03</span>
                <strong>克制透明的回答</strong>
                <span>条款未约定的责任明确提示边界，不编造承诺、不替代正式健康告知。</span>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="site-footer">
        <strong>安心保｜智能保险商城与顾问</strong>
        {(githubUrl || docsUrl) ? (
          <div className="site-footer__links">
            {githubUrl ? (
              <a href={githubUrl} target="_blank" rel="noopener noreferrer">
                GitHub 源码
              </a>
            ) : null}
            {docsUrl ? (
              <a href={docsUrl} target="_blank" rel="noopener noreferrer">
                项目介绍文档
              </a>
            ) : null}
          </div>
        ) : null}
        <p>产品信息与 AI 回答仅供学习演示与参考，具体保障责任以保险合同及实际投保页面为准。</p>
      </footer>

      <AuthModal
        open={authOpen}
        onCancel={() => {
          setAuthOpen(false);
          setPendingConsultQuestion(null);
        }}
        onSuccess={authenticated}
      />

      <Modal
        open={selectedProduct !== null}
        title={selectedProduct?.name}
        footer={[
          <Button key="close" onClick={() => setSelectedProduct(null)}>
            关闭
          </Button>,
          <Button
            key="consult"
            type="primary"
            icon={<CustomerServiceOutlined />}
            onClick={() => {
              if (selectedProduct) {
                consult(`请帮我详细解读「${selectedProduct.name}」的核心保障责任、等待期和主要免责限制。`);
              }
            }}
          >
            咨询这款产品
          </Button>,
        ]}
        onCancel={() => setSelectedProduct(null)}
        width={620}
      >
        {selectedProduct ? (
          <div className="product-detail">
            <p>{selectedProduct.description}</p>
            <dl>
              <div>
                <dt>承保公司</dt>
                <dd>{selectedProduct.insurer}</dd>
              </div>
              <div>
                <dt>保险类型</dt>
                <dd>{CATEGORY_LABELS[selectedProduct.category]}</dd>
              </div>
              <div>
                <dt>适合人群</dt>
                <dd>{selectedProduct.target_group}</dd>
              </div>
              <div>
                <dt>保费参考</dt>
                <dd>¥{selectedProduct.min_premium.toLocaleString('zh-CN')} 起/年</dd>
              </div>
            </dl>
            <h4>核心亮点</h4>
            <ul>
              {selectedProduct.highlights.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
