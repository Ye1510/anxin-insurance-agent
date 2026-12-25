import React from 'react';
import ReactDOM from 'react-dom/client';
import { ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import 'antd/dist/reset.css';

import App from './App';
import { ErrorBoundary } from './components/ErrorBoundary';
import './styles.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: '#0D9488',
          colorPrimaryHover: '#0F766E',
          colorPrimaryActive: '#115E59',
          colorInfo: '#0D9488',
          colorLink: '#087F73',
          colorLinkHover: '#0D9488',
          colorError: '#DC2626',
          colorText: '#142629',
          colorTextSecondary: '#5A6E72',
          colorBorder: '#DCE7E6',
          colorBgContainer: '#FFFFFF',
          colorBgLayout: '#F6FAFA',
          borderRadius: 10,
          fontFamily:
            'Inter, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", sans-serif',
        },
        components: {
          Button: {
            controlHeight: 40,
            fontWeight: 500,
            primaryShadow: '0 4px 12px rgba(13, 148, 136, 0.22)',
          },
          Input: {
            activeBorderColor: '#0D9488',
            hoverBorderColor: '#14B8A6',
            activeShadow: '0 0 0 3px rgba(13, 148, 136, 0.14)',
          },
          Segmented: {
            trackBg: '#EDF5F4',
            itemSelectedBg: '#FFFFFF',
            itemSelectedColor: '#087F73',
            itemColor: '#52666A',
          },
          Modal: {
            contentBg: '#FFFFFF',
            headerBg: '#FFFFFF',
          },
          Drawer: {
            colorBgElevated: '#FFFFFF',
          },
        },
      }}
    >
      <ErrorBoundary>
        <App />
      </ErrorBoundary>
    </ConfigProvider>
  </React.StrictMode>,
);
