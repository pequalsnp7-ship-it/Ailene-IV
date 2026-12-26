# AILENE IV Gemini voice assistant

The dashboard at `/` provides a text conversation with Gemini and optional browser microphone/speech output.

- `POST /api/voice/chat` accepts `message` and up to 12 prior turns.
- The Gemini API key is read only from the server environment as `GEMINI_API_KEY`.
- The browser uses Web Speech API recognition where available and SpeechSynthesis for spoken replies.
- Browser speech recognition support varies; some browsers require HTTPS and microphone permission.
- This is request/response voice interaction, not Gemini Live real-time audio streaming.
- Voice is read-only. It cannot start/stop execution, approve a trade, sign, or broadcast transactions.
- No audio is sent to the Gemini endpoint in this first version; recognized text is sent to Gemini.
- Conversation history is held in the page session and sent with each request; it is not persisted server-side.
- The dashboard control endpoints remain unauthenticated in this development scaffold. Do not expose it publicly without authentication and authorization.
