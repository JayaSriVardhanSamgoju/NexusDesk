export type VoiceState =
  | 'idle'
  | 'requesting_permission'
  | 'listening'
  | 'transcript_ready'
  | 'processing'
  | 'speaking'
  | 'error';

export type SupportedLanguageCode = 'en-IN' | 'en-US' | 'te-IN';

export interface LanguageOption {
  code: SupportedLanguageCode;
  label: string;
}

export const SUPPORTED_LANGUAGES: readonly LanguageOption[] = [
  { code: 'en-IN', label: 'English (India)' },
  { code: 'en-US', label: 'English (US)' },
  { code: 'te-IN', label: 'Telugu (India)' },
] as const;

export interface AgentSource {
  source_type?: 'policy_rag' | 'employee_mcp' | string;
  document?: string;
  policy_id?: string;
  section?: string;
  tool?: string;
  employee_id?: string | null;
  ticket_id?: string | null;
}

export interface GuardrailMetadata {
  request_id: string;
  input_allowed: boolean;
  input_reason_code: string;
  input_risk_level: string;
  pii_redacted_in_input: boolean;
  input_redacted_types: string[];
  output_safe: boolean;
  output_reason_code?: string | null;
  pii_redacted_in_output: boolean;
  output_redacted_types: string[];
  credential_leak_blocked: boolean;
}

export interface AgentQueryResponse {
  conversation_id: string;
  intent: string;
  route: string;
  answer: string;
  status: string;
  sources: AgentSource[];
  guardrails: GuardrailMetadata;
  ticket_draft?: Record<string, unknown> | null;
}

export interface SpeechRecognitionAlternativeLike {
  transcript: string;
  confidence?: number;
}

export interface SpeechRecognitionResultLike {
  isFinal: boolean;
  length: number;
  [index: number]: SpeechRecognitionAlternativeLike;
}

export interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: {
    length: number;
    [index: number]: SpeechRecognitionResultLike;
  };
}

export interface SpeechRecognitionErrorEventLike {
  error: string;
  message?: string;
}

export interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onstart: (() => void) | null;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

export interface SpeechRecognitionConstructorLike {
  new (): SpeechRecognitionLike;
}
