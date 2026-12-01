"""The demo-video tooling (video/): storyboard, captions, config, scratch app rules. No network, no browser."""

import json
import re
from pathlib import Path

import pytest

from video import cards, storyboard
from video.scratch_app import INSTANCE_DIR, ProductionRefused, refuse_production, scratch_database_url
from video.srt import Cue, parse_srt, to_srt

VIDEO_DIR = Path(__file__).resolve().parent.parent / "video"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
MACHINE_PATH = re.compile(r"([A-Za-z]:\\|/Users/|/home/|AppData|\\Users\\)")


def all_caption_texts():
    return [c.text for scene in storyboard.SCENES for c in scene.captions]


def test_storyboard_adds_up_to_the_planned_length_within_the_limit():
    total = storyboard.total_seconds()
    assert total == storyboard.TARGET_TOTAL_S
    assert storyboard.MIN_TOTAL_S <= total <= storyboard.MAX_TOTAL_S <= 300
    assert [s.number for s in storyboard.SCENES] == list(range(len(storyboard.SCENES)))


def test_start_times_follow_the_scene_lengths():
    starts = storyboard.start_times()
    fade = storyboard.FADE_S
    assert starts["title"] == 0 and starts["account"] == storyboard.scene("title").seconds - fade
    last = storyboard.SCENES[-1]
    assert round(starts[last.key] + last.seconds, 1) == storyboard.total_seconds()


def test_srt_round_trip_and_ordering():
    text = to_srt([Cue(6.47, 11.97, "First"), Cue(14.9, 17.3, "Second\non two lines")])
    assert text.startswith("1\n00:00:06,470 --> 00:00:11,970\nFirst\n")
    cues = parse_srt(text)
    assert [c.text for c in cues] == ["First", "Second\non two lines"]
    assert all(a.start < b.start for a, b in zip(cues, cues[1:]))
    with pytest.raises(ValueError):
        to_srt([Cue(5, 9, "a"), Cue(8, 10, "overlaps")])
    with pytest.raises(ValueError):
        parse_srt("1\n00:00:05,000 --> 00:00:04,000\nends before it starts\n")


def test_preview_srt_is_valid_when_it_exists():
    preview = VIDEO_DIR / "out" / "preview_scene1.srt"
    if not preview.exists():
        pytest.skip("no preview rendered on this machine")
    cues = parse_srt(preview.read_text(encoding="utf-8"))
    assert cues and all(c.end > c.start for c in cues)


def test_config_placeholders_are_read_from_config_json(tmp_path):
    config = cards.load_config()
    assert config["team"] and all(name.startswith("[") for name in config["team"])
    assert config["supervisor"] == "[Supervisor]"
    custom = tmp_path / "config.json"
    custom.write_text(json.dumps({**config, "team": ["[A]", "[B]"]}), encoding="utf-8")
    page = cards.title_card_html(cards.load_config(custom))
    assert "[A] · [B]" in page
    custom.write_text(json.dumps({"title": "x"}), encoding="utf-8")
    with pytest.raises(KeyError):
        cards.load_config(custom)


def test_no_email_or_machine_path_in_captions_or_narration():
    texts = all_caption_texts() + [s.narration for s in storyboard.SCENES] + [s.if_asked for s in storyboard.SCENES]
    for text in texts:
        assert not EMAIL.search(text), text
        assert not MACHINE_PATH.search(text), text
    script = VIDEO_DIR / "narration_script.md"
    if script.exists():
        body = script.read_text(encoding="utf-8")
        assert not EMAIL.search(body) and not MACHINE_PATH.search(body)


def test_only_demo_accounts_are_used():
    for scene in storyboard.SCENES:
        for account in scene.accounts:
            for match in EMAIL.finditer(account):
                assert match.group(0).endswith("@demo.wnesny.test"), match.group(0)
    from video.scenes import account
    assert account.EMAIL.endswith("@demo.wnesny.test")


def test_scratch_database_is_never_in_the_instance_folder(tmp_path):
    assert scratch_database_url(tmp_path).startswith("sqlite:///")
    assert "instance" not in scratch_database_url(tmp_path).split("/")[-2]
    with pytest.raises(ValueError):
        scratch_database_url(INSTANCE_DIR)
    with pytest.raises(ValueError):
        scratch_database_url(INSTANCE_DIR / "sub")


def test_the_tooling_refuses_production():
    with pytest.raises(ProductionRefused):
        refuse_production({"FLASK_CONFIG": "production"})
    with pytest.raises(ProductionRefused):
        refuse_production({"FLASK_CONFIG": " Production "})
    refuse_production({"FLASK_CONFIG": "development"})
    refuse_production({})


def test_captions_fit_the_band():
    for text in all_caption_texts():
        assert len(text) <= 140, f"too long for two lines in the band: {text}"


def test_every_narration_paragraph_fits_its_scene():
    for scene in storyboard.SCENES:
        spoken = len(scene.narration.split()) / storyboard.WORDS_PER_SECOND
        assert scene.narration and spoken <= scene.seconds, f"{scene.key}: {spoken:.1f} s for {scene.seconds} s"
        assert scene.if_asked, scene.key


def test_final_srt_is_valid_and_ends_before_five_minutes_when_it_exists():
    final = VIDEO_DIR / "out" / "wnesny_demo.srt"
    if not final.exists():
        pytest.skip("the video has not been built on this machine")
    cues = parse_srt(final.read_text(encoding="utf-8"))
    assert cues and all(c.end > c.start for c in cues)
    assert all(a.end <= b.start for a, b in zip(cues, cues[1:]))
    assert cues[-1].end < storyboard.MAX_TOTAL_S
    assert {c.text for c in cues} <= {" ".join(t.split()) for t in all_caption_texts()} | set(all_caption_texts())


def test_title_card_renders_byte_identical_twice(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api", reason="Playwright is only in venv-video")
    import os
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(VIDEO_DIR.parent / "venv-video" / "ms-playwright"))
    page = cards.title_card_html(cards.load_config())
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as error:          # the browser is not installed on this machine
            pytest.skip(f"no Chromium for Playwright: {error}")
        first = cards.render_png(browser, page, tmp_path / "a.png", transparent=False)
        second = cards.render_png(browser, page, tmp_path / "b.png", transparent=False)
        browser.close()
    assert first.read_bytes() == second.read_bytes()
