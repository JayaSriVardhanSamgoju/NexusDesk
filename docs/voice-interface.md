# NexusDesk AI — Browser Voice Interface (Phase 6)

> **Status:** Implemented using browser-native APIs with zero paid speech dependencies and zero backend bypasses.

## Browser APIs Used

- **Speech-to-Text (STT):** Browser Web Speech API (`SpeechRecognition` or `webkitSpeechRecognition`).
- **Text-to-Speech (TTS):** Browser `SpeechSynthesis` API (`SpeechSynthesisUtterance`).
- **No paid APIs / no API keys:** Speech runs through browser-provided capabilities only. If either API is absent, the UI disables unavailable controls and keeps manual text input and readable response output active.

## Supported Browser Considerations & Languages

- **Best support:** Chromium-based desktop browsers (Google Chrome, Microsoft Edge). Firefox and Safari have partial or unavailable `SpeechRecognition` support.
- **Language options:**
  - `en-IN` — English (India)
  - `en-US` — English (US)
  - `te-IN` — Telugu (India)
- **Important limitation:** Telugu (`te-IN`) speech recognition and synthesis depend entirely on the browser and operating system's installed voice packs. When no matching voice is available, NexusDesk AI clearly notifies the user and leaves the full text response readable.

## Voice State Machine

`idle` → `requesting_permission` → `listening` → `transcript_ready` → `processing` → `idle` / `speaking` / `error`

- Never auto-submits interim transcripts.
- Never listens continuously after a turn finishes.
- Stops recognition and cancels active speech synthesis on component unmount or new request.
- Prevents duplicate submissions while a request is in flight.

## Guardrail Integration & Privacy

- **Guarded path only:** Every spoken or typed query is sent as plain text to the existing **`POST /api/v1/agent/query`** endpoint (with optional explicit `employee_id` and session `conversation_id`).
- **No unguarded voice route:** Phase 5 input validation, prompt injection detection, PII redaction, scope enforcement, and output sanitization run on every request.
- **Privacy measures:**
  - Raw audio is **never** recorded, stored, or uploaded to the backend.
  - Transcripts are **never** logged to the browser console or persisted in `localStorage`/`sessionStorage`.
  - No employee ID is invented automatically.

## Testing Locally

1. Run the backend (or Docker Compose stack) on `http://localhost:8000`.
2. Run the frontend (`cd frontend && npm run dev`) and open `http://localhost:5173`.
3. Click **Start Speaking**, grant microphone permission in the browser prompt, speak your question, review/edit the transcript, then click **Submit**.
4. Optionally click **Speak Response** to play the validated response aloud, or adjust language, voice, and speech rate (`0.7x`–`1.5x`).
5. Automated frontend tests (with mocked browser speech APIs): `cd frontend && npm test`.
