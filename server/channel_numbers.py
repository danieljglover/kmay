"""Sky-style channel numbers for the TV guide.

REVIEWED follows the Sky Stream / Sky Glass UK line-up published at
https://rxtvinfo.com/sky-glass-channel-list-uk-epg (page reviewed 8 June 2026,
checked 29 October 2026). England numbers are used where nations differ; other
BBC One regions use Sky's out-of-region slots (951-966).
Keys are live.guide_name(lineup.display_name(name)). A number is permanent once
assigned: lineup.assign_numbers never moves another channel off it, so a later
edit that collides with an existing assignment is logged and ignored.
Channels not listed here are numbered within their genre band.
"""

REVIEWED = {'uk':{
    'bbcone':101,'bbctwo':102,'itv1':103,'itv':103,'channel4':104,'5':105,'channel5':105,
    'skyone':106,'skywitness':107,'skyatlantic':108,'skycomedy':109,'skydocumentaries':110,'skycrime':111,
    'skyarts':112,'skynature':113,'skyscifi':114,'skyhistory':115,'bbcthree':118,'bbcfour':119,
    'ualibi':120,'alibi':120,'ugold':121,'gold':121,'itv2':122,'itv3':123,'itv4':124,'itvquiz':125,'e4':126,'more4':127,
    '5star':128,'5usa':129,'udave':130,'dave':130,'uw':131,'w':131,'udrama':132,'drama':132,'uyesterday':133,'yesterday':133,
    'ueden':134,'eden':134,'comedycentral':135,'comedycentralextra':136,'mtv':137,'discovery':138,'discoverychannel':138,'tlc':139,
    'id':140,'investigationdiscovery':140,'animalplanet':141,'crime+investigation':142,'crimeinvestigation':142,'skyhistory2':143,
    'natgeo':144,'nationalgeographic':144,'natgeowild':145,'discoveryturbo':146,'discoveryhistory':147,'discoveryscience':148,
    'quest':149,'questred':150,'dmax':151,'foodnetwork':152,'really':153,'truecrime':155,'legend':156,'truecrimextra':157,
    'skymix':158,'challenge':159,'4seven':163,'e4extra':164,'5action':165,'5select':166,'great':167,'greattv':167,
    'blaze':169,'pbsamerica':170,'togethertv':171,'s4c':172,'bbcscotland':173,'bbcalba':174,
    'cbbc':201,'cbeebies':202,'skykids':203,'disneyjr':204,'disneyjunior':204,'nickelodeon':205,'nicktoons':206,'nickjr':207,
    'nickjrtoo':208,'cartoonnetwork':209,'boomerang':210,'cartoonito':211,'babytv':212,
    'skycinemapremiere':301,'skycinemaselect':302,'skycinemahits':303,'skycinemafamily':304,'disney+cinema':305,
    'skycinemaaction':306,'skycinemagreats':307,'skycinemacomedy':308,'skycinemathriller':309,'skycinemadrama':310,
    'skycinemascifihorror':311,'film4':312,'movies24':313,'movies24+':314,'skycinemaanimation':315,'legendxtra':316,
    'greataction':317,'greatmystery':318,'greatromance':319,
    'clublandtv':354,'now70s':355,'now80s':356,'now90sand00s':357,'now90s00s':357,'nowrock':358,
    'skysportsmainevent':401,'skysportspremierleague':402,'skysportsfootball':403,'skysports+':404,'skysportsplus':404,
    'skysportscricket':405,'skysportsgolf':406,'skysportsf1':407,'skysportstennis':408,'skysportsnews':409,
    'skysportsaction':410,'skysportsnfl':410,'skysportsracing':411,'skysportsmix':412,
    'tntsports1':413,'tntsports2':414,'tntsports3':415,'tntsports4':416,'ginxesportstv':417,'mutv':418,'lfctv':419,
    'tntsportsultimate':493,
    'skynews':501,'bbcnews':502,'bbcparliament':503,'cnbc':504,'bloomberg':505,'cnn':506,'talktv':508,'gbnews':509,
    'euronews':510,'ndtv24x7':511,'france24english':512,
    'qvc':601,'qvcstyle':602,'qvcbeauty':603,'qvcextra':604,
    'utsavbharat':701,'utsavplus':702,'utsavgold':703,'sonyentertainmenttv':704,'sonymax':705,'sonysabtv':706,'sonysab':706,
    'sonymax2':707,'colors':708,'colorsrishtey':709,'colorsgujarati':710,'b4umovies':711,'b4umusic':712,'zeecinema':713,
    'zeetv':714,'aajtak':716,'humnews':720,'humeurope':721,'geonews':722,'geotv':723,'ptcpunjabi':740,'skynewsarabia':750,
    'bbconelondon':951,'bbconenortheast':952,'bbconenortheastcumbria':952,'bbconenorthwest':953,'bbconeyorkshire':954,
    'bbconeeastyorkslincs':955,'bbconeeastyorkshirelincolnshire':955,'bbconewestmidlands':956,'bbconeeastmidlands':957,
    'bbconeeast':958,'bbconesoutheast':959,'bbconewest':960,'bbconesouth':961,'bbconesouthwest':962,
    'bbconechannelislands':963,'bbconescotland':964,'bbconewales':965,'bbconenorthernireland':966,
    'bbctwowales':968,'bbctwonorthernireland':969,
    'skysportsclassics':1001,'skysportsvault':1002,'skysportsstories':1003,'pick':1004,'emergency247':1005,
    'skyartistoftheyear':1006,'artistoftheyear':1006,'nbcnewsnow':1020,'billiards':1021,'greatbritishmenu':1022,
    'homesunderthehammer':1023,'homesunderhammer':1023,
}}

# Sky Stream / Glass genre ranges, then a four-digit overflow per genre. Entertainment,
# Lifestyle and Documentaries share Sky's 100s. FAST channels skip the three-digit range,
# as Sky lists them in the 1000s.
BANDS = {
    'Entertainment':[(101,199),(1100,1399)], 'Lifestyle':[(101,199),(1400,1499)],
    'Documentaries':[(101,199),(1500,1599)], 'Kids':[(201,299),(1600,1699)],
    'Movies':[(301,349),(1700,1799)], 'Music':[(350,399),(1800,1899)],
    'Sports':[(401,499),(1900,1999)], 'News':[(501,599),(2000,2099)],
    'Shopping':[(601,649),(2100,2149)], 'Religious':[(650,699),(2150,2199)],
    'International':[(701,799),(2200,2499)],
}
OVERFLOW = 5000
