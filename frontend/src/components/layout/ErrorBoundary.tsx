import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';

interface State {
  error: Error | null;
}

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('AgnoGuard UI error', error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="p-6">
        <Card className="mx-auto max-w-lg p-6 text-center">
          <AlertTriangle className="mx-auto mb-3 h-6 w-6 text-warning" aria-hidden />
          <h2 className="text-base font-semibold">This workspace failed to render</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            The rest of AgnoGuard is unaffected. The error has been written to the browser console.
          </p>
          <pre className="mt-4 max-h-32 overflow-auto rounded-md bg-muted p-3 text-left font-mono text-xs text-muted-foreground">
            {this.state.error.message}
          </pre>
          <Button className="mt-4" variant="outline" onClick={() => this.setState({ error: null })}>
            Try again
          </Button>
        </Card>
      </div>
    );
  }
}
