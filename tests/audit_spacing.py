"""Capture repeatable spacing evidence from the installed app's actual UI."""
import json,time
from pathlib import Path
from device import nodes,tap,adb,screenshot,ROOT
OUT=ROOT/'evidence'/'spacing'
OUT.mkdir(parents=True,exist_ok=True)

def capture(name):
    time.sleep(.6)
    items=nodes()
    (OUT/(name+'.xml.json')).write_text(json.dumps([n.attrib for n in items],indent=2),encoding='utf-8')
    (OUT/(name+'.png')).write_bytes(adb('exec-out','screencap','-p'))
    print('Captured '+name,flush=True)

def find(label):
    for _ in range(12):
        if any(n.get('text')==label or n.get('content-desc')==label for n in nodes()):return
        adb('shell','input','swipe','1350','760','1350','300','300')
    raise AssertionError('Not found: '+label)

def open_dialog(label,name):
    find(label);tap(label);capture(name);adb('shell','input','keyevent','4')

def previews(mode):
    """Settings > Trailer previews cycles with sound, muted, off; trailers stay off so stills are repeatable."""
    tap('Settings')
    for _ in range(3):
        current=next((n.get('text') for n in nodes() if n.get('text','').startswith('Trailer previews: ')),None)
        if current is None:raise AssertionError('No trailer previews setting')
        if current=='Trailer previews: '+mode:return
        tap(current)
    raise AssertionError('Could not set trailer previews to '+mode)

def keys(*codes):
    for code in codes:adb('shell','input','keyevent',str(code));time.sleep(.4)

def audit():
    tap('Home');capture('home')
    # The billboard: its buttons, then the first and second rows beneath it. After a tap the first key only
    # leaves touch mode (focus lands in the sidebar), so it takes two presses to reach the billboard.
    keys(22,22);capture('home-billboard-featured')
    keys(20);capture('home-billboard-row1')
    keys(20);capture('home-billboard-row2')
    tap('Discover');capture('discover')
    keys(22,22,20);capture('discover-billboard-row')
    tap('Films');capture('films-recommended')
    selected=next((n.get('text') for n in nodes() if n.get('text','').endswith('Recommended') and not n.get('text','').startswith('Sort:')),None)
    tap(selected);capture('films-recommended')
    tap('Browse');capture('films-browse')
    for label,name in [('All genres','genre-dialog'),('Sort: Recommended','sort-dialog'),('Watched: All','watched-dialog')]:open_dialog(label,name)
    tap('Series');capture('series-browse')
    tap('My list');capture('library')
    open_dialog('+ New collection','collection-dialog')
    tap('Search');capture('search')
    tap('Settings');capture('settings-top')
    tap('Customize Home and sidebar');capture('customize-top')
    adb('shell','input','swipe','1350','760','1350','300','300');capture('customize-bottom')
    # Server and source controls live under Settings > Manage sources (since 2.1).
    tap('Settings');tap('Manage sources');find('Configure server');open_dialog('Configure server','proxy-configure')
    find('Test server connection');tap('Test server connection');time.sleep(2);capture('proxy-status');tap('OK')
    open_dialog('Add a source','addon-dialog');open_dialog('Play a direct URL','direct-dialog')
    tap('Settings');find('Clear viewing progress');capture('settings-bottom');open_dialog('Clear viewing progress','clear-progress-dialog');open_dialog('Clear search history','clear-search-dialog')
    tap('Home');tap('Toggle sidebar');capture('sidebar-compact');tap('Toggle sidebar')

if __name__=='__main__':
    previews('off')
    # Whatever happens, leave the app's trailers as they were.
    try:audit()
    finally:previews('with sound')
    files=sorted(OUT.glob('*.png'))
    (OUT/'index.html').write_text('<!doctype html><title>KMay spacing audit</title><style>body{background:#10111a;color:white;font:16px sans-serif}img{width:100%;max-width:1100px}section{margin:32px}</style>'+''.join('<section><h2>'+f.stem+'</h2><img src="'+f.name+'"></section>' for f in files),encoding='utf-8')
