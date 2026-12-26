import type {
  SpeechRecognitionConstructorLike,
  SupportedLanguageCode,
} from '../types/voice';

export const MIN_SPEECH_RATE = 0.7;
export const MAX_SPEECH_RATE = 1.5;
export const DEFAULT_SPEECH_RATE = 1.0;

export function getSpeechRecognitionConstructor(): SpeechRecognitionConstructorLike | null {
  if (typeof window === 'undefined') {
    return null;
  }
  const win = window as unknown as {
    SpeechRecognition?: SpeechRecognitionConstructorLike;
    webkitSpeechRecognition?: SpeechRecognitionConstructorLike;
  };
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

export function isSpeechRecognitionSupported(): boolean {
  return getSpeechRecognitionConstructor() !== null;
}

export function isSpeechSynthesisSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    'speechSynthesis' in window &&
    typeof window.speechSynthesis?.speak === 'function' &&
    typeof window.SpeechSynthesisUtterance !== 'undefined'
  );
}

export function clampSpeechRate(rate: number): number {
  if (Number.isNaN(rate)) {
    return DEFAULT_SPEECH_RATE;
  }
  return Math.min(MAX_SPEECH_RATE, Math.max(MIN_SPEECH_RATE, Number(rate.toFixed(1))));
}

export function findMatchingVoice(
  voices: SpeechSynthesisVoice[],
  lang: SupportedLanguageCode
): SpeechSynthesisVoice | null {
  if (!voices.length) {
    return null;
  }
  const normalizedTarget = lang.toLowerCase();
  const exact = voices.find((voice) => voice.lang.toLowerCase() === normalizedTarget);
  if (exact) {
    return exact;
  }
  const baseLang = normalizedTarget.split('-')[0];
  return (
    voices.find((voice) => voice.lang.toLowerCase().startsWith(`${baseLang}-`)) ??
    voices.find((voice) => voice.lang.toLowerCase() === baseLang) ??
    null
  );
}

export function mapRecognitionError(errorCode: string): string {
  switch (errorCode) {
    case 'not-allowed':
    case 'service-not-allowed':
      return 'Microphone permission was denied. Allow microphone access in your browser settings or type your question below.';
    case 'audio-capture':
      return 'No microphone was detected or it is unavailable. Please check your audio device or use text input.';
    case 'no-speech':
      return 'No speech was detected. Please try speaking again or type your question below.';
    case 'network':
      return 'Speech recognition failed due to a network error. Please try again or use text input.';
    case 'language-not-supported':
      return 'The selected language is not supported for speech recognition in this browser.';
    case 'aborted':
      return 'Speech recognition was cancelled.';
    default:
      return 'Speech recognition encountered an error. You can retry or enter your question manually.';
  }
}
