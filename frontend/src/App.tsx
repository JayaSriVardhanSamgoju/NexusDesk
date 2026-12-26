import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  Bot,
  Database,
  FileText,
  Mic,
  RefreshCw,
  ShieldCheck,
  CheckCircle2,
  XCircle,
  Loader2,
  Upload,
} from 'lucide-react';
import { VoiceAssistant } from './components/voice/VoiceAssistant';

interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
  timestamp: string;
}

interface RagStatsResponse {
  collection_name: string;
  total_chunks: number;
  indexed_documents: number;
  sources: string[];
  embedding_model: string;
  persisted: boolean;
  groq_configured: boolean;
  relevance_threshold: number;
}

interface RagIngestResponse {
  status: 'ok' | 'partial_error';
  documents_discovered: number;
  documents_indexed: number;
  chunks_created: number;
  chunks_stored: number;
  skipped_documents: number;
  errors: string[];
}

type ConnectionState = 'checking' | 'connected' | 'disconnected';
type IngestState = 'idle' | 'ingesting' | 'success' | 'error';

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'
).replace(/\/$/, '');

const CAPABILITIES = [
  {
    title: 'Policy RAG with Citations',
    description: 'ChromaDB vector retrieval with source references over HR and IT policy documents.',
    icon: FileText,
    status: 'Implemented',
  },
  {
    title: 'PostgreSQL via MCP',
    description: 'Genuine Model Context Protocol server exposing structured HR and IT data tools.',
    icon: Database,
    status: 'Implemented',
  },
  {
    title: 'LangGraph Orchestration',
    description: 'Stateful multi-step agent routing powered by LangGraph and Groq inference.',
    icon: Bot,
    status: 'Implemented',
  },
  {
    title: 'Safety Guardrails',
    description: 'Prompt injection protection, PII redaction, and strict HR/IT domain boundaries.',
    icon: ShieldCheck,
    status: 'Implemented',
  },
  {
    title: 'Voice Interaction',
    description: 'Hands-free speech-to-text and text-to-speech via native browser Web Speech APIs.',
    icon: Mic,
    status: 'Implemented',
  },
] as const;

export default function App() {
  const [connectionState, setConnectionState] = useState<ConnectionState>('checking');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [lastChecked, setLastChecked] = useState<string | null>(null);

  const [ragStats, setRagStats] = useState<RagStatsResponse | null>(null);
  const [ragStatsError, setRagStatsError] = useState<string | null>(null);
  const [ingestState, setIngestState] = useState<IngestState>('idle');
  const [ingestMessage, setIngestMessage] = useState<string | null>(null);

  const fetchRagStats = useCallback(async () => {
    setRagStatsError(null);
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/rag/stats`, {
        method: 'GET',
        headers: { Accept: 'application/json' },
      });

      if (!response.ok) {
        throw new Error(`RAG stats returned HTTP ${response.status}`);
      }

      const data: RagStatsResponse = await response.json();
      setRagStats(data);
    } catch (err) {
      setRagStats(null);
      setRagStatsError(
        err instanceof Error ? err.message : 'Unable to fetch RAG statistics.'
      );
    }
  }, []);

  const checkBackendHealth = useCallback(async () => {
    setConnectionState('checking');
    setErrorMessage(null);

    try {
      const response = await fetch(`${API_BASE_URL}/health`, {
        method: 'GET',
        headers: { Accept: 'application/json' },
      });

      if (!response.ok) {
        throw new Error(`Backend responded with HTTP ${response.status}`);
      }

      const data: HealthResponse = await response.json();
      setHealth(data);
      setConnectionState(data.status === 'ok' ? 'connected' : 'disconnected');
      setLastChecked(new Date().toLocaleTimeString());

      if (data.status === 'ok') {
        void fetchRagStats();
      }
    } catch (err) {
      setHealth(null);
      setRagStats(null);
      setConnectionState('disconnected');
      setErrorMessage(
        err instanceof Error
          ? err.message
          : 'Unable to reach the backend health endpoint.'
      );
      setLastChecked(new Date().toLocaleTimeString());
    }
  }, [fetchRagStats]);

  const handleIngestPolicies = useCallback(async () => {
    setIngestState('ingesting');
    setIngestMessage(null);

    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/rag/ingest`, {
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ force: false }),
      });

      if (!response.ok) {
        throw new Error(`Ingestion endpoint returned HTTP ${response.status}`);
      }

      const result: RagIngestResponse = await response.json();
      if (result.status === 'ok' && result.errors.length === 0) {
        setIngestState('success');
        setIngestMessage(
          `Ingestion completed: ${result.documents_indexed} indexed, ${result.skipped_documents} skipped, ${result.chunks_stored} chunks stored (from ${result.documents_discovered} discovered).`
        );
      } else {
        setIngestState('error');
        setIngestMessage(
          `Ingestion completed with ${result.errors.length} error(s): ${result.errors.join('; ')}`
        );
      }

      await fetchRagStats();
    } catch (err) {
      setIngestState('error');
      setIngestMessage(
        err instanceof Error
          ? err.message
          : 'Failed to trigger policy ingestion.'
      );
    }
  }, [fetchRagStats]);

  useEffect(() => {
    void checkBackendHealth();
  }, [checkBackendHealth]);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Header */}
      <header className="border-b border-slate-800/80 bg-slate-950/90 backdrop-blur">
        <div className="max-w-5xl mx-auto px-6 py-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="h-9 w-9 rounded-lg bg-indigo-500/15 border border-indigo-400/30 flex items-center justify-center text-indigo-400">
              <Bot className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-semibold tracking-tight text-white">
                NexusDesk AI
              </h1>
              <p className="text-xs text-slate-400">HR &amp; IT Helpdesk Assistant</p>
            </div>
          </div>

          <span className="inline-flex items-center gap-1.5 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-3 py-1 text-xs font-medium text-indigo-300">
            <Activity className="h-3.5 w-3.5 text-indigo-400" />
            Phase 6 — Voice Interface
          </span>
        </div>
      </header>

      {/* Main content */}
      <main className="flex-1 max-w-5xl w-full mx-auto px-6 py-12 space-y-10">
        {/* Hero */}
        <section className="space-y-4">
          <h2 className="text-3xl sm:text-4xl font-semibold tracking-tight text-white">
            NexusDesk AI
          </h2>
          <p className="text-lg text-slate-400 max-w-2xl leading-relaxed">
            Agentic HR &amp; IT Helpdesk Assistant combining policy retrieval with
            citations, PostgreSQL integration over MCP, LangGraph orchestration,
            and production guardrails.
          </p>
        </section>

        {/* Backend connection status card */}
        <section
          aria-label="Backend connection status"
          className="rounded-xl border border-slate-800 bg-slate-900/60 p-6 space-y-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <h3 className="text-sm font-medium uppercase tracking-wider text-slate-400">
                Backend Connection Status
              </h3>
              <div className="flex items-center gap-2.5 pt-1">
                {connectionState === 'checking' && (
                  <>
                    <Loader2 className="h-5 w-5 text-indigo-400 animate-spin" />
                    <span className="text-lg font-medium text-slate-200">
                      Checking backend health...
                    </span>
                  </>
                )}
                {connectionState === 'connected' && (
                  <>
                    <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                    <span className="text-lg font-medium text-emerald-300">
                      Connected
                    </span>
                  </>
                )}
                {connectionState === 'disconnected' && (
                  <>
                    <XCircle className="h-5 w-5 text-rose-400" />
                    <span className="text-lg font-medium text-rose-300">
                      Disconnected
                    </span>
                  </>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={() => void checkBackendHealth()}
              disabled={connectionState === 'checking'}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-700 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
            >
              <RefreshCw
                className={`h-4 w-4 ${connectionState === 'checking' ? 'animate-spin' : ''}`}
              />
              Refresh
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 border-t border-slate-800 pt-4 text-sm">
            <div>
              <p className="text-slate-500 text-xs">Endpoint</p>
              <p className="font-mono text-slate-300 mt-1 break-all">
                {API_BASE_URL}/health
              </p>
            </div>
            <div>
              <p className="text-slate-500 text-xs">Service Version</p>
              <p className="text-slate-200 mt-1">{health ? `v${health.version}` : '—'}</p>
            </div>
            <div>
              <p className="text-slate-500 text-xs">Environment</p>
              <p className="text-slate-200 mt-1 capitalize">
                {health ? health.environment : '—'}
              </p>
            </div>
            <div>
              <p className="text-slate-500 text-xs">Last Checked</p>
              <p className="text-slate-200 mt-1">{lastChecked ?? '—'}</p>
            </div>
          </div>

          {errorMessage && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
              {errorMessage}. Ensure the FastAPI backend is running on{' '}
              <span className="font-mono">{API_BASE_URL}</span>.
            </div>
          )}
        </section>

        {/* RAG Module Status card */}
        <section
          aria-label="RAG module status"
          className="rounded-xl border border-slate-800 bg-slate-900/60 p-6 space-y-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <h3 className="text-sm font-medium uppercase tracking-wider text-slate-400">
                RAG Policy Engine Status
              </h3>
              <div className="flex items-center gap-2.5 pt-1">
                {ragStats ? (
                  <>
                    <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                    <span className="text-lg font-medium text-emerald-300">
                      Ready
                    </span>
                  </>
                ) : (
                  <>
                    <XCircle className="h-5 w-5 text-slate-500" />
                    <span className="text-lg font-medium text-slate-300">
                      Unavailable
                    </span>
                  </>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={() => void handleIngestPolicies()}
              disabled={ingestState === 'ingesting' || connectionState !== 'connected'}
              className="inline-flex items-center gap-2 rounded-lg border border-indigo-500/40 bg-indigo-600/90 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
            >
              {ingestState === 'ingesting' ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Upload className="h-4 w-4" />
              )}
              {ingestState === 'ingesting' ? 'Ingesting...' : 'Ingest Policies'}
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 border-t border-slate-800 pt-4 text-sm">
            <div>
              <p className="text-slate-500 text-xs">Indexed Documents</p>
              <p className="text-slate-100 font-semibold mt-1">
                {ragStats ? ragStats.indexed_documents : '—'}
              </p>
            </div>
            <div>
              <p className="text-slate-500 text-xs">Indexed Chunks</p>
              <p className="text-slate-100 font-semibold mt-1">
                {ragStats ? ragStats.total_chunks : '—'}
              </p>
            </div>
            <div>
              <p className="text-slate-500 text-xs">Embedding Model</p>
              <p className="font-mono text-xs text-slate-300 mt-1 break-all">
                {ragStats ? ragStats.embedding_model : '—'}
              </p>
            </div>
            <div>
              <p className="text-slate-500 text-xs">Groq Generation</p>
              <p className="text-slate-200 mt-1">
                {ragStats
                  ? ragStats.groq_configured
                    ? 'Configured'
                    : 'Not configured'
                  : '—'}
              </p>
            </div>
          </div>

          {ragStatsError && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-200">
              {ragStatsError}
            </div>
          )}

          {ingestMessage && (
            <div
              className={`rounded-lg border px-4 py-3 text-sm ${
                ingestState === 'success'
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                  : 'border-rose-500/30 bg-rose-500/10 text-rose-200'
              }`}
            >
              {ingestMessage}
            </div>
          )}
        </section>

        {/* Voice & Text Assistant (Phase 6) */}
        <VoiceAssistant apiBaseUrl={API_BASE_URL} />

        {/* Capabilities Overview */}
        <section className="space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-medium uppercase tracking-wider text-slate-400">
              System Capabilities
            </h3>
            <span className="text-xs text-slate-500">
              Interactive chat interface scheduled for a future phase
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {CAPABILITIES.map(({ title, description, icon: Icon, status }) => (
              <div
                key={title}
                className="rounded-xl border border-slate-800/90 bg-slate-900/40 p-5 space-y-2.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="h-8 w-8 rounded-lg bg-slate-800 flex items-center justify-center text-indigo-400">
                    <Icon className="h-4 w-4" />
                  </div>
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                      status === 'Implemented'
                        ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                        : 'bg-slate-800/90 border-slate-700/80 text-slate-400'
                    }`}
                  >
                    {status}
                  </span>
                </div>
                <h4 className="text-sm font-semibold text-slate-100">{title}</h4>
                <p className="text-xs leading-relaxed text-slate-400">{description}</p>
              </div>
            ))}
          </div>
        </section>
      </main>

      {/* Footer */}
      <footer className="border-t border-slate-800/80 py-5">
        <div className="max-w-5xl mx-auto px-6 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
          <span>NexusDesk AI &mdash; Phase 6 Voice Interface</span>
          <span>FastAPI &middot; ChromaDB &middot; PostgreSQL 16 &middot; React</span>
        </div>
      </footer>
    </div>
  );
}
