import { Component, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";

interface Props { children: ReactNode; label?: string; resetKey?: string }
interface State { error: Error | null }

/** Per-page boundary: a page that throws renders a contained notice; the shell and other pages keep working. */
export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.warn(`[page error] ${this.props.label ?? "page"}:`, error.message, info.componentStack?.split("\n")[1]?.trim());
  }

  componentDidUpdate(prev: Props) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="glass mx-auto mt-6 max-w-2xl rounded-xl p-5">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 shrink-0 text-warning" size={18} aria-hidden />
          <div className="min-w-0 flex-1">
            <div className="text-ui-md font-bold">{this.props.label ?? "This page"} hit a problem rendering</div>
            <p className="mt-1 text-ui-sm text-muted-foreground">
              The rest of the app is unaffected. Retry, or continue on another page.
            </p>
            <pre className="num mt-2 overflow-x-auto rounded-md bg-muted px-2 py-1 text-ui-xs text-muted-foreground">{this.state.error.message}</pre>
          </div>
          <button
            type="button"
            onClick={() => this.setState({ error: null })}
            className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1 text-ui-xs font-semibold hover:bg-accent"
          >
            <RotateCcw size={12} aria-hidden /> Retry
          </button>
        </div>
      </div>
    );
  }
}
