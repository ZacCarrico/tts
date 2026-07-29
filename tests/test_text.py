from tts.text import strip_markdown


def test_plain_text_passes_through():
    assert strip_markdown("Just a sentence.") == "Just a sentence."


def test_code_fence_omitted():
    text = "before\n```python\nprint('x')\n```\nafter"
    assert "code block omitted" in strip_markdown(text)
    assert "print" not in strip_markdown(text)


def test_inline_code_backticks_removed():
    assert strip_markdown("run `pbpaste` now") == "run pbpaste now"


def test_link_becomes_label():
    assert strip_markdown("see [the docs](https://example.com)") == "see the docs"


def test_heading_and_bullets_stripped():
    text = "# Title\n- item one\n- item two"
    out = strip_markdown(text)
    assert "#" not in out
    assert "item one" in out
    assert out.count("-") == 0


def test_emphasis_stripped():
    assert strip_markdown("this is **bold** and *italic*") == "this is bold and italic"


def test_bare_url_becomes_link_word():
    out = strip_markdown("visit https://example.com/page today")
    assert "https" not in out
    assert "link" in out


def test_absolute_path_becomes_basename():
    assert strip_markdown("open /Users/zac/notes/report.txt please") == "open report.txt please"
