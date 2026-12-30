package com.ultron.phone

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RecognitionRulesTest {
    @Test fun rejectsLowConfidenceNoise() {
        assertFalse(RecognitionRules.accept("stop", 0.2f))
        assertFalse(RecognitionRules.accept("Ultron", 0.59f))
    }

    @Test fun acceptsConfidentSpeech() {
        assertTrue(RecognitionRules.accept("Ultron", 0.6f))
        assertTrue(RecognitionRules.accept("What time is it?", 0.9f))
    }

    @Test fun recognizersWithoutScoresKeepWorking() {
        assertTrue(RecognitionRules.accept("Ultron", null))
        assertTrue(RecognitionRules.accept("Ultron", -1f))
        assertFalse(RecognitionRules.accept("  ", null))
    }
}
