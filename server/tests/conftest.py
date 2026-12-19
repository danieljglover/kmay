from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def english_dialogue(monkeypatch):
    """For manifest and transport tests whose fake media consists of placeholder bytes.

    test_speech exercises the real verification pipeline separately.
    """
    import speech

    async def verified(network, stream, *args, **kwargs):
        pass

    verify_file = speech.verify_file

    async def audio_rendition(network, stream, target, **kwargs):
        if not kwargs.get('audio_only'):
            await verify_file(network, stream, target, **kwargs)

    monkeypatch.setattr(speech, 'verify_segments', verified)
    monkeypatch.setattr(speech, 'verify_file', audio_rendition)
