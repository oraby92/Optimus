import { describe, expect, it } from 'vitest';
import { changedSpeechSettings, DEFAULT_SPEECH_SETTINGS } from './api';

describe('changedSpeechSettings', () => {
  it('omits unchanged legacy language and voice speed values', () => {
    const original = {
      ...DEFAULT_SPEECH_SETTINGS,
      language: 'hi',
      voice_speed: 1.5,
    };

    expect(changedSpeechSettings(
      { ...original, backend: 'deepgram' },
      original,
    )).toEqual({ backend: 'deepgram' });
  });

  it('returns an empty patch when nothing changed', () => {
    expect(changedSpeechSettings(
      DEFAULT_SPEECH_SETTINGS,
      DEFAULT_SPEECH_SETTINGS,
    )).toEqual({});
  });
});
