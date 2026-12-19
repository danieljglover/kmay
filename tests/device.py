"""ADB UI helper for repeatable KMay checks on BlueStacks or an Android device."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
ADB = os.environ.get('ADB', 'adb')
SERIAL = os.environ.get('ANDROID_SERIAL', '127.0.0.1:5555')

def adb(*args):
    return subprocess.check_output([ADB, '-s', SERIAL, *args], timeout=40)

def nodes():
    result = adb('shell', 'uiautomator', 'dump', '/sdcard/kmay-ui.xml')
    if b'ERROR' in result or b'UI hierchary dumped' not in result:
        raise RuntimeError('UI did not become idle; use a fresh screenshot, not a stale UI dump')
    return list(ET.fromstring(adb('shell', 'cat', '/sdcard/kmay-ui.xml')).iter('node'))

def tap(label):
    candidates = [n for n in nodes() if n.get('text') == label or n.get('content-desc') == label]
    if not candidates:
        raise AssertionError('No UI element: ' + label)
    node = next((n for n in candidates if n.get('clickable') == 'true'), candidates[0])
    x1, y1, x2, y2 = map(int, re.findall(r'\d+', node.get('bounds')))
    adb('shell', 'input', 'tap', str((x1+x2)//2), str((y1+y2)//2))

def screenshot(name):
    target = ROOT / 'evidence' / (name + '.png')
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(adb('exec-out', 'screencap', '-p'))
    print(target)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['tap', 'key', 'text', 'shot', 'dump', 'launch'])
    parser.add_argument('value', nargs='?', default='')
    args = parser.parse_args()
    if args.action == 'tap': tap(args.value)
    if args.action == 'key': adb('shell', 'input', 'keyevent', args.value)
    if args.action == 'text': adb('shell', 'input', 'text', args.value.replace(' ', '%s'))
    if args.action == 'shot': screenshot(args.value)
    if args.action == 'launch': adb('shell', 'am', 'start', '-n', 'uk.kmay.media/.MainActivity')
    if args.action == 'dump':
        for node in nodes():
            if node.get('text') or node.get('content-desc'):
                print((node.get('text') or node.get('content-desc')).encode('ascii', 'replace').decode(), node.get('bounds'), 'FOCUS' if node.get('focused')=='true' else '')
