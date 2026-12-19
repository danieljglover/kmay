"""Country packs: one country's free channels and guides, enabled on request.

A pack adds the IPTV-org country playlist, Samsung TV Plus channels where i.mjh.nz
publishes that region, and XMLTV guides (EPGShare01 plus Samsung TV Plus / Pluto TV
for the region). Pluto TV channels stay disabled, as for the UK, because IPTV-org
already carries many of them; its guide still serves those channels. Secondary guides
are match_only so large feeds keep only the channels this proxy carries. URLs were
checked on 29 October 2026. EPGShare01's US2 and CA2 files expand to 78 MB and 70 MB,
beyond the proxy's 64 MB XMLTV limit, so those packs use the Samsung TV Plus and
Pluto TV regional guides only.
The UK pack is the built-in sources (live.SEEDS) and cannot be removed here.
"""

PACKS = {
    'uk':{'name':'United Kingdom','languages':('english',)},
    'ie':{'name':'Ireland','languages':('english','irish'),'epgshare':'IE1'},
    'us':{'name':'United States','languages':('english',),'samsung':'us','pluto':'us'},
    'ca':{'name':'Canada','languages':('english','french'),'samsung':'ca','pluto':'ca'},
    'au':{'name':'Australia','languages':('english',),'epgshare':'AU1'},
    'nz':{'name':'New Zealand','languages':('english','maori'),'epgshare':'NZ1'},
    'fr':{'name':'France','languages':('french',),'samsung':'fr','pluto':'fr','epgshare':'FR1'},
    'de':{'name':'Germany','languages':('german',),'samsung':'de','pluto':'de','epgshare':'DE1','guide':'epgshare-de'},
    'es':{'name':'Spain','languages':('spanish','catalan'),'samsung':'es','pluto':'es','epgshare':'ES1','guide':'epgshare-es'},
    'it':{'name':'Italy','languages':('italian',),'samsung':'it','pluto':'it','epgshare':'IT1'},
    'nl':{'name':'Netherlands','languages':('dutch',),'epgshare':'NL1'},
    'in':{'name':'India','languages':('hindi','english'),'samsung':'in','epgshare':'IN1'},
}


def pack_sources(cc):
    """Source configs for a country pack; empty for the built-in UK sources."""
    pack = PACKS[cc]
    if cc == 'uk':return []
    country = cc.upper()
    sources = [{'id':'iptv-'+cc,'name':'IPTV-org '+pack['name'],'kind':'m3u','url':f'https://iptv-org.github.io/iptv/countries/{cc}.m3u'}]
    if pack.get('samsung'):
        region = pack['samsung']
        sources += [{'id':'samsung-'+cc,'name':f'Samsung TV Plus {pack["name"]} · i.mjh.nz','kind':'mjh','url':'https://i.mjh.nz/SamsungTVPlus/.channels.json.gz','region':region},
                    {'id':'samsung-guide-'+cc,'name':f'Samsung TV Plus {pack["name"]} guide · i.mjh.nz','kind':'xmltv','url':f'https://i.mjh.nz/SamsungTVPlus/{region}.xml.gz','priority':5}]
    if pack.get('pluto'):
        region = pack['pluto']
        sources += [{'id':'pluto-'+cc,'name':f'Pluto TV {pack["name"]} · i.mjh.nz','kind':'mjh','url':'https://i.mjh.nz/PlutoTV/.channels.json.gz','region':region,'enabled':False},
                    {'id':'pluto-guide-'+cc,'name':f'Pluto TV {pack["name"]} guide · i.mjh.nz','kind':'xmltv','url':f'https://i.mjh.nz/PlutoTV/{region}.xml.gz','priority':4,'match_only':True}]
    if pack.get('epgshare'):
        sources.append({'id':pack.get('guide','epgshare-'+cc),'name':f'EPGShare01 {pack["name"]} guide','kind':'xmltv',
                        'url':f'https://epgshare01.online/epgshare01/epg_ripper_{pack["epgshare"]}.xml.gz','priority':3,'match_only':True})
    for source in sources:
        source.setdefault('enabled',True)
        source.update(country=country,market=cc,pack=cc,language=pack['languages'][0].title())
    return sources
