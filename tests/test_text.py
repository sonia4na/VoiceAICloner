from voiceaicloner.text import MAX_SEGMENT_CHARS, max_new_tokens_for, plan_segments, split_sentences, strip_tags


def test_split_sentences_keeps_abbreviations_together():
    assert split_sentences("Dr. Smith arrived at 5 p.m. today. He was late! Why?") == [
        "Dr. Smith arrived at 5 p.m. today.",
        "He was late!",
        "Why?",
    ]


def test_cjk_sentences_split_without_spaces():
    assert split_sentences("你好。今天天气很好！") == ["你好。", "今天天气很好！"]


def test_plan_packs_short_sentences_and_uses_paragraph_pauses():
    plan = plan_segments("One. Two.\n\nThree.", sentence_pause_ms=200, paragraph_pause_ms=700)
    assert [s.text for s in plan.segments] == ["One. Two.", "Three."]
    assert plan.segments[0].pause_after_ms == 700
    assert plan.segments[-1].pause_after_ms == 0


def test_pause_tags_override_natural_gap_and_lead_silence():
    plan = plan_segments("[pause 500ms] Hello there. [pause 2s] Bye.\n\nEnd.")
    assert plan.lead_ms == 500
    assert [s.text for s in plan.segments] == ["Hello there.", "Bye.", "End."]
    assert plan.segments[0].pause_after_ms == 2000
    assert plan.segments[1].pause_after_ms == 650


def test_pause_tag_is_capped():
    plan = plan_segments("A thing. [pause 99s] Another thing.")
    assert plan.segments[0].pause_after_ms == 10_000


def test_long_sentence_is_split_under_limit():
    sentence = ", ".join(f"clause number {i} keeps going" for i in range(40)) + "."
    plan = plan_segments(sentence)
    assert len(plan.segments) > 1
    assert all(len(s.text) <= MAX_SEGMENT_CHARS for s in plan.segments)
    assert " ".join(s.text for s in plan.segments).replace(" ", "") == sentence.replace(" ", "")


def test_text_without_words_produces_no_segments():
    assert plan_segments("... [pause] !!!").segments == []


def test_max_new_tokens_scales_and_is_bounded():
    assert max_new_tokens_for("Hi") == 96
    assert max_new_tokens_for("word " * 2000) == 1200
    assert max_new_tokens_for("你好" * 20) > max_new_tokens_for("hi" * 20)


def test_strip_tags():
    assert strip_tags("Hello [pause]  world [pause 1s]") == "Hello world"
