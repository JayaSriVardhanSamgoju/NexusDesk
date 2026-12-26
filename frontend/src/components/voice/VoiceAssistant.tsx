import { useCallback, useEffect, useRef, useState } from 'react';
import { ShieldAlert, ShieldCheck } from 'lucide-react';
import type {
  AgentQueryResponse,
  SpeechRecognitionLike,
  SupportedLanguageCode,
  VoiceState,
} from '../../types/voice';
import {
  DEFAULT_SPEECH_RATE,
  clampSpeechRate,
  findMatchingVoice,
  getSpeechRecognitionConstructor,
  isSpeechSynthesisSupported,
  mapRecognitionError,
} from '../../utils/speech';
import { MicrophoneButton } from './MicrophoneButton';
import { SpeechTranscript } from './SpeechTranscript';
import { VoiceControls } from './VoiceControls';
import { VoiceStatus } from './VoiceStatus';

interface VoiceAssistantProps {
  apiBaseUrl: string;
}

export function VoiceAssistant({ apiBaseUrl }: VoiceAssistantProps) {
  const [voiceState, setVoiceState] = useState<VoiceState>('idle');
  const [transcript, setTranscript] = useState('');
  const [interimTranscript, setInterimTranscript] = useState('');
  const [employeeId, setEmployeeId] = useState('');
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [language, setLanguage] = useState<SupportedLanguageCode>('en-IN');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [noticeMessage, setNoticeMessage] = useState<string | null>(null);
  const [response, setResponse] = useState<AgentQueryResponse | null>(null);

  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [selectedVoiceURI, setSelectedVoiceURI] = useState('');
  const [speechRate, setSpeechRate] = useState(DEFAULT_SPEECH_RATE);
  const [audioLevel, setAudioLevel] = useState(0);

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const inFlightRef = useRef(false);
  const finalBufferRef = useRef('');
  const baseTranscriptRef = useRef('');
  const pendingInterimRef = useRef('');
  const sessionCapturedTextRef = useRef(false);
  const micStreamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const meterFrameRef = useRef<number | null>(null);

  const recognitionSupported = getSpeechRecognitionConstructor() !== null;
  const synthesisSupported = isSpeechSynthesisSupported();

  const stopAudioMeter = useCallback(() => {
    if (meterFrameRef.current !== null) {
      cancelAnimationFrame(meterFrameRef.current);
      meterFrameRef.current = null;
    }
    if (micStreamRef.current) {
      micStreamRef.current.getTracks().forEach((track) => track.stop());
      micStreamRef.current = null;
    }
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => undefined);
      audioCtxRef.current = null;
    }
    setAudioLevel(0);
  }, []);

  const startAudioMeter = useCallback(async () => {
    if (
      typeof navigator === 'undefined' ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getUserMedia !== 'function' ||
      typeof AudioContext === 'undefined'
    ) {
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      micStreamRef.current = stream;
      const ctx = new AudioContext();
      audioCtxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);
      const data = new Uint8Array(analyser.frequencyBinCount);

      const tick = () => {
        if (!micStreamRef.current) {
          return;
        }
        analyser.getByteFrequencyData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i += 1) {
          sum += data[i];
        }
        const avg = sum / data.length;
        // Scale to 0..100 for responsive visual feedback (no audio recorded or stored).
        setAudioLevel(Math.min(100, Math.round((avg / 90) * 100)));
        meterFrameRef.current = requestAnimationFrame(tick);
      };
      meterFrameRef.current = requestAnimationFrame(tick);
    } catch {
      // Meter is purely a local visual aid; SpeechRecognition handles permission errors.
    }
  }, []);

  const commitPendingInterim = useCallback(() => {
    const pending = pendingInterimRef.current.trim();
    if (pending) {
      const merged = `${finalBufferRef.current} ${pending}`.replace(/\s+/g, ' ').trim();
      finalBufferRef.current = merged;
      pendingInterimRef.current = '';
      sessionCapturedTextRef.current = true;
      setTranscript(merged);
    }
    setInterimTranscript('');
  }, []);

  const stopSpeaking = useCallback(() => {
    if (synthesisSupported) {
      window.speechSynthesis.cancel();
    }
    setVoiceState((prev) => (prev === 'speaking' ? 'idle' : prev));
  }, [synthesisSupported]);

  const stopListening = useCallback(() => {
    const active = recognitionRef.current;
    if (active) {
      recognitionRef.current = null;
      try {
        active.stop();
      } catch {
        // Ignore stop errors if recognition already ended.
      }
    }
    stopAudioMeter();
    commitPendingInterim();
    setVoiceState((prev) => {
      if (prev === 'listening' || prev === 'requesting_permission') {
        return finalBufferRef.current.trim() ? 'transcript_ready' : 'idle';
      }
      return prev;
    });
  }, [commitPendingInterim, stopAudioMeter]);

  // Load browser speech synthesis voices safely when available.
  useEffect(() => {
    if (!synthesisSupported) {
      return;
    }

    const loadVoices = () => {
      const available = window.speechSynthesis.getVoices() ?? [];
      setVoices(available);
      if (available.length > 0) {
        const matched = findMatchingVoice(available, language);
        setSelectedVoiceURI((prev) => {
          if (matched) {
            return matched.voiceURI;
          }
          if (prev && available.some((v) => v.voiceURI === prev)) {
            return prev;
          }
          return available[0].voiceURI;
        });
      }
    };

    loadVoices();
    const synth = window.speechSynthesis;
    if (typeof synth.addEventListener === 'function') {
      synth.addEventListener('voiceschanged', loadVoices);
      return () => synth.removeEventListener('voiceschanged', loadVoices);
    }
    return undefined;
  }, [synthesisSupported, language]);

  // Cleanup recognition and speech synthesis on unmount.
  useEffect(() => {
    return () => {
      const active = recognitionRef.current;
      recognitionRef.current = null;
      if (active) {
        try {
          active.abort();
        } catch {
          // Safe cleanup.
        }
      }
      stopAudioMeter();
      if (isSpeechSynthesisSupported()) {
        window.speechSynthesis.cancel();
      }
    };
  }, [stopAudioMeter]);

  // Honest browser support notices.
  useEffect(() => {
    if (!recognitionSupported) {
      setNoticeMessage(
        'Speech recognition is not supported in this browser. You can still type your question below.'
      );
    } else if (!synthesisSupported) {
      setNoticeMessage(
        'Text-to-speech is not supported in this browser. Responses remain visible as text.'
      );
    } else {
      setNoticeMessage(null);
    }
  }, [recognitionSupported, synthesisSupported]);

  const matchingVoice = findMatchingVoice(voices, language);
  const voiceUnavailableWarning = !synthesisSupported
    ? 'Text-to-speech is unavailable in this browser; read the response text below.'
    : voices.length > 0 && !matchingVoice
      ? `No ${language} voice is installed in this browser${
          language === 'te-IN' ? ' (Telugu TTS varies by browser/OS).' : '.'
        } You can still read the response below.`
      : null;

  const startListening = useCallback(() => {
    const RecognitionCtor = getSpeechRecognitionConstructor();
    if (!RecognitionCtor) {
      setVoiceState('error');
      setErrorMessage(
        'Speech recognition is not supported in this browser. Please type your question manually.'
      );
      return;
    }

    stopSpeaking();
    setErrorMessage(null);
    setInterimTranscript('');
    pendingInterimRef.current = '';
    sessionCapturedTextRef.current = false;
    baseTranscriptRef.current = transcript.trim();
    finalBufferRef.current = transcript.trim();

    try {
      const recognition = new RecognitionCtor();
      recognition.lang = language;
      recognition.continuous = false;
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;

      recognition.onstart = () => {
        setVoiceState('listening');
        void startAudioMeter();
      };

      recognition.onresult = (event) => {
        let sessionFinal = '';
        let sessionInterim = '';
        // Rebuild full session transcript from index 0 to prevent duplicated/dropped phrases.
        for (let i = 0; i < event.results.length; i += 1) {
          const result = event.results[i];
          const text = result?.[0]?.transcript ?? '';
          if (result.isFinal) {
            sessionFinal += `${text} `;
          } else {
            sessionInterim += `${text} `;
          }
        }
        const cleanedFinal = sessionFinal.replace(/\s+/g, ' ').trim();
        const cleanedInterim = sessionInterim.replace(/\s+/g, ' ').trim();

        const mergedFinal = [baseTranscriptRef.current, cleanedFinal]
          .filter(Boolean)
          .join(' ')
          .replace(/\s+/g, ' ')
          .trim();

        finalBufferRef.current = mergedFinal;
        pendingInterimRef.current = cleanedInterim;
        if (cleanedFinal || cleanedInterim) {
          sessionCapturedTextRef.current = true;
        }
        setTranscript(mergedFinal);
        setInterimTranscript(cleanedInterim);
      };

      recognition.onerror = (event) => {
        recognitionRef.current = null;
        stopAudioMeter();
        commitPendingInterim();
        if (event.error === 'aborted') {
          setVoiceState((prev) => (prev === 'listening' ? 'idle' : prev));
          return;
        }
        setVoiceState('error');
        setErrorMessage(mapRecognitionError(event.error));
      };

      recognition.onend = () => {
        recognitionRef.current = null;
        stopAudioMeter();
        commitPendingInterim();
        setVoiceState((prev) => {
          if (prev === 'error' || prev === 'processing' || prev === 'speaking') {
            return prev;
          }
          if (!sessionCapturedTextRef.current && !finalBufferRef.current.trim()) {
            setErrorMessage(
              'No speech text was captured. Check that your browser microphone is not muted, try speaking clearly, or type your question below. (Note: Chrome/Edge speech recognition requires internet access.)'
            );
            return 'error';
          }
          return finalBufferRef.current.trim() ? 'transcript_ready' : 'idle';
        });
      };

      recognitionRef.current = recognition;
      setVoiceState('requesting_permission');
      recognition.start();
    } catch {
      recognitionRef.current = null;
      stopAudioMeter();
      setVoiceState('error');
      setErrorMessage(
        'Could not start microphone capture. Check browser permissions or type your question.'
      );
    }
  }, [commitPendingInterim, language, startAudioMeter, stopAudioMeter, stopSpeaking, transcript]);

  const submitQuestion = useCallback(
    async (confirmTicketCreation = false) => {
      const cleanedQuestion = transcript.trim();
      if (!cleanedQuestion) {
        setVoiceState('error');
        setErrorMessage('Please speak or type a question before submitting.');
        return;
      }
      if (inFlightRef.current) {
        return;
      }

      stopListening();
      stopSpeaking();
      inFlightRef.current = true;
      setErrorMessage(null);
      setVoiceState('processing');

      const payload: {
        question: string;
        employee_id?: string;
        conversation_id?: string;
        confirm_ticket_creation?: boolean;
      } = { question: cleanedQuestion };

      const cleanedEmpId = employeeId.trim().toUpperCase();
      if (cleanedEmpId) {
        payload.employee_id = cleanedEmpId;
      }
      if (conversationId) {
        payload.conversation_id = conversationId;
      }
      if (confirmTicketCreation) {
        payload.confirm_ticket_creation = true;
      }

      try {
        const normalizedBase = apiBaseUrl.replace(/\/$/, '');
        const res = await fetch(`${normalizedBase}/api/v1/agent/query`, {
          method: 'POST',
          headers: {
            Accept: 'application/json',
            'Content-Type': 'application/json',
          },
          body: JSON.stringify(payload),
        });

        if (!res.ok) {
          if (res.status === 422) {
            throw new Error(
              'Your request could not be validated. Check the question and employee ID format (e.g., EMP001).'
            );
          }
          throw new Error('The NexusDesk agent service is currently unavailable.');
        }

        const data: AgentQueryResponse = await res.json();
        setResponse(data);
        setConversationId(data.conversation_id);
        setVoiceState('idle');
      } catch (err) {
        setVoiceState('error');
        setErrorMessage(
          err instanceof Error && err.message
            ? err.message
            : 'Unable to reach the NexusDesk backend service.'
        );
      } finally {
        inFlightRef.current = false;
      }
    },
    [apiBaseUrl, conversationId, employeeId, stopListening, stopSpeaking, transcript]
  );

  const handleSubmit = useCallback(() => submitQuestion(false), [submitQuestion]);

  const handleClear = useCallback(() => {
    stopListening();
    stopSpeaking();
    finalBufferRef.current = '';
    baseTranscriptRef.current = '';
    pendingInterimRef.current = '';
    sessionCapturedTextRef.current = false;
    setTranscript('');
    setInterimTranscript('');
    setEmployeeId('');
    setErrorMessage(null);
    setVoiceState('idle');
  }, [stopListening, stopSpeaking]);

  const handleSpeak = useCallback(() => {
    if (!synthesisSupported || !response?.answer) {
      return;
    }
    if (!response.guardrails?.output_safe) {
      return;
    }

    window.speechSynthesis.cancel();
    setErrorMessage(null);

    try {
      const utterance = new window.SpeechSynthesisUtterance(response.answer);
      utterance.lang = language;
      utterance.rate = clampSpeechRate(speechRate);

      const chosenVoice =
        voices.find((v) => v.voiceURI === selectedVoiceURI) ?? matchingVoice;
      if (chosenVoice) {
        utterance.voice = chosenVoice;
      }

      utterance.onstart = () => setVoiceState('speaking');
      utterance.onend = () => setVoiceState('idle');
      utterance.onerror = () => {
        setVoiceState('error');
        setErrorMessage('Speech synthesis could not play this response. You can read it below.');
      };

      setVoiceState('speaking');
      window.speechSynthesis.speak(utterance);
    } catch {
      setVoiceState('error');
      setErrorMessage('Unable to start speech synthesis in this browser.');
    }
  }, [language, matchingVoice, response, selectedVoiceURI, speechRate, synthesisSupported, voices]);

  const isGuardrailBlocked =
    response?.status === 'blocked' || response?.guardrails?.input_allowed === false;
  const createdTicketSource = response?.sources.find(
    (src) => src.source_type === 'employee_mcp' && src.tool === 'create_support_ticket' && src.ticket_id
  );

  return (
    <section
      aria-label="Voice Assistant"
      className="rounded-xl border border-slate-800 bg-slate-900/60 p-6 space-y-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <h3 className="text-sm font-medium uppercase tracking-wider text-slate-400">
            Voice &amp; Text Assistant
          </h3>
          <p className="text-xs text-slate-400">
            Browser-native speech-to-text and text-to-speech. Audio is never uploaded or stored;
            only reviewed text is sent to <span className="font-mono">/api/v1/agent/query</span>.
          </p>
        </div>

        <MicrophoneButton
          supported={recognitionSupported}
          isListening={voiceState === 'listening'}
          isRequesting={voiceState === 'requesting_permission'}
          disabled={voiceState === 'processing'}
          onStart={startListening}
          onStop={stopListening}
        />
      </div>

      <VoiceStatus
        state={voiceState}
        errorMessage={errorMessage}
        noticeMessage={noticeMessage}
      />

      <SpeechTranscript
        transcript={transcript}
        interimTranscript={interimTranscript}
        employeeId={employeeId}
        isProcessing={voiceState === 'processing'}
        isListening={voiceState === 'listening' || voiceState === 'requesting_permission'}
        audioLevel={audioLevel}
        onTranscriptChange={(val) => {
          finalBufferRef.current = val;
          setTranscript(val);
          if (errorMessage) {
            setErrorMessage(null);
          }
          if (val.trim() && voiceState === 'idle') {
            setVoiceState('transcript_ready');
          }
        }}
        onEmployeeIdChange={setEmployeeId}
        onSubmit={() => void handleSubmit()}
        onClear={handleClear}
      />

      <VoiceControls
        language={language}
        onLanguageChange={setLanguage}
        synthesisSupported={synthesisSupported}
        voices={voices}
        selectedVoiceURI={selectedVoiceURI}
        onVoiceChange={setSelectedVoiceURI}
        speechRate={speechRate}
        onSpeechRateChange={(rate) => setSpeechRate(clampSpeechRate(rate))}
        canSpeak={Boolean(response?.answer && response.guardrails?.output_safe)}
        isSpeaking={voiceState === 'speaking'}
        onSpeak={handleSpeak}
        onStopSpeaking={stopSpeaking}
        voiceUnavailableWarning={voiceUnavailableWarning}
      />

      {response && (
        <div
          aria-label="Agent response"
          className={`rounded-lg border p-4 space-y-3 ${
            isGuardrailBlocked
              ? 'border-rose-500/40 bg-rose-500/10'
              : 'border-slate-700/80 bg-slate-950/70'
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 font-medium text-slate-200">
              {isGuardrailBlocked ? (
                <ShieldAlert className="h-4 w-4 text-rose-400" aria-hidden="true" />
              ) : (
                <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              )}
              Status: <span className="font-mono">{response.status}</span>
            </span>

            <span className="text-slate-400 font-mono">
              {response.intent} &rarr; {response.route}
            </span>
          </div>

          <p className="text-sm text-slate-100 whitespace-pre-line leading-relaxed">
            {response.answer}
          </p>

          {response.status === 'needs_confirmation' &&
            response.route === 'clarify_ticket_details' && (
              <div className="pt-1">
                <button
                  type="button"
                  onClick={() => void submitQuestion(true)}
                  disabled={voiceState === 'processing'}
                  className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white transition hover:bg-emerald-500 disabled:opacity-50 cursor-pointer"
                >
                  Confirm &amp; Create Mock Ticket
                </button>
              </div>
            )}

          {createdTicketSource && (
            <div className="inline-flex items-center gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs font-mono text-emerald-200">
              Confirmed Ticket ID: {createdTicketSource.ticket_id}
            </div>
          )}

          {(response.guardrails?.pii_redacted_in_input ||
            response.guardrails?.pii_redacted_in_output) && (
            <p className="text-xs text-amber-200">
              Sensitive PII was automatically redacted by security guardrails.
            </p>
          )}

          {response.sources.length > 0 && (
            <div className="border-t border-slate-800 pt-2.5 space-y-1">
              <p className="text-xs font-medium text-slate-400">Sources</p>
              <ul className="space-y-1 text-xs text-slate-300">
                {response.sources.map((src, idx) => (
                  <li key={`${src.source_type ?? 'src'}-${idx}`} className="font-mono">
                    {src.source_type === 'employee_mcp'
                      ? `[MCP] ${src.tool ?? 'tool'} (${src.employee_id ?? 'N/A'})`
                      : `[Policy] ${src.document ?? 'document'} (${src.policy_id ?? 'N/A'} — ${src.section ?? 'General'})`}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
