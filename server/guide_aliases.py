"""Reviewed UK guide identities where feed names are abbreviated or duplicated.

IDs verified against EPG.pw GB and EPGTalk UK XMLTV on 2026-10-25.
These map programme data only; they do not create channels or playback URLs.
Regional and international variants must not use these UK mappings.
"""
UK_GUIDES = {
    'skynews.uk': [('epgpw-guide','12069'),('epgtalk-guide','I1049.16234.schedulesdirect.org')],
    # The SD feed 9375 contains migration notices; use the current HD schedule.
    'skysportsf1.uk': [('epgpw-guide','12190'),('epgtalk-guide','I1080.74410.schedulesdirect.org')],
    'skysportsnfl.uk': [('epgpw-guide','454969')],
    'skysportsmainevent.uk': [('epgpw-guide','12306'),('epgtalk-guide','I1000.49609.schedulesdirect.org')],
    'skysportsfootball.uk': [('epgpw-guide','450289'),('epgtalk-guide','I1001.104327.schedulesdirect.org')],
    'skysportspremierleague.uk': [('epgpw-guide','12453'),('epgtalk-guide','I1098.89362.schedulesdirect.org')],
    'skysportsgolf.uk': [('epgpw-guide','12022'),('epgtalk-guide','I1002.67695.schedulesdirect.org')],
    'skysportscricket.uk': [('epgpw-guide','9293'),('epgtalk-guide','I1079.51204.schedulesdirect.org')],
    'skysportsaction.uk': [('epgpw-guide','9536'),('epgtalk-guide','I1072.59533.schedulesdirect.org')],
    'skysportsmix.uk': [('epgpw-guide','12562'),('epgtalk-guide','I1093.100265.schedulesdirect.org')],
    'skysportsnews.uk': [('epgpw-guide','12337'),('epgtalk-guide','I1095.20643.schedulesdirect.org')],
    'skysportsracing.uk': [('epgpw-guide','12200'),('epgtalk-guide','I1101.30505.schedulesdirect.org')],
    'skysportstennis.uk': [('epgpw-guide','212145'),('epgtalk-guide','I1103.147889.schedulesdirect.org')],
    'skysportsplus.uk': [('epgpw-guide','381882'),('epgtalk-guide','I1074.104322.schedulesdirect.org')],
    'skysportsboxoffice.uk': [('epgpw-guide','572795'),('epgtalk-guide','I1077.116705.schedulesdirect.org')],
    'tntsports1.uk': [('epgpw-guide','400477'),('epgtalk-guide','I1241.82450.schedulesdirect.org')],
    'tntsports2.uk': [('epgpw-guide','400480'),('epgtalk-guide','I1246.82451.schedulesdirect.org')],
    'tntsports3.uk': [('epgpw-guide','400479'),('epgtalk-guide','I1248.95772.schedulesdirect.org')],
    'tntsports4.uk': [('epgpw-guide','400478'),('epgtalk-guide','I1249.46594.schedulesdirect.org')],
    'tntsports5.uk': [('epgpw-guide','463026'),('epgtalk-guide','I1251.100882.schedulesdirect.org')],
    'tntsports6.uk': [('epgpw-guide','463020'),('epgtalk-guide','I1254.100883.schedulesdirect.org')],
    'tntsports7.uk': [('epgpw-guide','463024'),('epgtalk-guide','I1257.100884.schedulesdirect.org')],
    'tntsports8.uk': [('epgpw-guide','463025'),('epgtalk-guide','I1260.100885.schedulesdirect.org')],
    'tntsports9.uk': [('epgpw-guide','463021'),('epgtalk-guide','I1263.100886.schedulesdirect.org')],
    'tntsports10.uk': [('epgpw-guide','463027')],
    'tntsportsultimate.uk': [('epgpw-guide','463023'),('epgtalk-guide','I1026.125396.schedulesdirect.org')],
    'tntsportsboxoffice.uk': [('epgpw-guide','463022'),('epgtalk-guide','I1266.116570.schedulesdirect.org')],
    'tntsportsboxoffice2.uk': [('epgpw-guide','463019'),('epgtalk-guide','I1268.116571.schedulesdirect.org')],
}


# Normalised channel name -> normalised guide names (live.guide_name), checked against
# Freeview, EPG.pw, EPGTalk and EPGShare01 UK on 2026-10-29. Plain national names
# use the London region; renamed channels use their current name. Sky Sports Arena
# closed and is deliberately absent.
NAME_ALIASES = {
    'bbcone': ['bbconelondon', 'bbconelon'],
    'itv1': ['itv1london'],
    'channel4': ['channel4london', 'channel4'],
    'channel5': ['5', 'channel5'],
    'viaplaysports1': ['premiersports1'],
    'viaplaysports2': ['premiersports2'],
    'cartoonnetwork': ['cartoonnetwork', 'cartoonnet', 'cartoonnetwrk'],
    'skysportsracing': ['skysportsracing', 'skyspracing'],
    'talktv': ['talkradiotalktv'],
    'tntsport5extra': ['tntsports5'],
    'tntsport6extra': ['tntsports6'],
    'skysports+': ['skysports+', 'skysportsplus'],
    'iraninternational': ['iranintl'],
    'ntdtvenglish': ['ntd'],
    'strongman': ['strongmanchampionsleague'],
    'terramaterwildenglish': ['terramaterwild'],
}


def uk_sports_identity(identity):
    # Only the documented UK rebrand. BT Sport Extra channels are not numbered TNT channels.
    import re
    return re.sub(r'^btsport([1-4]|ultimate|boxoffice)\.uk$',r'tntsports\1.uk',identity)


# Reviewed guide-row equivalences the stream identity keeps apart: IPTV-org's region
# variant versus another feed's region-named ID, and NTV's spelling of Sky Sports+.
# Rows only: each member keeps its own identity for fallback within its own group.
ROW_ALIASES = {
    'bbcone.uk@london':'bbconelondon.uk',
    'skysportsplus.uk':'skysports+.uk',
}
