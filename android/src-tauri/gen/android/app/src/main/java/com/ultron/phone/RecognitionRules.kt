package com.ultron.phone

/** Ignore low-confidence guesses from background noise; some recognizers provide no score. */
object RecognitionRules {
    fun accept(text: String, confidence: Float?): Boolean =
        text.isNotBlank() && (confidence == null || confidence < 0f || confidence >= 0.6f)
}
