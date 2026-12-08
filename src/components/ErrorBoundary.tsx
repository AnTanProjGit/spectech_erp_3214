import React, { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle, RefreshCw, RotateCcw } from 'lucide-react';

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
  errorMessage: string;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  public state: ErrorBoundaryState = {
    hasError: false,
    errorMessage: '',
  };

  public static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    const raw = (error?.message || 'Непредвиденная ошибка интерфейса').trim();
    const safeMessage = raw.length > 320 ? `${raw.slice(0, 320)}…` : raw;
    return {
      hasError: true,
      errorMessage: safeMessage,
    };
  }

  public componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('[SpecialTech ERP] UI error caught by ErrorBoundary:', error, info.componentStack);
  }

  private handleReset = (): void => {
    this.setState({ hasError: false, errorMessage: '' });
  };

  private handleReload = (): void => {
    window.location.reload();
  };

  public render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-4">
        <div className="w-full max-w-lg rounded-2xl border border-slate-800 bg-slate-900 shadow-2xl overflow-hidden">
          <div className="px-6 py-5 border-b border-slate-800 flex items-center gap-3">
            <div className="h-11 w-11 rounded-xl bg-rose-500/15 border border-rose-500/30 flex items-center justify-center text-rose-400 shrink-0">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-base font-bold text-white">Произошёл сбой отображения</h1>
              <p className="text-xs text-slate-400 mt-0.5">
                Данные в PostgreSQL 17 не затронуты. Вы можете восстановить экран или обновить страницу.
              </p>
            </div>
          </div>

          <div className="px-6 py-5 space-y-4">
            {this.state.errorMessage && (
              <details className="rounded-xl border border-slate-800 bg-slate-950/70 px-3.5 py-2.5 text-xs text-slate-300">
                <summary className="cursor-pointer select-none font-medium text-slate-400 hover:text-slate-200">
                  Техническое сообщение
                </summary>
                <p className="mt-2 font-mono break-words text-rose-300">{this.state.errorMessage}</p>
              </details>
            )}

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={this.handleReset}
                className="inline-flex items-center gap-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-sm px-4 py-2.5 transition-colors cursor-pointer"
              >
                <RotateCcw className="w-4 h-4" />
                Попробовать снова
              </button>
              <button
                type="button"
                onClick={this.handleReload}
                className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-100 font-medium text-sm px-4 py-2.5 transition-colors cursor-pointer"
              >
                <RefreshCw className="w-4 h-4" />
                Перезагрузить страницу
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }
}
