"""Generate KMay's Fire TV home-screen tile, launcher icon and HD logo.

The mark is a red ribbon K on black. Its arm and leg are two ribbons that cross
next to the stem, and the place where they overlap is a play triangle, drawn white.
KMay only runs on Fire TV, so the artwork is drawn for a television: a satin
finish with bevelled edges, fold shadows, a glossy play button, a red bloom and a
cinema stage with a reflective floor. Fine detail is carried in light and shade
rather than thin red lines, which TV panels and 4:2:0 HDMI chroma blur.

Fire TV facts the layout follows:
  - The home-screen tile is 16:9. Amazon's Fire TV app icon is 1280x720, opaque.
  - The TV banner is 160x90dp: 320x180 at xhdpi, the density of a 1080p Fire TV Stick.
  - Sideloaded apps get the launcher activity's icon in that tile, so the manifest
    points MainActivity's icon at the banner. The square icon is only seen in Settings.
  - Fire TV keeps UI inside the inner 90% of the screen; the lockup stays inside it.
  - Fire OS 6-8 (Android 7.1-11) neither masks icons nor themes them, so the square
    icon is a plain PNG with every effect, not an adaptive icon.

Outputs:
  assets/icon/*.svg                       editable masters
  assets/kmay-logo-hd.png                 1280x720 Fire TV tile (copied to dist/)
  res/drawable-*dpi/banner.png            Fire TV home-screen tile, 160x90 to 640x360
  res/mipmap-*dpi/ic_launcher.png         square icon for Settings > Applications
  res/drawable/kmay_mark.xml, kmay_wordmark.xml   sidebar logos (flat colours)
PNGs are rasterised at 2x by headless Microsoft Edge, then downsampled with Pillow and
dithered so the dark gradients don't band on 8-bit TV panels.
Run: python assets/icon/make_icons.py
"""
from pathlib import Path
import itertools
import math
import subprocess
import tempfile

from PIL import Image, ImageMath

ROOT = Path(__file__).resolve().parents[2]
ICON = ROOT / 'assets/icon'
RES = ROOT / 'app/src/main/res'
EDGE = Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')

# Ribbon K in a 100-unit-tall box: stem width s, ribbon thickness t, ribbon angle alpha,
# play = depth of the play triangle (stem edge to the point where the ribbons cross),
# length = ribbon length from the stem to its square-cut end.
GEO = dict(s=22, t=28, alpha=31, play=28, length=76)

W, B = '#ffffff', '#000000'
BG = [(0, '#242427'), (.55, '#0e0e10'), (1, '#050506')]
GLOW = '#e50914'
STEM = [(0, '#ff1e2d'), (1, '#b20610')]
LEG = [(0, '#4d0207'), (1, '#e50914')]      # dark where it folds under the arm
ARM = [(0, '#c8070f'), (1, '#ff2433')]
PLAY = [(0, '#ffffff'), (1, '#f2b3ba')]
# Light falls from above: a satin band near the top of upright strokes, a bright bevel
# on top and left edges, and darker feet, ends and undersides.
SHEEN = [(0, W, 0), (.14, W, .26), (.3, W, 0)]
SATIN = [(0, W, .5), (.09, W, .06), (.24, W, .3), (.46, W, 0)]   # across a ribbon, outer edge first
SATIN_SOFT = [(0, W, 0), (.24, W, .14), (.46, W, 0)]
LIT = [(0, W, .45), (1, W, 0)]
DARK = [(0, B, .4), (1, B, 0)]
VIGNETTE = [(0, B, 0), (.42, B, 0), (.78, B, .55), (1, B, .7)]

# "MAY" in Anton (Vernon Adams, SIL Open Font License 1.1) scaled to cap height 100,
# baseline y=0, y down, +0.02 em tracking. The ribbon K stands in as the first letter.
MAY = (
    'M4.43 0V-100H34.89L43.3 -39.03L51.65 -100H82.39V0H64.09V-72.05L52.61 0H34.66L22.5 '
    '-72.05V0ZM90.52 0 100.18 -100H134.1L143.59 0H124.67L123.25 -16.14H111.2L109.95 0ZM112.62 '
    '-32.1H121.72L117.34 -82.95H116.43ZM163.83 0V-32.9L147.86 -100H167.69L173.26 -66.14L178.83 '
    '-100H198.6L182.69 -32.9V0Z')
MAY_INK = (4.43, 198.60)


# ---- Geometry -------------------------------------------------------------------------

def clip(poly, a, b, c):
    """Part of poly where a*x + b*y <= c."""
    out = []
    for i in range(len(poly)):
        p, q = poly[i - 1], poly[i]
        fp, fq = a * p[0] + b * p[1] - c, a * q[0] + b * q[1] - c
        if fp <= 0:
            out.append(p)
        if fp * fq < 0:
            u = fp / (fp - fq)
            out.append((p[0] + u * (q[0] - p[0]), p[1] + u * (q[1] - p[1])))
    return out


def ribbon_k():
    s, t, play, length = GEO['s'], GEO['t'], GEO['play'], GEO['length']
    al = math.radians(GEO['alpha'])
    u = (math.cos(al), -math.sin(al))          # arm direction, up and to the right
    n = (math.sin(al), math.cos(al))           # towards the arm's lower (inner) edge
    crotch = (s + play, 50.0)
    a = (crotch[0] - 400 * u[0], crotch[1] - 400 * u[1])
    b = (crotch[0] + 400 * u[0], crotch[1] + 400 * u[1])
    arm = [a, b, (b[0] - n[0] * t, b[1] - n[1] * t), (a[0] - n[0] * t, a[1] - n[1] * t)]
    arm = clip(arm, -1, 0, -s)                 # starts at the stem
    end = (s + u[0] * length, 50 + u[1] * length)
    arm = clip(arm, u[0], u[1], u[0] * end[0] + u[1] * end[1])   # square-cut end
    leg = [(x, 100 - y) for x, y in arm][::-1]
    reach = 50 + play * math.tan(al)
    play_tri = [(s, 100 - reach), crotch, (s, reach)]
    # the arm casts a soft shadow onto the leg just below the play triangle
    shadow = [a, b, (b[0] + n[0] * 9, b[1] + n[1] * 9), (a[0] + n[0] * 9, a[1] + n[1] * 9)]
    return dict(stem=[(0, 0), (s, 0), (s, 100), (0, 100)], arm=arm, leg=leg, play=play_tri,
                shadow=shadow, shade=[(s - 5, 0), (s, 0), (s, 100), (s - 5, 100)],
                width=max(x for x, _ in arm), u=u, n=n, crotch=crotch, end=end)


K = ribbon_k()


def fillet(points, r, sc, dx, dy):
    """Closed polygon -> path data with circular fillets of radius r (0 = sharp)."""
    pts = [(x * sc + dx, y * sc + dy) for x, y in points]
    f = lambda v: f'{v:.2f}'
    if not r:
        return 'M' + 'L'.join(f'{f(x)},{f(y)}' for x, y in pts) + 'Z'
    corners = []
    for i, p1 in enumerate(pts):
        p0, p2 = pts[i - 1], pts[(i + 1) % len(pts)]
        l1, l2 = math.dist(p0, p1), math.dist(p1, p2)
        u1 = ((p0[0] - p1[0]) / l1, (p0[1] - p1[1]) / l1)
        u2 = ((p2[0] - p1[0]) / l2, (p2[1] - p1[1]) / l2)
        theta = math.acos(max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1])))
        d = min(r * sc / math.tan(theta / 2), l1 / 2, l2 / 2)
        rr = d * math.tan(theta / 2)
        a = (p1[0] + u1[0] * d, p1[1] + u1[1] * d)
        b = (p1[0] + u2[0] * d, p1[1] + u2[1] * d)
        corners.append((a, b, rr, 1 if u1[1] * u2[0] - u1[0] * u2[1] > 0 else 0))
    out = [f'M{f(corners[0][1][0])},{f(corners[0][1][1])}']
    for a, b, rr, sweep in corners[1:] + corners[:1]:
        out.append(f'L{f(a[0])},{f(a[1])}A{f(rr)},{f(rr)} 0 0 {sweep} {f(b[0])},{f(b[1])}')
    return ''.join(out) + 'Z'


def ellipse(cx, cy, rx, ry):
    return (f'M{cx - rx:.2f},{cy:.2f}a{rx:.2f},{ry:.2f} 0 1 0 {2 * rx:.2f},0'
            f'a{rx:.2f},{ry:.2f} 0 1 0 {-2 * rx:.2f},0Z')


# ---- Scene ----------------------------------------------------------------------------
# A scene is a list of layers: dict(d=path, fill=paint, clip=path or None).
# Paints: ('solid', color, alpha), ('linear', x1, y1, x2, y2, stops),
# ('radial', cx, cy, r, stops); stops are (offset, color) or (offset, color, alpha).
# SVG-only keys, for the rasterised artwork: blur=std, opacity=a, matrix=transform,
# mask=(x, y, w, h, paint), evenodd=True, and group=[layers] in place of d and fill.

def stage(x, y, w, h, focus):
    """Cinema stage behind the logo: a charcoal base, a spotlight from above, a red bloom
    around focus=(cx, cy, rx, ry) and a vignette. No border: TV launchers crop it."""
    rect = f'M{x:.2f},{y:.2f}h{w:.2f}v{h:.2f}h{-w:.2f}z'
    cx, cy, rx, ry = focus
    beam = [(cx - w * .07, y - h * .1), (cx + w * .07, y - h * .1), (cx + rx * 1.2, cy + ry), (cx - rx * 1.2, cy + ry)]
    return [dict(d=rect, fill=('radial', x + w / 2, y + h * .42, max(w, h) * .8, BG)),
            dict(d=fillet(beam, 0, 1, 0, 0), blur=w * .025,
                 fill=('linear', 0, y, 0, cy + ry, [(0, W, .1), (.6, W, .035), (1, W, 0)])),
            dict(d=ellipse(cx, cy, rx, ry), blur=ry * .5, fill=('solid', GLOW, .2)),
            dict(d=rect, fill=('radial', x + w / 2, y + h / 2, max(w, h) * .75, VIGNETTE))]


def bevel(d, frame, depth, **place):
    """Inner bevel: light on the upper-left edges of shape d, shade on its lower-right.
    frame is a rectangle around d; with even-odd filling, frame + d is everything else."""
    edge = lambda shift, color, alpha: dict(
        place, clip=d,
        group=[dict(d=frame + d, evenodd=True, matrix=f'translate({shift:.2f} {shift:.2f})', blur=depth * .75,
                    fill=('solid', color, alpha))])
    return [edge(depth, W, .38), edge(-depth, B, .4)]


def mark(height, left, top):
    """The ribbon K, `height` tall, with its top-left corner at (left, top)."""
    sc = height / 100
    P = lambda poly, r=0: fillet(poly, r, sc, left, top)
    X = lambda x: x * sc + left
    Y = lambda y: y * sc + top
    G = lambda p, q, stops: ('linear', X(p[0]), Y(p[1]), X(q[0]), Y(q[1]), stops)
    flip = lambda p: (p[0], 100 - p[1])
    s, t, L, (ux, uy), (nx, ny) = GEO['s'], GEO['t'], GEO['length'], K['u'], K['n']
    cx, cy = K['crotch']
    outer = (cx - nx * t, cy - ny * t)                 # on the arm's outer (top) edge
    rim = (outer[0] + nx * 2.5, outer[1] + ny * 2.5)
    end = K['end']                                     # on the arm's square-cut end
    back = (end[0] - ux * 4, end[1] - uy * 4)
    gloss = clip(K['play'], 0, 1, 50)                  # upper half of the play triangle
    cast = [(x + 1, y + 1.6) for x, y in K['play']]
    frame = f'M{X(-20):.2f},{Y(-20):.2f}H{X(s + 20):.2f}V{Y(120):.2f}H{X(-20):.2f}Z'
    return [
        dict(d=P(K['stem']), fill=G((0, 0), (0, 100), STEM)),
        dict(d=P(K['stem']), fill=G((0, 0), (0, 100), SHEEN)),
        *bevel(P(K['stem']), frame, 1.6 * sc),
        dict(d=P(K['stem']), fill=G((0, 0), (0, 2), LIT)),
        dict(d=P(K['stem']), fill=G((0, 100), (0, 95), DARK)),
        dict(d=P(K['shade']), fill=('linear', X(s - 5), 0, X(s), 0, [(0, B, 0), (1, B, .35)])),
        dict(d=P(K['leg']), fill=G((s, 50), (s + .62 * L * ux, 50 - .62 * L * uy), LEG)),
        dict(d=P(K['leg']), fill=G(flip(outer), (cx, cy), SATIN_SOFT)),
        dict(d=P(K['leg']), fill=G(flip(outer), flip(rim), DARK)),
        dict(d=P(K['leg']), fill=G(flip(end), flip(back), DARK)),
        dict(d=P(K['leg']), fill=G((s, 0), (s + 8, 0), [(0, B, .5), (1, B, 0)])),
        dict(d=P(K['shadow']), clip=P(K['leg']),
             fill=G((cx, cy), (cx + 9 * nx, cy + 9 * ny), [(0, B, .5), (1, B, 0)])),
        dict(d=P(K['arm']), fill=G((s, 50), (s + L * ux, 50 + L * uy), ARM)),
        dict(d=P(K['arm']), fill=G(outer, (cx, cy), SATIN)),
        dict(d=P(K['arm']), fill=G(end, back, DARK)),
        dict(d=P(cast, .6), blur=1.2 * sc, fill=('solid', B, .55)),
        dict(d=P(K['play'], .6), fill=G((s, 50 - GEO['play']), (cx, 50 + GEO['play']), PLAY)),
        dict(d=P(gloss, .6), fill=G((s, 33), (s, 50), [(0, W, .75), (1, W, .35)])),
    ]


def k_shapes(height, left, top):
    sc = height / 100
    return [dict(d=fillet(K[part], 0, sc, left, top)) for part in ('stem', 'arm', 'leg')]


def aura(shapes, height):
    """A soft contact shadow and a red bloom behind `shapes` (layers without fills),
    which lift the logo off the black stage on a TV."""
    tint = lambda color: [dict(shape, fill=('solid', color, 1)) for shape in shapes]
    return [dict(group=tint(GLOW), blur=height * .08, opacity=.5),
            dict(group=tint(B), blur=height * .03, opacity=.75, matrix=f'translate(0 {height * .025:.2f})')]


def centred(height, cx, cy):
    """Top-left corner of the ribbon K, `height` tall, centred on (cx, cy)."""
    return cx - K['width'] * height / 200, cy - height / 2


def lit_mark(height, cx, cy):
    left, top = centred(height, cx, cy)
    return aura(k_shapes(height, left, top), height) + mark(height, left, top)


def letters(cap, x, top):
    """MAY, lit like the K's stem: a satin band, a bevelled top and a darker foot, with
    an inner bevel that catches the light on the upper-left edges of every stroke."""
    at = (x, top + cap, cap / 100)
    return [dict(d=MAY, transform=at, fill=('linear', 0, -100, 0, 0, STEM)),
            dict(d=MAY, transform=at, fill=('linear', 0, -100, 0, 0, SHEEN)),
            *bevel(MAY, 'M-40,-140H240V40H-40Z', 1.6, transform=at),
            dict(d=MAY, transform=at, fill=('linear', 0, -100, 0, -98, LIT)),
            dict(d=MAY, transform=at, fill=('linear', 0, 0, 0, -5, DARK))]


def wordmark(cap, left, top):
    """Banner lockup: ribbon K followed by MAY, sharing the K's cap height."""
    x = left + (K['width'] + 12 - MAY_INK[0]) * cap / 100
    return mark(cap, left, top) + letters(cap, x, top)


def wordmark_shapes(cap, left, top):
    x = left + (K['width'] + 12 - MAY_INK[0]) * cap / 100
    return k_shapes(cap, left, top) + [dict(d=MAY, transform=(x, top + cap, cap / 100))]


def lockup_width(cap):
    return (K['width'] + 12 + MAY_INK[1] - MAY_INK[0]) * cap / 100


def reflection(layers, floor, x, w, depth):
    """`layers` mirrored in a glossy floor at y=floor, fading out over `depth`."""
    flip = dict(group=layers, matrix=f'matrix(1 0 0 -1 0 {2 * floor:.2f})')
    fade = ('linear', 0, floor, 0, floor + depth, [(0, W, .28), (1, W, 0)])
    return [dict(group=[flip], blur=depth * .015, mask=(x, floor, w, depth, fade))]


# In-app logos use flat colours: vector gradients need API 24 and the app supports API 23.
FLAT = dict(stem='#e50914', leg='#9d0610', arm='#f5141f', play='#ffffff')
PAD = -min(y for _, y in K['arm'])   # the arm's square-cut tip rises just above cap height


def flat_mark():
    """The ribbon K at cap height 100, offset by PAD; the darker leg reads as the fold."""
    P = lambda poly, r=0: fillet(poly, r, 1, 0, PAD)
    solid = lambda color: ('solid', color, 1)
    return [dict(d=P(K['stem']), fill=solid(FLAT['stem'])),
            dict(d=P(K['leg']), fill=solid(FLAT['leg'])),
            dict(d=P(K['arm']), fill=solid(FLAT['arm'])),
            dict(d=P(K['play'], .6), fill=solid(FLAT['play']))]


def flat_wordmark():
    return flat_mark() + [dict(d=MAY, transform=(K['width'] + 12 - MAY_INK[0], 100 + PAD, 1), fill=('solid', FLAT['stem'], 1))]


def check_tv_safe(cap, left, top, width, height):
    """Fire TV keeps UI inside the inner 90% of the screen; hold the lockup's ink to that."""
    ink = (left, top - PAD * cap / 100, left + lockup_width(cap), top + (100 + PAD) * cap / 100)
    safe = (width * .05, height * .05, width * .95, height * .95)
    if ink[0] < safe[0] or ink[1] < safe[1] or ink[2] > safe[2] or ink[3] > safe[3]:
        raise SystemExit(f'lockup ink {tuple(round(v) for v in ink)} leaves the TV safe area '
                         f'{tuple(round(v) for v in safe)}')


# ---- SVG ------------------------------------------------------------------------------

def svg_paint(fill, gid):
    if fill[0] == 'solid':
        return f'fill="{fill[1]}" fill-opacity="{fill[2]}"', ''
    stops = ''.join(f'<stop offset="{s[0]}" stop-color="{s[1]}" stop-opacity="{s[2] if len(s) > 2 else 1}"/>'
                    for s in fill[-1])
    if fill[0] == 'linear':
        _, x1, y1, x2, y2, _ = fill
        g = (f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{x1:.2f}" y1="{y1:.2f}" '
             f'x2="{x2:.2f}" y2="{y2:.2f}">{stops}</linearGradient>')
    else:
        _, cx, cy, r, _ = fill
        g = (f'<radialGradient id="{gid}" gradientUnits="userSpaceOnUse" cx="{cx:.2f}" cy="{cy:.2f}" '
             f'r="{r:.2f}">{stops}</radialGradient>')
    return f'fill="url(#{gid})"', g


def svg_layers(layers, defs, ids):
    body = []
    for layer in layers:
        i, attrs = next(ids), ''
        if 'transform' in layer:
            x, y, s = layer['transform']
            attrs += f' transform="translate({x:.2f} {y:.2f}) scale({s:.5f})"'
        if 'matrix' in layer:
            attrs += f' transform="{layer["matrix"]}"'
        if layer.get('clip'):
            defs.append(f'<clipPath id="c{i}"><path d="{layer["clip"]}"/></clipPath>')
            attrs += f' clip-path="url(#c{i})"'
        if 'blur' in layer:
            defs.append(f'<filter id="f{i}" x="-50%" y="-50%" width="200%" height="200%">'
                        f'<feGaussianBlur stdDeviation="{layer["blur"]:.2f}"/></filter>')
            attrs += f' filter="url(#f{i})"'
        if 'mask' in layer:
            x, y, w, h, paint = layer['mask']
            box = f'x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}"'
            fill, gradient = svg_paint(paint, f'm{i}g')
            defs.append(f'{gradient}<mask id="m{i}" maskUnits="userSpaceOnUse" {box}><rect {box} {fill}/></mask>')
            attrs += f' mask="url(#m{i})"'
        if 'opacity' in layer:
            attrs += f' opacity="{layer["opacity"]}"'
        if 'group' in layer:
            body.append(f'<g{attrs}>\n' + '\n'.join(svg_layers(layer['group'], defs, ids)) + '\n</g>')
        else:
            fill, gradient = svg_paint(layer['fill'], f'g{i}')
            defs.append(gradient)
            if layer.get('evenodd'):
                attrs += ' fill-rule="evenodd"'
            body.append(f'<path d="{layer["d"]}" {fill}{attrs}/>')
    return body


def svg(width, height, layers, clip_rect=None):
    defs = []
    content = '\n'.join(svg_layers(layers, defs, itertools.count()))
    if clip_rect:
        x, y, w, r = clip_rect
        defs.append(f'<clipPath id="tile"><rect x="{x}" y="{y}" width="{w}" height="{w}" rx="{r:.2f}"/></clipPath>')
        content = f'<g clip-path="url(#tile)">\n{content}\n</g>'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">\n'
            f'<defs>{"".join(defs)}</defs>\n{content}\n</svg>\n')


# ---- Android vector drawables ---------------------------------------------------------

def argb(color, alpha=1.0):
    return f'#{round(alpha * 255):02X}{color[1:].upper()}'


def vector_path(layer, indent='    '):
    fill = layer['fill']
    if fill[0] == 'solid':
        return f'{indent}<path android:fillColor="{argb(fill[1], fill[2])}" android:pathData="{layer["d"]}"/>\n'
    items = ''.join(f'\n{indent}            <item android:offset="{s[0]}" android:color="{argb(s[1], s[2] if len(s) > 2 else 1)}"/>'
                    for s in fill[-1])
    if fill[0] == 'linear':
        _, x1, y1, x2, y2, _ = fill
        head = (f'<gradient android:type="linear" android:startX="{x1:.2f}" android:startY="{y1:.2f}" '
                f'android:endX="{x2:.2f}" android:endY="{y2:.2f}">')
    else:
        _, cx, cy, r, _ = fill
        head = (f'<gradient android:type="radial" android:centerX="{cx:.2f}" android:centerY="{cy:.2f}" '
                f'android:gradientRadius="{r:.2f}">')
    return (f'{indent}<path android:pathData="{layer["d"]}">\n'
            f'{indent}    <aapt:attr name="android:fillColor">\n'
            f'{indent}        {head}{items}\n{indent}        </gradient>\n'
            f'{indent}    </aapt:attr>\n{indent}</path>\n')


def vector(layers, size=(108, 108), viewport=(108, 108)):
    if any(key in layer for layer in layers for key in ('group', 'blur', 'mask', 'matrix', 'opacity', 'evenodd')):
        raise ValueError('blur, masks and groups exist only in the SVG masters')
    body = []
    for layer in layers:
        if layer.get('clip'):
            body.append(f'    <group>\n        <clip-path android:pathData="{layer["clip"]}"/>\n'
                        + vector_path(layer, '        ') + '    </group>\n')
        elif 'transform' in layer:
            x, y, s = layer['transform']
            body.append(f'    <group android:translateX="{x:.2f}" android:translateY="{y:.2f}" '
                        f'android:scaleX="{s:.5f}" android:scaleY="{s:.5f}">\n'
                        + vector_path(layer, '        ') + '    </group>\n')
        else:
            body.append(vector_path(layer))
    aapt = any(layer['fill'][0] != 'solid' for layer in layers)
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
            + ('    xmlns:aapt="http://schemas.android.com/aapt"\n' if aapt else '')
            + f'    android:width="{size[0]:.2f}dp" android:height="{size[1]:.2f}dp"\n'
            f'    android:viewportWidth="{viewport[0]:.2f}" android:viewportHeight="{viewport[1]:.2f}">\n'
            + ''.join(body) + '</vector>\n')


# ---- Rendering ------------------------------------------------------------------------

BAYER = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


def downsample(image, size):
    """LANCZOS resize at float precision, then ordered dithering back to 8 bits, so the
    dark gradients don't band on 8-bit TV panels. Pillow truncates floats, so the
    thresholds sit between 0 and 1."""
    cell = Image.new('F', (4, 4))
    cell.putdata([(v + .5) / 16 for v in BAYER])
    row = Image.new('F', (size[0] + 3, 4))
    for x in range(0, size[0], 4):
        row.paste(cell, (x, 0))
    threshold = Image.new('F', (size[0] + 3, size[1] + 3))
    for y in range(0, size[1], 4):
        threshold.paste(row, (0, y))
    threshold = threshold.crop((0, 0) + size)
    mode = 'RGBa' if image.mode == 'RGBA' else image.mode   # premultiplied, so clear edges stay clean
    bands = [ImageMath.lambda_eval(lambda a: a['c'] + a['t'], c=band.convert('F').resize(size, Image.Resampling.LANCZOS),
                                   t=threshold).convert('L')
             for band in image.convert(mode).split()]
    return Image.merge(mode, bands).convert(image.mode)


def render(svg_file, png_file, width, height, targets, opaque=False):
    """Rasterise with Edge at 2x (width, height), then save downsampled copies to targets.
    Opaque outputs drop the alpha channel: Amazon asks for TV artwork without transparency."""
    subprocess.run([str(EDGE), '--headless=new', '--disable-gpu', '--hide-scrollbars',
                    '--force-device-scale-factor=2', '--default-background-color=00000000',
                    f'--window-size={width},{height}', f'--screenshot={png_file}',
                    Path(svg_file).resolve().as_uri()], check=True, capture_output=True, timeout=60)
    image = Image.open(png_file).convert('RGBA')
    if image.size != (2 * width, 2 * height):
        raise RuntimeError(f'{svg_file}: rendered {image.size}, expected {(2 * width, 2 * height)}')
    if opaque:
        image = image.convert('RGB')
    for path, size in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        downsample(image, size).save(path, optimize=True)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8', newline='\n')


def main():
    # Fire TV tile at Amazon's 1280x720: the KMAY lockup spans about 70% of the width,
    # a little above centre so its reflection fits beneath it.
    cap = 720 * .40
    left, top = (1280 - lockup_width(cap)) / 2, 720 * .44 - cap / 2
    check_tv_safe(cap, left, top, 1280, 720)
    floor = top + cap
    lockup = wordmark(cap, left, top)
    banner = svg(1280, 720, stage(0, 0, 1280, 720, (640, top + cap / 2, lockup_width(cap) * .55, cap * .75))
                 + [dict(d=ellipse(640, floor, lockup_width(cap) * .5, cap * .03), blur=cap * .03,
                         fill=('solid', GLOW, .5))]
                 + reflection(lockup, floor, 0, 1280, cap * .5)
                 + aura(wordmark_shapes(cap, left, top), cap) + lockup)
    tile_h = 896 * .56
    tile = svg(1024, 1024, stage(64, 64, 896, 896, (512, 512, tile_h * .6, tile_h * .6))
               + lit_mark(tile_h, 512, 512), clip_rect=(64, 64, 896, 896 * .22))
    write(ICON / 'kmay-banner.svg', banner)
    write(ICON / 'kmay-icon-rounded.svg', tile)
    write(ICON / 'kmay-mark.svg', svg(1024, 1024, mark(1024 * .9, *centred(1024 * .9, 512, 512))))

    # Sidebar logos, 26dp tall: the K alone (collapsed) and the KMAY wordmark.
    tall = 100 + 2 * PAD
    write(RES / 'drawable/kmay_mark.xml', vector(flat_mark(), (K['width'] * .26, tall * .26), (K['width'], tall)))
    word = lockup_width(100)
    write(RES / 'drawable/kmay_wordmark.xml', vector(flat_wordmark(), (word * .26, tall * .26), (word, tall)))

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        render(ICON / 'kmay-banner.svg', tmp / 'banner.png', 1280, 720,
               [(ROOT / 'assets/kmay-logo-hd.png', (1280, 720))]
               + [(RES / f'drawable-{dpi}/banner.png', size) for dpi, size in
                  (('mdpi', (160, 90)), ('hdpi', (240, 135)), ('xhdpi', (320, 180)),
                   ('xxhdpi', (480, 270)), ('xxxhdpi', (640, 360)))], opaque=True)
        render(ICON / 'kmay-icon-rounded.svg', tmp / 'tile.png', 1024, 1024,
               [(RES / f'mipmap-{dpi}/ic_launcher.png', (px, px)) for dpi, px in
                (('mdpi', 48), ('hdpi', 72), ('xhdpi', 96), ('xxhdpi', 144), ('xxxhdpi', 192))])
    print('Wrote icon masters to assets/icon, the Fire TV tile to assets/kmay-logo-hd.png, '
          'banners and launcher icons to app/src/main/res')


if __name__ == '__main__':
    main()
