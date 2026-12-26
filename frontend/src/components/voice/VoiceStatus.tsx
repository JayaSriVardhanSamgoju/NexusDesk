import { AlertCircle, CheckCircle2, Loader2, Mic, Volume2 } from 'lucide-react';
import type { VoiceState } from '../../types/voice';

interface VoiceStatusProps {
  state: VoiceState;
  errorMessage: string | null;
  noticeMessage?: string | null;
}

const STATE_LABELS: Record<VoiceState, string> = {
  idle: 'Ready',
  requesting_permission: 'Requesting microphone permission...',
  listening: 'Listening... speak your question',
  transcript_ready: 'Transcript ready — review and submit',
  processing: 'Sending to guarded NexusDesk agent...',
  speaking: 'Speaking response...',
  error: 'Attention required',
};

export function VoiceStatus({ state, errorMessage, noticeMessage }: VoiceStatusProps) {
  return (
    <div className="space-y-2.5">
      <div
        role="status"
        aria-live="polite"
        className="inline-flex items-center gap-2 rounded-full border border-slate-700/80 bg-slate-900 px-3 py-1 text-xs font-medium text-slate-200"
      >
        {state === 'idle' && (
          <CheckCircle2 className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
        )}
        {(state === 'requesting_permission' || state === 'processing') && (
          <Loader2
            className="h-3.5 w-3.5 text-indigo-400 animate-spin"
            aria-hidden="true"
          />
        )}
        {state === 'listening' && (
          <span className="relative flex h-2.5 w-2.5" aria-hidden="true">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-rose-400 opacity-75" />
            <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-rose-500" />
          </span>
        )}
        {state === 'transcript_ready' && (
          <Mic className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
        )}
        {state === 'speaking' && (
          <Volume2 className="h-3.5 w-3.5 text-indigo-400" aria-hidden="true" />
        )}
        {state === 'error' && (
          <AlertCircle className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
        )}
        <span>{STATE_LABELS[state]}</span>
      </div>

      {errorMessage && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200"
        >
          {errorMessage}
        </div>
      )}

      {noticeMessage && !errorMessage && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
          {noticeMessage}
        </div>
      )}
    </div>
  );
}
