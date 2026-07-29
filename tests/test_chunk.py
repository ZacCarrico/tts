from tts.chunk import FIRST_TARGET, MAX, TARGET, _split_sentences, split_for_speech


def test_empty_text_yields_no_chunks():
    assert split_for_speech("   \n  ") == []


def test_short_text_is_a_single_chunk():
    assert split_for_speech("Hello there.") == ["Hello there."]


def test_first_chunk_is_small_so_audio_starts_sooner():
    sentence = "This sentence is a reasonable length for speaking aloud. "
    chunks = split_for_speech(sentence * 30)
    assert len(chunks) > 1
    assert len(chunks[0]) <= FIRST_TARGET + len(sentence)


def test_later_chunks_are_larger_than_the_first():
    sentence = "This sentence is a reasonable length for speaking aloud. "
    chunks = split_for_speech(sentence * 30)
    assert len(chunks[1]) > len(chunks[0])
    assert all(len(chunk) <= TARGET + len(sentence) for chunk in chunks)


def test_splitting_preserves_every_word_in_order():
    text = "One two. Three four! Five six? Seven eight.\n\nNine ten."
    assert " ".join(split_for_speech(text)).split() == text.split()


def test_unpunctuated_wall_of_text_is_still_broken_up():
    chunks = split_for_speech("word " * 500)
    assert chunks
    assert all(len(chunk) <= MAX for chunk in chunks)


def test_abbreviation_style_periods_do_not_lose_text():
    text = "Dr. Smith arrived at 3 p.m. sharp. Everyone waited."
    assert " ".join(split_for_speech(text)).split() == text.split()


def test_closing_quote_stays_with_its_sentence():
    assert _split_sentences('He said "stop." Then she left.') == [
        'He said "stop."',
        "Then she left.",
    ]
