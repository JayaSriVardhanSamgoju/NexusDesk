import { Volume2, VolumeX } from 'lucide-react';
import {
  SUPPORTED_LANGUAGES,
  type SupportedLanguageCode,
} from '../../types/voice';
import { MAX_SPEECH_RATE, MIN_SPEECH_RATE } from '../../utils/speech';

interface VoiceControlsProps {
  language: SupportedLanguageCode;
  onLanguageChange: (lang: SupportedLanguageCode) => void;
  synthesisSupported: boolean;
  voices: SpeechSynthesisVoice[];
  selectedVoiceURI: string;
  onVoiceChange: (uri: string) => void;
  speechRate: number;
  onSpeechRateChange: (rate: number) => void;
  canSpeak: boolean;
  isSpeaking: boolean;
  onSpeak: () => void;
  onStopSpeaking: () => void;
  voiceUnavailableWarning: string | null;
}

export function VoiceControls({
  language,
  onLanguageChange,
  synthesisSupported,
  voices,
  selectedVoiceURI,
  onVoiceChange,
  speechRate,
  onSpeechRateChange,
  canSpeak,
  isSpeaking,
  onSpeak,
  onStopSpeaking,
  voiceUnavailableWarning,
}: VoiceControlsProps) {
  return (
    <div className="space-y-3 border-t border-slate-800 pt-4">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="space-y-1">
          <label
            htmlFor="voice-language-select"
            className="block text-xs font-medium text-slate-400"
          >
            Language
          </label>
          <select
            id="voice-language-select"
            value={language}
            onChange={(e) => onLanguageChange(e.target.value as SupportedLanguageCode)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 focus:border-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50"
          >
            {SUPPORTED_LANGUAGES.map((lang) => (
              <option key={lang.code} value={lang.code}>
                {lang.label} ({lang.code})
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1">
          <label
            htmlFor="voice-select"
            className="block text-xs font-medium text-slate-400"
          >
            Browser Voice (TTS)
          </label>
          <select
            id="voice-select"
            value={selectedVoiceURI}
            onChange={(e) => onVoiceChange(e.target.value)}
            disabled={!synthesisSupported || voices.length === 0}
            className="w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3 py-2 text-xs text-slate-100 focus:border-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50 disabled:opacity-50"
          >
            {voices.length === 0 ? (
              <option value="">No browser voices available</option>
            ) : (
              voices.map((voice) => (
                <option key={voice.voiceURI} value={voice.voiceURI}>
                  {voice.name} ({voice.lang})
                </option>
              ))
            )}
          </select>
        </div>

        <div className="space-y-1">
          <label
            htmlFor="voice-rate-range"
            className="block text-xs font-medium text-slate-400"
          >
            Speech Rate ({speechRate.toFixed(1)}x)
          </label>
          <input
            id="voice-rate-range"
            type="range"
            min={MIN_SPEECH_RATE}
            max={MAX_SPEECH_RATE}
            step={0.1}
            value={speechRate}
            onChange={(e) => onSpeechRateChange(parseFloat(e.target.value))}
            disabled={!synthesisSupported}
            className="w-full accent-indigo-500 mt-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400"
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={onSpeak}
          disabled={!synthesisSupported || !canSpeak || isSpeaking}
          aria-label="Speak response aloud"
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-100 transition hover:bg-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
        >
          <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
          Speak Response
        </button>

        <button
          type="button"
          onClick={onStopSpeaking}
          disabled={!synthesisSupported || !isSpeaking}
          aria-label="Stop speaking"
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-100 transition hover:bg-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
        >
          <VolumeX className="h-3.5 w-3.5" aria-hidden="true" />
          Stop Speaking
        </button>
      </div>

      {voiceUnavailableWarning && (
        <p className="text-xs text-amber-200">{voiceUnavailableWarning}</p>
      )}
    </div>
  );
}
