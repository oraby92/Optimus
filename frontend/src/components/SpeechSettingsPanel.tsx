import { useEffect, useRef, useState } from 'react';
import {
  changedSpeechSettings,
  DEFAULT_SPEECH_SETTINGS,
  getElevenLabsCatalog,
  getElevenLabsKeyStatus,
  getSpeechSettings,
  saveElevenLabsApiKey,
  setSpeechSettings,
  type SpeechSettings,
} from '../lib/api';
import type { Settings } from '../pages/UltronPage';

type Props = {
  engine: Settings['engine'];
  elevenLabsVoiceId: string;
  onElevenLabsVoiceIdChange: (voiceId: string) => void;
  elevenLabsModel: string;
  onElevenLabsModelChange: (model: string) => void;
};

export function SpeechSettingsPanel({
  engine,
  elevenLabsVoiceId,
  onElevenLabsVoiceIdChange,
  elevenLabsModel,
  onElevenLabsModelChange,
}: Props) {
  const [speech, setSpeech] = useState<SpeechSettings>(DEFAULT_SPEECH_SETTINGS);
  const originalSpeech = useRef<SpeechSettings>(DEFAULT_SPEECH_SETTINGS);
  const [key, setKey] = useState('');
  const [keyConfigured, setKeyConfigured] = useState(false);
  const [catalog, setCatalog] = useState<Awaited<ReturnType<typeof getElevenLabsCatalog>> | null>(null);
  const [busy, setBusy] = useState(true);
  const [message, setMessage] = useState('');

  useEffect(() => {
    let active = true;
    Promise.all([getSpeechSettings(), getElevenLabsKeyStatus()])
      .then(([settings, configured]) => {
        if (!active) return;
        originalSpeech.current = settings;
        setSpeech(settings);
        setKeyConfigured(configured);
      })
      .catch((error: unknown) => {
        if (active) setMessage(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const saveSettings = async () => {
    setBusy(true);
    setMessage('');
    try {
      await setSpeechSettings(changedSpeechSettings(speech, originalSpeech.current));
      originalSpeech.current = speech;
      setMessage('Speech settings saved.');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const saveKey = async () => {
    setBusy(true);
    setMessage('');
    try {
      await saveElevenLabsApiKey(key);
      setKey('');
      setKeyConfigured(true);
      const available = await getElevenLabsCatalog();
      setCatalog(available);
      setMessage(`Connected to ElevenLabs: ${available.voices.length} voices, ${available.models.length} models.`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const testConnection = async () => {
    setBusy(true);
    setMessage('');
    try {
      const available = await getElevenLabsCatalog();
      setCatalog(available);
      setMessage(`Connected to ElevenLabs: ${available.voices.length} voices, ${available.models.length} models.`);
    } catch (error) {
      setCatalog(null);
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <fieldset className="ultron-speech-settings">
      <legend>Speech models</legend>
      <label>
        Recognition provider
        <select
          value={speech.backend}
          onChange={(event) => setSpeech((current) => ({ ...current, backend: event.target.value as SpeechSettings['backend'] }))}
          disabled={busy}
        >
          <option value="auto">Automatic</option>
          <option value="faster-whisper">Local Whisper</option>
          <option value="openai">OpenAI Whisper</option>
          <option value="deepgram">Deepgram</option>
        </select>
      </label>
      {speech.backend === 'auto' && (
        <small>Automatic may send your voice audio to a configured cloud provider if local transcription is unavailable.</small>
      )}
      {speech.backend === 'openai' && (
        <small>Your voice audio is sent to OpenAI for transcription.</small>
      )}
      {speech.backend === 'deepgram' && (
        <small>Your voice audio is sent to Deepgram for transcription.</small>
      )}
      <label>
        Whisper model
        <select
          value={speech.model}
          onChange={(event) => setSpeech((current) => ({ ...current, model: event.target.value as SpeechSettings['model'] }))}
          disabled={busy || speech.backend !== 'faster-whisper'}
        >
          <option value="tiny">Tiny (fast)</option>
          <option value="base">Base</option>
          <option value="small">Small</option>
          <option value="medium">Medium</option>
          <option value="large-v3">Large v3 (most accurate)</option>
        </select>
      </label>
      <button type="button" onClick={() => void saveSettings()} disabled={busy}>
        Save speech models
      </button>
      {engine === 'elevenlabs' && (
        <>
          <label>
            ElevenLabs model
            <select
              value={elevenLabsModel}
              onChange={(event) => onElevenLabsModelChange(event.target.value)}
            >
              {!catalog?.models.some((model) => model.model_id === elevenLabsModel) && (
                <option value={elevenLabsModel}>{elevenLabsModel} (current)</option>
              )}
              {catalog?.models.map((model) => (
                <option key={model.model_id} value={model.model_id}>{model.name} · {model.model_id}</option>
              ))}
            </select>
          </label>
          <label>
            Available ElevenLabs voices
            <select
              value=""
              onChange={(event) => {
                if (event.target.value) onElevenLabsVoiceIdChange(event.target.value);
              }}
              disabled={!catalog}
            >
              <option value="">{catalog ? 'Choose a voice' : 'Test connection to load voices'}</option>
              {catalog?.voices.map((voice) => (
                <option key={voice.voice_id} value={voice.voice_id}>{voice.name} · {voice.voice_id}</option>
              ))}
            </select>
          </label>
          <label>
            ElevenLabs voice ID
            <input
              value={elevenLabsVoiceId}
              onChange={(event) => onElevenLabsVoiceIdChange(event.target.value)}
              maxLength={128}
            />
          </label>
          <label>
            ElevenLabs API key {keyConfigured ? '(configured)' : '(not set)'}
            <input
              type="password"
              value={key}
              onChange={(event) => setKey(event.target.value)}
              autoComplete="new-password"
              placeholder={keyConfigured ? 'Enter a new key to replace it' : 'Paste API key'}
            />
          </label>
          <button type="button" onClick={() => void saveKey()} disabled={busy || !key.trim()}>
            Save ElevenLabs key
          </button>
          <button type="button" onClick={() => void testConnection()} disabled={busy || !keyConfigured}>
            Test connection and load voices
          </button>
          <small>Connection: {catalog ? 'verified' : keyConfigured ? 'not verified' : 'API key required'}</small>
        </>
      )}
      <small aria-live="polite">{message}</small>
    </fieldset>
  );
}
