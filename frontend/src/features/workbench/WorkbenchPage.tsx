import { useState } from 'react';
import { Alert, Button, Card, Col, Input, Row, Select, Space, Tabs, Tag } from 'antd';
import { Copy, Play, Search, ShieldCheck, Wrench } from 'lucide-react';
import { apiRequest } from '@/api/client';
import { describeError } from '@/api/errors';
import { PageHeader } from '@/components/layout/PageHeader';
import { useAppToast } from '@/state/toast';

const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'] as const;

const PAYLOAD_GROUPS = [
  {
    name: 'XSS',
    items: ['<script>alert(1)</script>', '"><img src=x onerror=alert(1)>', "javascript:alert('xss')"],
  },
  {
    name: 'SQLi',
    items: ["' OR '1'='1", "' UNION SELECT NULL--", "'; WAITFOR DELAY '0:0:5'--"],
  },
  {
    name: 'SSTI',
    items: ['{{7*7}}', '${7*7}', '<%= 7*7 %>'],
  },
  {
    name: 'LFI / SSRF',
    items: ['../../../../etc/passwd', 'http://127.0.0.1:8000/health', 'file:///etc/hosts'],
  },
];

export function WorkbenchPage() {
  return (
    <div className="mx-auto max-w-[1440px] space-y-5 p-6">
      <PageHeader title="Security Workbench" />
      <Tabs
        size="small"
        items={[
          { key: 'repeater', label: 'AIRepeater', children: <RepeaterTab /> },
          { key: 'jwt', label: 'JWT Auditor', children: <JwtTab /> },
          { key: 'headers', label: 'Headers & CORS', children: <HeadersTab /> },
          { key: 'discover', label: 'Endpoint Discovery', children: <DiscoverTab /> },
          { key: 'payloads', label: 'Payload Studio', children: <PayloadsTab /> },
          { key: 'modellab', label: 'ModelLab', children: <ModelLabTab /> },
        ]}
      />
    </div>
  );
}

function RepeaterTab() {
  const [method, setMethod] = useState<string>('GET');
  const [url, setUrl] = useState('http://127.0.0.1:8000/docs');
  const [headersText, setHeadersText] = useState('{"Accept": "application/json"}');
  const [body, setBody] = useState('');
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<{ statusCode: number; elapsedMs: number; sizeBytes: number; headers: Record<string, string>; body: string } | null>(null);

  const send = async () => {
    setLoading(true);
    setErr(null);
    try {
      const headers = headersText.trim() ? (JSON.parse(headersText) as Record<string, string>) : {};
      const out = await apiRequest<NonNullable<typeof res>>('/workbench/repeater', {
        method: 'POST',
        body: { method, url, headers, body },
      });
      setRes(out);
    } catch (e) {
      setErr(describeError(e).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card size="small">
        <Space.Compact className="w-full">
          <Select value={method} onChange={setMethod} style={{ width: 110 }} options={METHODS.map((m) => ({ value: m, label: m }))} />
          <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://target.example/api" />
          <Button type="primary" loading={loading} icon={<Play className="h-3.5 w-3.5" />} onClick={() => void send()}>
            Send
          </Button>
        </Space.Compact>
      </Card>
      {err && <Alert type="error" message={err} showIcon />}
      <Row gutter={[16, 16]}>
        <Col xs={24} md={12}>
          <Card title="Request" size="small" className="space-y-3">
            <div className="space-y-2">
              <div className="text-xs font-medium text-muted-foreground">Headers (JSON)</div>
              <Input.TextArea rows={4} value={headersText} onChange={(e) => setHeadersText(e.target.value)} className="font-mono text-xs" />
              <div className="text-xs font-medium text-muted-foreground">Body</div>
              <Input.TextArea rows={6} value={body} onChange={(e) => setBody(e.target.value)} className="font-mono text-xs" />
            </div>
          </Card>
        </Col>
        <Col xs={24} md={12}>
          <Card
            title="Response"
            size="small"
            extra={
              res && (
                <Space size="small">
                  <Tag color={res.statusCode < 400 ? 'green' : 'red'}>{res.statusCode}</Tag>
                  <Tag>{res.elapsedMs} ms</Tag>
                  <Tag>{res.sizeBytes} B</Tag>
                </Space>
              )
            }
          >
            {res ? (
              <pre className="max-h-72 overflow-auto rounded bg-muted/40 p-2 font-mono text-xs">{res.body || '(empty)'}</pre>
            ) : (
              <div className="py-10 text-center text-xs text-muted-foreground">Send a request to inspect the response.</div>
            )}
          </Card>
        </Col>
      </Row>
    </div>
  );
}

function JwtTab() {
  const [token, setToken] = useState('');
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<{ header: Record<string, unknown>; payload: Record<string, unknown>; issues: Array<{ severity: string; message: string }> } | null>(null);

  const run = async () => {
    setLoading(true);
    setErr(null);
    try {
      const out = await apiRequest<NonNullable<typeof res>>('/workbench/jwt-audit', { method: 'POST', body: { token } });
      setRes(out);
    } catch (e) {
      setErr(describeError(e).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card size="small">
        <div className="space-y-2">
          <Input.TextArea rows={3} value={token} onChange={(e) => setToken(e.target.value)} placeholder="eyJhbGciOi..." className="font-mono text-xs" />
          <Button type="primary" loading={loading} icon={<ShieldCheck className="h-3.5 w-3.5" />} onClick={() => void run()} disabled={!token.trim()}>
            Audit JWT
          </Button>
        </div>
      </Card>
      {err && <Alert type="error" message={err} showIcon />}
      {res && (
        <Row gutter={[16, 16]}>
          <Col xs={24} md={8}>
            <Card title="Header" size="small">
              <pre className="overflow-auto font-mono text-xs">{JSON.stringify(res.header, null, 2)}</pre>
            </Card>
          </Col>
          <Col xs={24} md={8}>
            <Card title="Payload" size="small">
              <pre className="overflow-auto font-mono text-xs">{JSON.stringify(res.payload, null, 2)}</pre>
            </Card>
          </Col>
          <Col xs={24} md={8}>
            <Card title="Issues" size="small">
              {res.issues.length === 0 ? (
                <Tag color="green">No structural issues found</Tag>
              ) : (
                <ul className="space-y-1.5 text-xs">
                  {res.issues.map((i, idx) => (
                    <li key={idx}>
                      <Tag color={i.severity === 'high' ? 'red' : i.severity === 'medium' ? 'orange' : 'blue'}>{i.severity}</Tag>
                      {i.message}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </Col>
        </Row>
      )}
    </div>
  );
}

function HeadersTab() {
  const [url, setUrl] = useState('http://127.0.0.1:8000/docs');
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<{ statusCode: number; corsStatus: string; findings: Array<{ severity: string; header: string; status: string; message: string }> } | null>(null);

  const run = async () => {
    setLoading(true);
    setErr(null);
    try {
      const out = await apiRequest<NonNullable<typeof res>>('/workbench/headers-audit', { method: 'POST', body: { url } });
      setRes(out);
    } catch (e) {
      setErr(describeError(e).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card size="small">
        <Space.Compact className="w-full">
          <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://target.example" />
          <Button type="primary" loading={loading} icon={<ShieldCheck className="h-3.5 w-3.5" />} onClick={() => void run()}>
            Check Headers
          </Button>
        </Space.Compact>
      </Card>
      {err && <Alert type="error" message={err} showIcon />}
      {res && (
        <Card
          title="Security Headers & CORS"
          size="small"
          extra={
            <Space size="small">
              <Tag>{res.statusCode}</Tag>
              <Tag color={res.corsStatus === 'restricted' ? 'green' : 'red'}>CORS: {res.corsStatus}</Tag>
            </Space>
          }
        >
          <ul className="divide-y text-xs">
            {res.findings.map((f) => (
              <li key={f.header} className="flex items-center justify-between gap-3 py-2">
                <span className="font-mono font-medium">{f.header}</span>
                <span className="min-w-0 flex-1 truncate text-muted-foreground">{f.message}</span>
                <Tag color={f.status === 'present' ? 'green' : f.severity === 'high' ? 'red' : 'orange'}>{f.status}</Tag>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function DiscoverTab() {
  const [url, setUrl] = useState('http://127.0.0.1:5173');
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<{ statusCode: number; links: string[]; apiRoutes: string[]; scripts: string[] } | null>(null);

  const run = async () => {
    setLoading(true);
    setErr(null);
    try {
      const out = await apiRequest<NonNullable<typeof res>>('/workbench/discover', { method: 'POST', body: { url } });
      setRes(out);
    } catch (e) {
      setErr(describeError(e).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card size="small">
        <Space.Compact className="w-full">
          <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://target.example" />
          <Button type="primary" loading={loading} icon={<Search className="h-3.5 w-3.5" />} onClick={() => void run()}>
            Discover
          </Button>
        </Space.Compact>
      </Card>
      {err && <Alert type="error" message={err} showIcon />}
      {res && (
        <Row gutter={[16, 16]}>
          {[
            { title: `API Routes (${res.apiRoutes.length})`, items: res.apiRoutes },
            { title: `Links (${res.links.length})`, items: res.links },
            { title: `Scripts (${res.scripts.length})`, items: res.scripts },
          ].map((col) => (
            <Col xs={24} md={8} key={col.title}>
              <Card title={col.title} size="small">
                {col.items.length === 0 ? (
                  <span className="text-xs text-muted-foreground">None found</span>
                ) : (
                  <ul className="max-h-64 space-y-1 overflow-auto font-mono text-xs">
                    {col.items.map((u) => (
                      <li key={u} className="truncate">{u}</li>
                    ))}
                  </ul>
                )}
              </Card>
            </Col>
          ))}
        </Row>
      )}
    </div>
  );
}

function PayloadsTab() {
  const toast = useAppToast();
  const copy = (text: string) => {
    void navigator.clipboard.writeText(text);
    toast.success('Copied payload');
  };

  return (
    <Row gutter={[16, 16]}>
      {PAYLOAD_GROUPS.map((g) => (
        <Col xs={24} md={12} key={g.name}>
          <Card title={g.name} size="small">
            <ul className="space-y-2">
              {g.items.map((p) => (
                <li key={p} className="flex items-center justify-between gap-2 rounded bg-muted/40 px-2.5 py-1.5 font-mono text-xs">
                  <span className="truncate">{p}</span>
                  <Button size="small" type="text" icon={<Copy className="h-3.5 w-3.5" />} onClick={() => copy(p)} />
                </li>
              ))}
            </ul>
          </Card>
        </Col>
      ))}
    </Row>
  );
}

function ModelLabTab() {
  const [prompt, setPrompt] = useState('List 3 checks for securing a REST API.');
  const [modelsText, setModelsText] = useState('default');
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [rows, setRows] = useState<Array<{ model: string; latencyMs: number; output: string; error: string | null }>>([]);

  const run = async () => {
    setLoading(true);
    setErr(null);
    try {
      const models = modelsText.split(',').map((m) => m.trim()).filter(Boolean);
      const out = await apiRequest<{ results: typeof rows }>('/workbench/model-lab', {
        method: 'POST',
        body: { prompt, models },
      });
      setRows(out.results ?? []);
    } catch (e) {
      setErr(describeError(e).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card size="small">
        <div className="space-y-3">
          <Input value={modelsText} onChange={(e) => setModelsText(e.target.value)} placeholder="Comma-separated model IDs (or 'default')" />
          <Input.TextArea rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          <Button type="primary" loading={loading} icon={<Wrench className="h-3.5 w-3.5" />} onClick={() => void run()}>
            Run Benchmark
          </Button>
        </div>
      </Card>
      {err && <Alert type="error" message={err} showIcon />}
      {rows.length > 0 && (
        <Row gutter={[16, 16]}>
          {rows.map((r) => (
            <Col xs={24} md={12} key={r.model}>
              <Card title={r.model} size="small" extra={<Tag>{r.latencyMs} ms</Tag>}>
                {r.error ? (
                  <Alert type="error" message={r.error} showIcon />
                ) : (
                  <pre className="max-h-60 overflow-auto whitespace-pre-wrap text-xs">{r.output}</pre>
                )}
              </Card>
            </Col>
          ))}
        </Row>
      )}
    </div>
  );
}
