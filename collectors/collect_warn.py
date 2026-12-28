#!/usr/bin/env python3
"""Weekly company-level WARN collector for Pennsylvania and Alabama.
Texas remains disabled (hold_pending_twc) until TWC confirms commercial reuse.
"""
import io, json
from datetime import date, timedelta
from html.parser import HTMLParser
from common import *

WARN_LIMIT = ("WARN notices cover only reportable layoffs and closures, may be amended or canceled, "
              "and do not establish that affected workers are available candidates. "
              "Credit the originating state agency; no endorsement is implied. Information only.")
DEFAULT_STATES = ("PA", "AL")
SOURCES = {
 "PA": {"landing":"https://www.pa.gov/agencies/dli/programs-services/workforce-development-home/warn-requirements/warn-notices",
        "data":"https://www.pa.gov/agencies/dli/programs-services/workforce-development-home/warn-requirements/warn-notices",
        "agency":"Pennsylvania Department of Labor & Industry", "enabled":True, "status":"enabled"},
 "AL": {"landing":"https://workforce.alabama.gov/warn-list/",
        "data":"https://workforce.alabama.gov/documents/warn-list/",
        "agency":"Alabama Department of Workforce", "enabled":True, "status":"enabled"},
 "TX": {"landing":"https://data.texas.gov/dataset/Worker-Adjustment-and-Retraining-Notification-WARN/8w53-c4f6",
        "data":"https://data.texas.gov/resource/8w53-c4f6.json",
        "agency":"Texas Workforce Commission", "enabled":False, "status":"hold_pending_twc"},
}
ALLOWED_HOSTS = {"www.pa.gov", "pa.gov", "workforce.alabama.gov"}
# Approximate metro grouping from published city and county names. No geocoding service is used.
import re

def _k(s):
    return re.sub(r"[^a-z0-9]+"," ",(s or "").lower()).strip()

METROS = {
"PA": {
 "Philadelphia": ("philadelphia bucks montgomery chester delaware", "philadelphia|king of prussia|conshohocken|norristown|west chester|chester|bristol|bensalem|langhorne|levittown|doylestown|plymouth meeting|malvern|wayne|exton|paoli|blue bell|horsham|willow grove|fort washington|media|upper darby|pottstown|phoenixville|coatesville|quakertown|warminster|hatfield|trevose|feasterville|feasterville trevose|morrisville|yardley|newtown|chalfont|lansdale|collegeville|audubon|valley forge|radnor|ardmore|bryn mawr|springfield|folcroft|lester|essington|sharon hill|clifton heights|glen mills|kennett square|downingtown|perkasie|sellersville|souderton|ambler|jenkintown|glenside|abington|wyncote|montgomeryville|north wales|kulpsville|gilbertsville|royersford|lansdowne|darby|yeadon|aston|marcus hook|trainer|eddystone|fairless hills|tullytown|croydon|southampton|warrington|harleysville|skippack|frazer|thorndale|lionville|devon|berwyn|villanova|havertown|springfield township|philadelph"),
 "Pittsburgh": ("allegheny armstrong beaver butler fayette washington westmoreland", "pittsburgh|cranberry township|cranberry|warrendale|moon township|monroeville|greensburg|washington|butler|beaver|new kensington|mckeesport|homestead|carnegie|sewickley|cannon sburg|canonsburg|mcmurray|west alexander|irwin|jeannette|latrobe|uniontown|hermitage x|bethel park|oakdale|coraopolis|imperial|findlay township|pittsburgh international airport|west mifflin|duquesne|braddock|swissvale|wilkinsburg|penn hills|harmar|cheswick|tarentum|natrona heights|gibsonia|mars|zelienople|robinson township|bridgeville|scott township|mt lebanon|mount lebanon|elizabeth|clairton|belle vernon|greentree|pittsburgh s|north huntingdon|murrysville|export|youngwood|delmont|ali quippa|aliquippa|ambridge|rochester|monaca|beaver falls|charleroi|monessen|donora|burgettstown|houston|meadow lands|eighty four|finleyville|west newton|kittanning"),
 "Allentown-Bethlehem-Easton": ("lehigh northampton carbon", "allentown|bethlehem|easton|whitehall|breinigsville|macungie|emmaus|nazareth|forks township|hanover township|palmerton|jim thorpe|lehigh valley|trexlertown|fogelsville|catasauqua|hellertown|bangor|wind gap|bath|slatington|coplay|northampton|bethlehem township|upper macungie"),
 "Harrisburg-Carlisle": ("dauphin cumberland perry", "harrisburg|carlisle|mechanicsburg|camp hill|hershey|middletown|hummelstown|new cumberland|wormleysburg|enola|shippensburg|lemoyne|steelton|swatara|middletown township|new bloomfield|grantville|elizabethtown x"),
 "Scranton-Wilkes-Barre": ("lackawanna luzerne wyoming", "scranton|wilkes barre|hazleton|hazle township|pittston|kingston|nanticoke|moosic|dickson city|dunmore|carbondale|honesdale x|tunkhannock|plains|plains township|edwardsville|plymouth|west pittston|clarks summit|jessup|olyphant|taylor|mca doo|mcadoo|white haven|hills x|avoca|old forge|duryea|hanover"),
 "Lancaster": ("lancaster", "lancaster|lititz|ephrata|columbia|elizabethtown|manheim|mount joy|new holland|east petersburg|willow street|akron|quarryville|myerstown x"),
 "York-Hanover": ("york", "york|hanover|red lion|dallastown|spring grove|wrightsville|manchester|new freedom|shrewsbury|dover|york haven|thomasville"),
 "Reading": ("berks", "reading|wyomissing|kutztown|mohnton|birdsboro|fleetwood|hamburg|boyertown|shillington|spring township|morgantown|wernersville"),
 "Erie": ("erie", "erie|corry|north east|fairview|meadville x|ed inboro|edinboro|girard|union city"),
 "State College": ("centre", "state college|bellefonte|phillipsburg|university park"),
 "Lebanon": ("lebanon", "lebanon|myerstown|annville|palmyra"),
 "Johnstown": ("cambria", "johnstown|nanti y glo|nanty glo|ebensburg"),
 "Altoona": ("blair", "altoona|hollidaysburg|tyrone"),
 "Williamsport": ("lycoming", "williamsport|montoursville|south williamsport|jersey shore"),
 "Chambersburg": ("franklin", "chambersburg|waynesboro|greencastle"),
 "Gettysburg": ("adams", "gettysburg"),
 "Sharon-Hermitage": ("mercer", "sharon|hermitage|greenville|farrell"),
},
"AL": {
 "Birmingham-Hoover": ("jefferson shelby st clair blount chilton walker bibb", "birmingham|hoover|vestavia hills|homewood|mountain brook|bessemer|trussville|pelham|alabaster|helena|leeds|pinson|gardendale|fairfield|tarrant|center point|irondale|fultondale|hueytown|mccalla|adger|chelmsford x|chelsea|calera|monte vallo|montevallo|oneonta|pell city|moody|jasper|clanton|columbiana|northport x|birmingham x|mccalla|adamsville|midfield|forestdale|pleasant grove|brookwood x|s ylacau ga|sylacauga x|wilsonville|harpersville|vincent|springville|blountsville x"),
 "Huntsville": ("madison limestone", "huntsville|madison|athens|harvest|meridianville|trinity x|redstone arsenal|owens cross roads|new market|hazel green|ardmore"),
 "Mobile": ("mobile", "mobile|pritchard|saraland|axis|satsuma|semmes|theodore|chickasaw|citronelle|grand bay|eight mile"),
 "Daphne-Fairhope-Foley": ("baldwin", "daphne|fairhope|foley|bay minette|gulf shores|orange beach|spanish fort|robertsdale|summerdale|loxley|mc intosh x"),
 "Montgomery": ("montgomery elmore lowndes autauga", "montgomery|prattville|millbrook|wetumpka|pike road|hayneville|autaugaville|tuskegee x"),
 "Tuscaloosa": ("tuscaloosa hale pickens", "tuscaloosa|northport|cottondale|brookwood|holt|moundville|greensboro"),
 "Auburn-Opelika": ("lee", "auburn|opelika|smiths station|notasulga"),
 "Decatur": ("morgan", "decatur|hartselle|falkville|trinity|priceville|somerville"),
 "Florence-Muscle Shoals": ("lauderdale colbert", "florence|muscle shoals|sheffield|tuscumbia|killen"),
 "Dothan": ("houston henry geneva", "dothan|enterprise x|headland|ashford|geneva"),
 "Anniston-Oxford": ("calhoun", "anniston|oxford|jacksonville|piedmont|weaver"),
 "Gadsden": ("etowah", "gadsden|attalla|rainbow city|glencoe"),
 "Albertville": ("marshall", "albertville|boaz|guntersville|arab"),
 "Cullman": ("cullman", "cullman|hanceville"),
 "Talladega": ("talladega", "talladega|sylacauga|childersburg|lincoln"),
 "Columbus GA-Phenix City AL": ("russell", "phenix city|seale|huguley x"),
},
"OR": {
 "Portland-Vancouver-Hillsboro": ("multnomah washington clackamas columbia yamhill", "portland|hillsboro|beaverton|gresham|tigard|lake oswego|tualatin|wilsonville|oregon city|west linn|milwaukie|clackamas|happy valley|sherwood|forest grove|cornelius|troutdale|fairview|wood village|canby|newberg|mcminnville|st helens|saint helens|scappoose|sandy|gladstone|king city|durham|north plains|banks|molalla|estacada|damascus|hillsboro x"),
 "Salem": ("marion polk", "salem|keizer|woodburn|silverton|stayton|dallas|independence|monmouth|mt angel|mount angel|aurora|hubbard|brooks|albany x"),
 "Eugene-Springfield": ("lane", "eugene|springfield|cottage grove|junction city|veneta|creswell|florence|oakridge"),
 "Albany-Lebanon": ("linn benton", "albany|lebanon|sweet home|tange nt|tangent|harrisburg"),
 "Corvallis": ("benton", "corvallis|philomath|monroe|ad air village|adair village"),
 "Medford": ("jackson", "medford|ashland|central point|white city|talent|phoenix|jacksonville|eagle point|rogue river"),
 "Grants Pass": ("josephine", "grants pass|cave junction"),
 "Bend": ("deschutes", "bend|redmond|sisters|la pine|lapine"),
 "Klamath Falls": ("klamath", "klamath falls"),
 "Roseburg": ("douglas", "roseburg|sutherlin|winston|myrtle creek"),
 "Coos Bay": ("coos", "coos bay|north bend|coquille|bandon"),
 "Pendleton": ("umatilla", "pendleton|hermiston|umatilla|boardman x"),
 "Hermiston-Boardman": ("morrow", "boardman"),
 "The Dalles": ("wasco", "the dalles"),
 "Hood River": ("hood river", "hood river"),
},
"NY": {
 "New York City": ("new york kings queens bronx richmond westchester nassau suffolk rockland putnam", "new york|new york city|nyc|manhattan|brooklyn|queens|bronx|the bronx|staten island|long island city|astoria|flushing|jamaica|white plains|yonkers|new rochelle|mount vernon|scarsdale|tarrytown|rye|harrison|armonk|purchase|hawthorne|valhalla|garden city|hempstead|great neck|mineola|hicksville|melville|huntington|hauppau ge|hauppauge|stony brook|islip|babylon|long island|syosset|plainview|uniondale|valley stream|freeport|new hyde park|westbury|jericho|lake success|woodbury|commack|smithtown|riverhead|southampton|east hampton|nyack|nanuet|spring valley|pearl river|suffern|mahwah x|mamaroneck|larchmont|pelham|bronxville|port chester|ossining|pleasantville|katonah|chappaqua|elmsford|dobbs ferry|hastings on hudson|irvington|long island city ny|m aspeth|maspeth|ridgewood|woodside|sunnyside|forest hills|rego park|elmhurst|corona|bayside|fresh meadows|howard beach|college point|far rockaway|east elmhurst|jackson heights"),
 "Albany-Schenectady-Troy": ("albany schenectady rensselaer saratoga schoharie", "albany|schenectady|troy|saratoga springs|latham|colonie|niskayuna|clifton park|rensselaer|east greenbush|guilderland|malta|ballston spa|cohoes|watervliet|delmar|bethlehem"),
 "Buffalo-Cheektowaga": ("erie niagara", "buffalo|cheektowaga|amherst|williamsville|tonawanda|north tonawanda|niagara falls|orchard park|west seneca|lackawanna|depew|lancaster|clarence|getzville|east aurora|hamburg|lockport|kenmore"),
 "Rochester": ("monroe livingston ontario orleans wayne", "rochester|henrietta|pittsford|fairport|victor|webster|greece|brighton|penfield|canandaigua|east rochester|spencerport|brockport|geneva|macedon"),
 "Syracuse": ("onondaga oswego madison", "syracuse|liverpool|dewitt|east syracuse|fayetteville|manlius|cicero|north syracuse|camillus|baldwinsville|oswego|clay"),
 "Ithaca": ("tompkins", "ithaca|lansing|dryden"),
 "Poughkeepsie-Newburgh": ("dutchess orange ulster", "poughkeepsie|newburgh|kingston|beacon|fishkill|middletown|new windsor|montgomery|monroe|woodbury orange|hyde park|wappingers falls|goshen|chester|warwick|rhinebeck|saugerties|new paltz|wallkill"),
 "Binghamton": ("broome tioga", "binghamton|endicott|vestal|johnson city|owego"),
 "Utica-Rome": ("oneida herkimer", "utica|rome|new hartford|marcy|clinton"),
 "Elmira": ("chemung", "elmira|horseheads"),
 "Watertown": ("jefferson", "watertown"),
},
"CO": {
 "Denver-Aurora-Centennial": ("denver arapahoe adams jefferson douglas broomfield parker elbert clear creek gilpin", "denver|aurora|lakewood|centennial|englewood|greenwood village|littleton|arvada|westminster|thornton|broomfield|parker|castle rock|golden|wheat ridge|commerce city|brighton|highlands ranch|lone tree|northglenn|edgewater|glendale|cherry hills village|morrison|evergreen|lafayette x|louisville x|bennett|watkins|sheridan|federal heights|superior x"),
 "Boulder": ("boulder", "boulder|longmont|louisville|lafayette|superior|erie|nederland|gunbarrel"),
 "Colorado Springs": ("el paso teller", "colorado springs|monument|fountain|manitou springs|falcon|woodland park|peyton"),
 "Fort Collins": ("larimer", "fort collins|loveland|estes park|wellington|timnath|berthoud"),
 "Greeley": ("weld", "greeley|windsor|johnstown|evans|frederick|firestone|dacono|fort lupton|eaton|severance"),
 "Pueblo": ("pueblo", "pueblo|pueblo west"),
 "Grand Junction": ("mesa", "grand junction|fruita|palisade|clifton"),
},
"CT": {
 "Hartford": ("hartford middlesex tolland", "hartford|west hartford|east hartford|new britain|bristol|manchester|glastonbury|farmington|middletown|enfield|windsor|southington|avon|simsbury|bloomfield|rocky hill|wethersfield|vernon|newington"),
 "Bridgeport-Stamford-Norwalk": ("fairfield", "bridgeport|stamford|norwalk|greenwich|danbury|fairfield|westport|darien|trumbull|shelton|stratford|new canaan|ridgefield|wilton|milford x"),
 "New Haven": ("new haven", "new haven|hamden|west haven|milford|wallingford|meriden|waterbury|cheshire|north haven|orange|branford|guilford|east haven"),
 "Norwich-New London": ("new london", "norwich|new london|groton|mystic|waterford|montville"),
},
"TX": {
 "Austin": ("travis williamson hays bastrop caldwell", "austin|round rock|cedar park|georgetown|san marcos|pflugerville|leander|kyle|buda|bastrop|lakeway|west lake hills|hutto|taylor|dripping springs"),
 "Dallas-Fort Worth": ("dallas tarrant collin denton ellis johnson kaufman parker rockwall hunt wise hood somervell", "dallas|fort worth|arlington|plano|irving|frisco|mckinney|garland|richardson|carrollton|denton|lewisville|grand prairie|mesquite|allen|flower mound|southlake|addison|coppell|grapevine|euless|bedford|hurst|north richland hills|mansfield|rockwall|wylie|rowlett|farmers branch|las colinas|the colony|little elm|prosper|celina|waxahachie|midlothian|burleson|keller|roanoke|westlake|duncanville|desoto|lancaster|cedar hill|terrell|forney|weatherford|cleburne"),
 "Houston": ("harris fort bend montgomery brazoria galveston liberty waller chambers austin", "houston|sugar land|the woodlands|katy|pearland|pasadena|spring|cypress|conroe|league city|baytown|galveston|texas city|missouri city|stafford|richmond|rosenberg|tomball|humble|kingwood|deer park|la porte|friendswood|bellaire|west university place|channelview|webster|clear lake|fulshear|magnolia|montgomery|cleveland|liberty|angleton|freeport|lake jackson|clute|alvin|seabrook"),
 "San Antonio": ("bexar comal guadalupe wilson at ascosa kendall medina bandera", "san antonio|new braunfels|schertz|cibolo|converse|universal city|live oak|boerne|seguin|leon valley|helotes|alamo heights|selma"),
 "El Paso": ("el paso hudspeth", "el paso|socorro|horizon city|san elizario"),
 "McAllen-Edinburg-Mission": ("hidalgo", "mcallen|edinburg|mission|pharr|weslaco"),
 "Lubbock": ("lubbock", "lubbock"),
 "Amarillo": ("potter randall", "amarillo"),
 "Corpus Christi": ("nueces", "corpus christi"),
 "Waco": ("mclennan", "waco"),
 "Killeen-Temple": ("bell coryell", "killeen|temple|harker heights"),
 "Midland": ("midland", "midland"),
 "Odessa": ("ector", "odessa"),
 "Tyler": ("smith", "tyler"),
 "Beaumont-Port Arthur": ("jefferson orange hardin", "beaumont|port arthur|orange"),
 "Brownsville-Harlingen": ("cameron", "brownsville|harlingen"),
 "Laredo": ("webb", "laredo"),
 "College Station-Bryan": ("brazos", "college station|bryan"),
},
"CA": {
 "San Francisco Bay Area": ("san francisco san mateo santa clara alameda contra costa marin", "san francisco|san jose|oakland|berkeley|palo alto|mountain view|sunnyvale|santa clara|menlo park|redwood city|redwood shores|cupertino|fremont|hayward|san mateo|south san francisco|burlingame|foster city|milpitas|emeryville|walnut creek|concord|pleasanton|san ramon|dublin|livermore|richmond|alameda|los gatos|los altos|campbell|san carlos|belmont|millbrae|brisbane|daly city|sausalito|san rafael|union city|newark|morgan hill|gilroy|scotts valley x"),
 "Los Angeles": ("los angeles orange", "los angeles|santa monica|culver city|pasadena|burbank|glendale|long beach|irvine|anaheim|santa ana|newport beach|costa mesa|el segundo|manhattan beach|torrance|inglewood|hollywood|west hollywood|beverly hills|venice|playa vista|woodland hills|sherman oaks|encino|calabasas|malibu|santa clarita|thousand oaks x|orange|fullerton|huntington beach|garden grove|tustin|lake forest|aliso viejo|san clemente|mission viejo|carson|compton|downey|whittier|pomona|west covina|arcadia|monrovia|azusa|van nuys|north hollywood|studio city|chatsworth|canoga park|los angeles x"),
 "San Diego": ("san diego", "san diego|la jolla|carlsbad|oceanside|escondido|chula vista|el cajon|san marcos|encinitas|del mar|solana beach|vista|poway|santee"),
 "Sacramento": ("sacramento placer el dorado yolo", "sacramento|roseville|folsom|elk grove|davis|west sacramento|rocklin|rancho cordova|citrus heights|lincoln|placerville|woodland"),
 "Riverside-San Bernardino": ("riverside san bernardino", "riverside|san bernardino|ontario|rancho cucamonga|fontana|corona|temecula|murrieta|redlands|moreno valley|palm springs|chino|upland"),
 "Oxnard-Thousand Oaks-Ventura": ("ventura", "oxnard|thousand oaks|ventura|camarillo|simi valley|westlake village"),
 "Fresno": ("fresno", "fresno|clovis"),
 "Santa Barbara": ("santa barbara", "santa barbara|goleta|santa maria|carpinteria"),
 "Santa Cruz": ("santa cruz", "santa cruz|scotts valley|watsonville"),
 "Stockton": ("san joaquin", "stockton|tracy|manteca|lodi"),
 "Modesto": ("stanislaus", "modesto|turlock"),
 "Bakersfield": ("kern", "bakersfield"),
 "Napa-Sonoma": ("napa sonoma", "napa|santa rosa|sonoma|petaluma|healdsburg"),
}
}

# Multiword counties are handled separately.
MULTI = {
"PA": {},
"AL": {"st clair":"Birmingham-Hoover"},
"OR": {"hood river":"Hood River"},
"NY": {},
"CO": {"clear creek":"Denver-Aurora-Centennial"},
"CT": {},
"TX": {},
"CA": {"san francisco":"San Francisco Bay Area","san mateo":"San Francisco Bay Area","santa clara":"San Francisco Bay Area","contra costa":"San Francisco Bay Area","los angeles":"Los Angeles","san diego":"San Diego","el dorado":"Sacramento","san bernardino":"Riverside-San Bernardino","santa barbara":"Santa Barbara","santa cruz":"Santa Cruz","san joaquin":"Stockton"},
}

_CITY={}; _COUNTY={}
for st, ms in METROS.items():
 for metro,(counties,cities) in ms.items():
  for c in cities.split("|"):
   _CITY.setdefault((st,_k(c)),metro)
  for c in counties.split():
   _COUNTY.setdefault((st,c),metro)
 for c,m in MULTI.get(st,{}).items():
  _COUNTY[(st,c)]=m

def metro_of(state, city="", county=""):
 st=(state or "").upper()
 c=_k(city); co=_k(county).replace(" county","").strip()
 if co and (st,co) in _COUNTY:
  return f"{_COUNTY[(st,co)]}, {st}"
 if c and (st,c) in _CITY:
  return f"{_CITY[(st,c)]}, {st}"
 if co and co not in ("various","multiple","statewide","unknown"):
  return f"{county.strip().title().replace(' County','')} County, {st}"
 if c and c not in ("various","multiple","statewide","unknown","remote","state of utah"):
  return f"{city.strip().title()}, {st}"
 return ""


# ---- WARN collector ----
import argparse, csv, io
from datetime import timedelta, date

MONTHS = {m.lower():i for i,m in enumerate(
 ["January","February","March","April","May","June","July","August","September","October","November","December"],1)}
US = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())

def clean_warn(x):
 s=re.sub(r"\s+"," ",str(x or "").replace("\u200b","").replace("\xa0"," ")).strip()
 s=re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+","[email removed]",s)
 s=re.sub(r"(?<!\d)(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?!\d)","[phone removed]",s)
 return s

def parse_date(s):
 s=clean_warn(s)
 m=re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b",s)
 try:
  if m:
   y=int(m.group(3)); y=y+2000 if y<100 else y
   return date(y,int(m.group(1)),int(m.group(2))).isoformat()
  m=re.search(r"\b(\d{4})-(\d{2})-(\d{2})(?!\d)",s)
  if m:return date(*map(int,m.groups())).isoformat()
 except ValueError:
  return ""
 return ""

def decode(b):
 try:return b.decode("utf-8-sig")
 except UnicodeDecodeError:return b.decode("cp1252","replace")

class Node:
 def __init__(self,tag="",attrs=None,parent=None):
  self.tag=tag;self.attrs=dict(attrs or []);self.parent=parent;self.children=[]
 def cls(self):return (self.attrs.get("class") or "").split()
 def walk(self):
  yield self
  for c in self.children:
   if isinstance(c,Node):yield from c.walk()
 def text(self,sep=" "):
  out=[]
  def rec(n):
   for c in n.children:
    if isinstance(c,Node):
     if c.tag in ("script","style"):continue
     block=c.tag in ("br","p","div","li","tr","h1","h2","h3","h4")
     if block:out.append("\n")
     rec(c)
     if block:out.append("\n")
    else:out.append(c)
  rec(self)
  if sep=="\n":
   return "\n".join(clean_warn(x) for x in "".join(out).splitlines() if clean_warn(x))
  return clean_warn("".join(out))

class Tree(HTMLParser):
 VOID={"br","hr","img","input","meta","link","area","base","col","embed","source","wbr","param"}
 def __init__(self,body):
  super().__init__(convert_charrefs=True)
  self.root=Node("root");self.cur=self.root
  self.feed(decode(body))
 def handle_starttag(self,tag,attrs):
  n=Node(tag,attrs,self.cur);self.cur.children.append(n)
  if tag not in self.VOID:self.cur=n
 def handle_startendtag(self,tag,attrs):
  self.cur.children.append(Node(tag,attrs,self.cur))
 def handle_endtag(self,tag):
  n=self.cur
  while n is not None:
   if n.tag==tag:
    self.cur=n.parent or self.root;return
   n=n.parent
 def handle_data(self,data):self.cur.children.append(data)

def workers(s):
 s=clean_warn(s)
 m=re.match(r"(\d[\d,]*)",s)
 return int(m.group(1).replace(",","")) if m else None

def make(state,company,city="",county="",notice="",effective="",count=None,kind="",source_id="",precision="day",month="",location_state=""):
 company=clean_warn(company);city=clean_warn(city);county=clean_warn(county)
 loc_state=location_state or state
 metro=metro_of(loc_state,city,county)
 return {
  "company_name":company,"state":state,"metro":metro,"county":county,"city":city,
  "location_state":loc_state,"notice_date":notice or "","notice_month":month or (notice[:7] if notice else ""),
  "notice_date_precision":precision,"effective_date":effective or "",
  "affected_workers_count":count,"notice_type":clean_warn(kind),
  "source_notice_id":source_id,"source_url":SOURCES[state]["data"],
 }

def parse_pa(body):
 root=Tree(body).root;out=[];year="";month=""
 # Document order gives the year and month headings preceding each notice.
 for n in root.walk():
  if n.tag=="h2" and re.fullmatch(r"20\d\d",n.text()):
   year=n.text();month="";continue
  if "cmp-accordion__title" in n.cls():
   t=n.text()
   if t.lower() in MONTHS:
    month=f"{year}-{MONTHS[t.lower()]:02d}" if year else ""
   continue
  if "cmp-accordion__item" not in n.cls():continue
  nested=[x for x in n.walk() if x is not n and "cmp-accordion__item" in x.cls()]
  if nested:continue
  title=next((x.text() for x in n.walk() if "cmp-accordion__title" in x.cls()),"")
  if not title or title.lower() in MONTHS:continue
  panel=next((x for x in n.walk() if "cmp-accordion__panel" in x.cls()),None)
  if panel is None:continue
  text=panel.text("\n")
  def field(label):
   m=re.search(r"(?im)^\s*"+label+r"\s*:\s*(.*)$",text)
   return clean_warn(m.group(1)) if m else ""
  county=field(r"COUNT(?:Y|IES)")
  aff=field(r"#?\s*AFFECTED")
  eff=field(r"EFFECTIVE DATES?")
  if not eff:
   m=re.search(r"(?im)^\s*Layoff Date\s*[–:-]\s*(.*)$",text)
   if m:eff=m.group(1)
  kind=field("CLOSURE OR LAYOFF")
  city="";loc=""
  for line in text.splitlines():
   if re.match(r"(?i)(COUNT(?:Y|IES)|#?\s*AFFECTED|EFFECTIVE DATE|CLOSURE OR LAYOFF|LAYOFF DATE)",line):continue
   m=re.search(r"(?:^|,)\s*([^,]+?)\s*,\s*([A-Z]{2})\b(?:\s*\d{5}|\s*$|\s*\()",line)
   if m and m.group(2) in US:
    candidate=m.group(1).strip()
    if not re.match(r"^\d",candidate):
     city=candidate;loc=m.group(2);break
  count=workers(aff)
  if not aff:
   vals=re.findall(r"(?i)(\d[\d,]*)\s+employees\b",text)
   if vals:count=sum(int(v.replace(",","")) for v in vals)
  if county:
   county=re.split(r",|\band\b|/|;",county)[0].strip()
   county=re.sub(r"\s*\(.*$","",county).strip()
  if not county and not aff and not eff:continue
  out.append(make("PA",title,city,county,"",parse_date(eff),count,kind,precision="month",month=month,location_state=loc))
 return out

def parse_al(body):
 out=[]
 rows=list(csv.reader(io.StringIO(decode(body))))
 for r in rows:
  if not r:continue
  if len(r)!=8 or not r[0].strip() or not re.fullmatch(r"[A-Za-z0-9_-]+",r[0].strip()):
   if r and r[0].lower().startswith(("id","warn")):continue
   raise ValueError("Unexpected Alabama CSV format")
  # Columns correspond to the official WARN list: type, initial report date,
  # planned starting date, company, city, planned affected employees.
  out.append(make("AL",r[4],r[5],"",parse_date(r[2]),parse_date(r[3]),workers(r[6]),r[1],r[0].strip()))
 return out



class WarnHttp(Http):
    """Restrict every request and redirect to the enabled official state sources."""
    def _follow(self, url, source, purpose, attempt, check_robots):
        host=(urllib.parse.urlsplit(url).hostname or "").lower()
        if host not in ALLOWED_HOSTS:
            raise FetchError("WARN host is not enabled: "+host,400)
        try:
            return super()._follow(url,source,purpose,attempt,check_robots)
        except FetchError as e:
            if e.status in (401,403,429) and purpose!="robots":
                self.blocked.add(self._rate_key(host))
            raise

def is_weekly_day(day):
    return date.fromisoformat(day).weekday()==0

def collect(http,day,states=DEFAULT_STATES,days=365):
    states=tuple(s.upper() for s in states)
    # Validate the entire request before making any network request.
    for st in states:
        if st=="TX":
            raise ValueError("Texas WARN is disabled: hold_pending_twc")
        if st not in DEFAULT_STATES or not SOURCES[st]["enabled"]:
            raise ValueError("Unsupported WARN state: "+st)
    end=date.fromisoformat(day); start=end-timedelta(days=days)
    records={}; errors=[]; stats={}
    for st in dict.fromkeys(states):
        try:
            src=SOURCES[st]
            body=http.get(src["data"],"warn:"+st,check_robots=True)
            rows=parse_pa(body) if st=="PA" else parse_al(body)
            kept=0; seen=Counter()
            state_records={}
            for r in rows:
                if not r["company_name"]: continue
                nd=r["notice_date"]; nm=r.get("notice_month") or nd[:7]
                if nd:
                    if not start.isoformat()<=nd<=day: continue
                elif nm:
                    if not start.isoformat()[:7]<=nm<=day[:7]: continue
                else: continue
                r=dict(r,attribution=src["agency"])
                if r["source_notice_id"]:
                    base=f'{st}:{r["source_notice_id"]}'
                else:
                    base=st+":"+digest({k:v for k,v in r.items() if k!="attribution"})[:24]
                seen[base]+=1
                eid=base if seen[base]==1 else f"{base}:{seen[base]}"
                state_records[eid]=(st,r)
                kept+=1
            if not kept:
                raise ValueError("No WARN records parsed for the requested window")
            records.update(state_records)
            stats[st]={"status":"enabled","parsed":len(rows),"retained":kept,"source_url":src["data"],"attribution":src["agency"]}
        except Exception as e:
            errors.append({"state":st,"error":f"{type(e).__name__}: {e}"})
            stats[st]={"status":"error"}
    stats["TX"]={"status":"hold_pending_twc","enabled":False}
    return records,errors,stats

def run(day,states=DEFAULT_STATES,days=365):
    path=ROOT/"snapshots"/day/f"warn-{day}.jsonl.gz"
    if path.exists():
        raise RuntimeError(f"Snapshot already exists; refusing to overwrite {path}")
    # Validate states before creating a client or requesting anything.
    for st in states:
        if st.upper()=="TX":
            raise ValueError("Texas WARN is disabled: hold_pending_twc")
        if st.upper() not in DEFAULT_STATES:
            raise ValueError("Unsupported WARN state: "+st)
    http=WarnHttp(day)
    records,errors,stats=collect(http,day,states,days)
    if len(errors)==len(set(s.upper() for s in states)):
        raise RuntimeError("All WARN sources failed: "+canonical(errors))
    return save_snapshot(day,"warn",records,WARN_LIMIT,mode="accumulate",errors=errors,
        metadata={"cadence":"weekly","weekday":"Monday","enabled_states":list(DEFAULT_STATES),
                  "disabled_states":{"TX":"hold_pending_twc"},"lookback_days":days,"states":stats,
                  "retention":"Historical WARN notices are retained when they leave the source window."})

if __name__=="__main__":
    p=parser(__doc__)
    p.add_argument("--states",nargs="+",default=list(DEFAULT_STATES),help="PA and/or AL; TX is held pending TWC")
    p.add_argument("--days",type=int,default=365)
    a=p.parse_args()
    try:
        print(json.dumps(run(a.date,[s.upper() for s in a.states],a.days),indent=2))
    finally:
        refresh_manifest(a.date)
