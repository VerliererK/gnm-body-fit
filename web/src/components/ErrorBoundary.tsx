import { Component, type ErrorInfo, type ReactNode } from 'react';

interface State {
  hasError: boolean;
}

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('UI ErrorBoundary caught:', error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          className="h-full w-full flex flex-col items-center justify-center p-6 text-center gap-4"
          style={{ background: 'var(--bg-stage)', color: 'var(--ink-primary)' }}
        >
          <h1 className="text-base font-semibold">畫面發生未預期的錯誤</h1>
          <p className="text-xs max-w-sm" style={{ color: 'var(--ink-secondary)' }}>
            你的照片與資料不會離開本裝置，點擊下方按鈕即可安全重新載入介面。
          </p>
          <button
            type="button"
            onClick={() => this.setState({ hasError: false })}
            className="h-10 px-5 rounded-xl text-xs font-semibold cursor-pointer"
            style={{ background: 'var(--accent-tape)', color: 'var(--accent-tape-fg)' }}
          >
            重新恢復畫面
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
