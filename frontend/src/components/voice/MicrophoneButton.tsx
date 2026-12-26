import { Mic, MicOff, Square } from 'lucide-react';

interface MicrophoneButtonProps {
  supported: boolean;
  isListening: boolean;
  isRequesting: boolean;
  disabled: boolean;
  onStart: () => void;
  onStop: () => void;
}

export function MicrophoneButton({
  supported,
  isListening,
  isRequesting,
  disabled,
  onStart,
  onStop,
}: MicrophoneButtonProps) {
  const handleClick = () => {
    if (isListening || isRequesting) {
      onStop();
    } else {
      onStart();
    }
  };

  if (!supported) {
    return (
      <button
        type="button"
        disabled
        aria-label="Speech recognition is not supported in this browser"
        className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800/60 px-4 py-2.5 text-sm font-medium text-slate-400 cursor-not-allowed"
      >
        <MicOff className="h-4 w-4" aria-hidden="true" />
        Voice Unavailable
      </button>
    );
  }

  return (
    <button
      type="button"
      onClick={handleClick}
      disabled={disabled && !isListening && !isRequesting}
      aria-pressed={isListening}
      aria-label={isListening ? 'Stop listening' : 'Start voice input'}
      className={`inline-flex items-center gap-2 rounded-lg border px-4 py-2.5 text-sm font-medium transition cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:opacity-50 disabled:cursor-not-allowed ${
        isListening
          ? 'border-rose-500/60 bg-rose-600 text-white hover:bg-rose-500'
          : 'border-indigo-500/50 bg-indigo-600 text-white hover:bg-indigo-500'
      }`}
    >
      {isListening || isRequesting ? (
        <>
          <Square className="h-4 w-4 fill-current" aria-hidden="true" />
          Stop Listening
        </>
      ) : (
        <>
          <Mic className="h-4 w-4" aria-hidden="true" />
          Start Speaking
        </>
      )}
    </button>
  );
}
