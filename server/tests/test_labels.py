from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from labels import markers, episode_match, placeholder, foreign, episode_of, control_id, label_height


@pytest.mark.parametrize('label,expected',[
    ('Grey.s.Anatomy.S03E01.720p.WEB.DL.x264.mkv',{(3,1)}),
    ('Show S3 E1 1080p',{(3,1)}),
    ('Show_S03E01_WEB',{(3,1)}),
    ("🎬 Grey's Anatomy 📺 T03 E01 🖥️ Fonte 1",{(3,1)}),
    ('Show 3x01 Time Has Come Today',{(3,1)}),
    ('Season 3 Episode 1',{(3,1)}),
    ('Show.S01E01E02.mkv',{(1,1),(1,2)}),
    ('1920x1080 x264 S01-17 HDTV',set()),
    ('[VSMOV] Vietsub #1 - Tập 1',set()),
])
def test_episode_markers(label,expected):
    assert markers(label)==expected


def test_episode_match_uses_labels_and_media_file_names():
    assert episode_match({'title':"Grey's Anatomy S03 HDTV",'behaviorHints':{'filename':'S03E01 Time Has Come Today.mkv'}},3,1)=='match'
    assert episode_match({'url':'https://cdn.example/Grey.s.Anatomy.S01E01.mkv'},3,1)=='mismatch'
    assert episode_match({'name':'Castle','url':'https://cdn.example/720/index_287.m3u8'},3,1)=='unknown'
    # Opaque path tokens are not file names and must not produce markers.
    assert episode_match({'url':'https://cdn.example/play/H4sIAA-S1E23x'},3,1)=='unknown'


def test_sign_in_placeholders():
    assert placeholder({'name':'PenguPlay','title':'You must sign in','description':'Your PenguPlay authentication is missing, invalid, or revoked.'})
    assert placeholder({'url':'https://cdn.example/assets/signin.mp4'})
    assert not placeholder({'title':'Expired (2007)','url':'https://cdn.example/film.mp4'})


def test_language_preference():
    assert foreign({'title':'[VSMOV] Vietsub #1 - Tập 1 • Vietsub/TM'})
    assert foreign({'title':"📺 Grey's Anatomy S01E01 ⚪ Auto 🇱🇹 Lietuvių (LT)"})
    assert foreign({'description':"🎬 Grey's Anatomy\n📺 T03 E01\n🖥️ Astra · Fonte 1"})
    assert not foreign({'title':'Grey.s.Anatomy.S03E01.720p.WEB.DL.x264.mkv'})
    assert not foreign({'description':'1080p - Purstream • French • English'})
    assert not foreign({'title':'The French Dispatch 1080p'})
    assert not foreign({'name':'VidLink'})


def test_requested_and_control_episodes():
    assert episode_of({'id':'tt1:3:1','season':3,'episode':1})==(3,1)
    assert episode_of({'id':'tt1:1:1'})==(1,1)
    assert episode_of({'id':'tt1:0:2'})==(0,2)
    assert episode_of({'id':'tt1'}) is None
    assert control_id('tt1:3:1',3,1)=='tt1:1:1'
    assert control_id('tt1:1:4',1,4)=='tt1:2:4'
    assert control_id('tt1:0:1',0,1)=='tt1:1:1'
    assert control_id('tt1',3,1) is None


@pytest.mark.parametrize('stream,expected',[
    ({'name':'♧ FHD 1080p  ✹ The Paradise · alt'},1080),
    ({'name':'🎬Movies4u ❄️ 4K • CNCVerse Bridge'},2160),
    ({'name':'Zerphyx Fast · TorBox · TorBox ⚡ 2160p'},2160),
    ({'title':'Grey.s.Anatomy.S03E01.720p.WEB.DL.x264.mkv'},720),
    ({'description':'HDCAM x264'},480),
    ({'title':'Film 1920x800 x265'},1080),
    ({'title':'Dual 720p / 1080p'},1080),
    ({'name':'Netmirror.','title':'HDRip'},None),
    ({'name':'PenguPlay'},None),
])
def test_label_height(stream,expected):
    assert label_height(stream)==expected


@pytest.mark.parametrize('title', ['Spanish 1080p', 'Happy Gilmore 2160p [FR]', 'Catching.Fire.2013.1080p.SPA.mkv',
                                   'English subtitles | Audio FR', 'Audio: Russian (English subtitles)',
                                   '1080p | German | 5.1', 'Happy Gilmore 4K Hindi dubbed, English subs'])
def test_explicit_non_english_audio_is_not_probed(title):
    assert foreign({'title':title})


@pytest.mark.parametrize('title', ['The French Dispatch 1080p','The English Patient', 'An American in Paris',
                                   'Happy Gilmore 1080p English audio | Spanish subtitles'])
def test_titles_and_foreign_subtitles_do_not_disqualify_english_audio(title):
    assert not foreign({'title':title})
