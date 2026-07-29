"""Split text into chunks that can be synthesized and played one after another.

Time-to-first-audio is what the listener actually feels, so the first chunk is
deliberately kept short — one sentence is usually enough — and later chunks are
allowed to grow. Longer chunks synthesize more efficiently per second of audio
and give Kokoro more context for prosody, and by the time they are needed there
is already audio playing to hide their cost.
"""

import re

FIRST_TARGET = 120
TARGET = 400
MAX = 600

# Split after sentence-ending punctuation, keeping any closing quote or bracket
# with the sentence it belongs to, and split at blank lines. The two lookbehinds
# are spelled out separately because Python's re requires them fixed-width.
_SENTENCE_END = re.compile(
    r'(?:(?<=[.!?…])|(?<=[.!?…][\'"’”)\]]))\s+'
    r'|\n\s*\n'
)


def _split_sentences(text):
    return [part.strip() for part in _SENTENCE_END.split(text) if part and part.strip()]


def _split_long(sentence):
    """Break a sentence that exceeds MAX at word boundaries.

    Kokoro degrades on very long inputs, and an over-long chunk would stall
    playback, so an unpunctuated wall of text still has to be cut somewhere.
    """
    words = sentence.split()
    pieces, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > MAX:
            pieces.append(current)
            current = word
        else:
            current = candidate
    if current:
        pieces.append(current)
    return pieces


def split_for_speech(text):
    """Return speakable chunks, small first then larger, preserving order."""
    sentences = []
    for sentence in _split_sentences(text):
        sentences.extend(_split_long(sentence) if len(sentence) > MAX else [sentence])

    chunks, current = [], ""
    for sentence in sentences:
        target = FIRST_TARGET if not chunks else TARGET
        candidate = f"{current} {sentence}".strip()
        if current and len(candidate) > target:
            chunks.append(current)
            current = sentence
        else:
            current = candidate
            if len(current) >= target:
                chunks.append(current)
                current = ""
    if current:
        chunks.append(current)
    return chunks
