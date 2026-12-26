import { Send, Trash2 } from 'lucide-react';

interface SpeechTranscriptProps {
  transcript: string;
  interimTranscript: string;
  employeeId: string;
  isProcessing: boolean;
  isListening: boolean;
  audioLevel?: number;
  onTranscriptChange: (value: string) => void;
  onEmployeeIdChange: (value: string) => void;
  onSubmit: () => void;
  onClear: () => void;
}

export function SpeechTranscript({
  transcript,
  interimTranscript,
  employeeId,
  isProcessing,
  isListening,
  audioLevel = 0,
  onTranscriptChange,
  onEmployeeIdChange,
  onSubmit,
  onClear,
}: SpeechTranscriptProps) {
  const canSubmit = transcript.trim().length > 0 && !isProcessing && !isListening;
  const displayedValue = isListening && interimTranscript
    ? `${transcript}${transcript ? ' ' : ''}${interimTranscript}`.trim()
    : transcript;

  return (
    <div className="space-y-3">
      {isListening && (
        <div
          aria-live="polite"
          className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 space-y-2"
        >
          <div className="flex items-center justify-between gap-3 text-xs text-rose-200">
            <span className="font-medium">
              Microphone active — speak now (words appear live below; review before submitting)
            </span>
            <span className="font-mono tabular-nums text-[11px] text-rose-300">
              Mic level: {Math.round(audioLevel)}%
            </span>
          </div>
          <div className="h-1.5 w-full rounded-full bg-slate-900/90 overflow-hidden">
            <div
              className="h-full bg-gradient-to-r from-emerald-400 via-indigo-400 to-rose-400 transition-all duration-75"
              style={{ width: `${Math.min(100, Math.max(0, audioLevel))}%` }}
            />
          </div>
        </div>
      )}

      {interimTranscript && (
        <div
          aria-live="polite"
          className="rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-3.5 py-2 text-xs text-indigo-200 italic"
        >
          Live preview (review before sending): {interimTranscript}
        </div>
      )}

      <div className="space-y-1.5">
        <label
          htmlFor="voice-transcript-input"
          className="block text-xs font-medium text-slate-300"
        >
          Question / Editable Transcript
        </label>
        <textarea
          id="voice-transcript-input"
          rows={3}
          value={displayedValue}
          onChange={(e) => onTranscriptChange(e.target.value)}
          disabled={isProcessing}
          readOnly={isListening}
          placeholder="Speak using the microphone or type your HR/IT question here..."
          className="w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3.5 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50 disabled:opacity-60"
        />
      </div>

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="w-full sm:w-52 space-y-1">
          <label
            htmlFor="voice-employee-id-input"
            className="block text-xs font-medium text-slate-400"
          >
            Employee ID (optional)
          </label>
          <input
            id="voice-employee-id-input"
            type="text"
            value={employeeId}
            onChange={(e) => onEmployeeIdChange(e.target.value)}
            disabled={isProcessing}
            placeholder="e.g., EMP001"
            maxLength={20}
            className="w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50 disabled:opacity-60"
          />
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onClear}
            disabled={isProcessing || (!transcript && !interimTranscript && !employeeId)}
            aria-label="Clear transcript"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
            Clear
          </button>

          <button
            type="button"
            onClick={onSubmit}
            disabled={!canSubmit}
            aria-label="Submit question to guarded agent"
            className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-emerald-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
          >
            <Send className="h-4 w-4" aria-hidden="true" />
            {isProcessing ? 'Submitting...' : 'Submit'}
          </button>
        </div>
      </div>
    </div>
  );
}
