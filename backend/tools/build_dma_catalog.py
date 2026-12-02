"""One-off builder for data/us_dmas.json: 2025-26 Nielsen DMA names/ranks (public list) + principal-city geocode (HERE) + IANA zone."""
import json, os, re, sys
from pathlib import Path
import httpx
from dotenv import load_dotenv
from timezonefinder import TimezoneFinder

load_dotenv(Path(__file__).parents[1] / ".env", override=True)
RAW = """New York|NY;Los Angeles|CA;Chicago|IL;Dallas–Fort Worth|TX;Philadelphia|PA;Houston|TX;Atlanta|GA;Washington, D.C. (Hagerstown)|DC;San Francisco–Oakland–San Jose|CA;Boston (Manchester)|MA;Tampa–St. Petersburg (Sarasota)|FL;Phoenix (Prescott)|AZ;Seattle–Tacoma|WA;Detroit|MI;Orlando–Daytona Beach–Melbourne|FL;Minneapolis–St. Paul|MN;Denver|CO;Miami–Fort Lauderdale|FL;Cleveland–Akron (Canton)|OH;Sacramento–Stockton–Modesto|CA;Charlotte|NC;Raleigh–Durham (Fayetteville)|NC;Portland, OR|OR;St. Louis|MO;Nashville|TN;Indianapolis|IN;Pittsburgh|PA;Salt Lake City|UT;Baltimore|MD;San Diego|CA;San Antonio|TX;Kansas City|MO;Hartford–New Haven|CT;Austin, TX|TX;Columbus, OH|OH;Greenville–Spartanburg–Asheville–Anderson|SC;Cincinnati|OH;Milwaukee|WI;West Palm Beach–Fort Pierce|FL;Las Vegas|NV;Jacksonville|FL;Harrisburg–Lancaster–Lebanon–York|PA;Grand Rapids–Kalamazoo–Battle Creek|MI;Norfolk–Portsmouth–Newport News|VA;Birmingham (Anniston and Tuscaloosa)|AL;Greensboro–High Point–Winston-Salem|NC;Oklahoma City|OK;Albuquerque–Santa Fe|NM;Louisville|KY;New Orleans|LA;Memphis|TN;Providence–New Bedford|RI;Fort Myers–Naples|FL;Fresno–Visalia|CA;Buffalo|NY;Richmond–Petersburg|VA;Mobile–Pensacola (Fort Walton Beach)|AL;Little Rock–Pine Bluff|AR;Wilkes-Barre–Scranton–Hazleton|PA;Knoxville|TN;Tulsa|OK;Albany–Schenectady–Troy|NY;Lexington|KY;Dayton|OH;Tucson (Sierra Vista)|AZ;Spokane|WA;Des Moines–Ames|IA;Green Bay–Appleton|WI;Honolulu|HI;Roanoke–Lynchburg|VA;Wichita–Hutchinson|KS;Flint–Saginaw–Bay City|MI;Omaha|NE;Springfield, MO|MO;Huntsville–Decatur (Florence)|AL;Columbia, SC|SC;Madison|WI;Portland–Auburn|ME;Rochester, NY|NY;Harlingen–Weslaco–Brownsville–McAllen|TX;Toledo|OH;Charleston–Huntington|WV;Waco–Temple–Bryan|TX;Savannah|GA;Charleston, SC|SC;Chattanooga|TN;Colorado Springs–Pueblo|CO;Syracuse|NY;El Paso (Las Cruces)|TX;Paducah–Cape Girardeau–Harrisburg|KY;Shreveport–Texarkana|LA;Champaign–Urbana–Springfield–Decatur|IL;Burlington–Plattsburgh|VT;Cedar Rapids–Waterloo–Iowa City–Dubuque|IA;Baton Rouge|LA;Fort Smith–Fayetteville–Springdale–Rogers|AR;Myrtle Beach–Florence|SC;Boise|ID;Jackson, MS|MS;South Bend–Elkhart|IN;Tri-Cities, TN-VA|TN:Johnson City;Greenville–New Bern–Washington|NC;Reno|NV;Davenport–Rock Island–Moline|IA;Tallahassee–Thomasville|FL;Tyler–Longview (Lufkin–Nacogdoches)|TX;Lincoln–Hastings–Kearney|NE;Augusta–Aiken|GA;Evansville|IN;Fort Wayne|IN;Sioux Falls (Mitchell)|SD;Johnstown–Altoona–State College|PA;Fargo–Valley City|ND;Yakima–Pasco–Richland–Kennewick|WA;Springfield–Holyoke|MA;Traverse City–Cadillac|MI;Lansing|MI;Youngstown|OH;Macon|GA;Eugene|OR;Montgomery–Selma|AL;Peoria–Bloomington|IL;Santa Barbara–Santa Maria–San Luis Obispo|CA;Lafayette, LA|LA;Bakersfield|CA;Wilmington, NC|NC;Columbus, GA|GA;Monterey–Salinas|CA;La Crosse–Eau Claire|WI;Corpus Christi|TX;Salisbury|MD;Amarillo|TX;Wausau–Rhinelander|WI;Columbus–Tupelo–West Point–Starkville|MS:Tupelo;Columbia–Jefferson City|MO;Chico–Redding|CA;Rockford|IL;Duluth–Superior|MN;Medford–Klamath Falls|OR;Lubbock|TX;Topeka|KS;Monroe–El Dorado|LA;Beaumont–Port Arthur|TX;Odessa–Midland|TX;Palm Springs|CA;Anchorage|AK;Minot–Bismarck–Dickinson (Williston)|ND:Bismarck;Panama City|FL;Sioux City|IA;Wichita Falls–Lawton|TX;Joplin–Pittsburg|MO;Albany, GA|GA;Rochester–Mason City–Austin|MN;Erie|PA;Idaho Falls–Pocatello (Jackson)|ID;Bangor|ME;Gainesville|FL;Biloxi–Gulfport|MS;Terre Haute|IN;Sherman–Ada|TX;Missoula|MT;Binghamton|NY;Wheeling–Steubenville|WV;Yuma–El Centro|AZ;Billings|MT;Abilene–Sweetwater|TX;Bluefield–Beckley–Oak Hill|WV;Hattiesburg–Laurel|MS;Rapid City|SD;Dothan|AL;Utica|NY;Clarksburg–Weston|WV;Harrisonburg|VA;Jackson, TN|TN;Quincy–Hannibal–Keokuk|IL;Charlottesville|VA;Lake Charles|LA;Elmira (Corning)|NY;Watertown|NY;Bowling Green|KY;Marquette|MI;Jonesboro|AR;Alexandria, LA|LA;Laredo|TX;Butte–Bozeman|MT;Bend, OR|OR;Grand Junction–Montrose|CO;Twin Falls|ID;Lafayette, IN|IN;Lima|OH;Great Falls|MT;Meridian|MS;Cheyenne–Scottsbluff|WY;Parkersburg|WV;Greenwood–Greenville|MS;Eureka|CA;San Angelo|TX;Casper–Riverton|WY;Mankato|MN;Ottumwa–Kirksville|IA;St. Joseph|MO;Fairbanks|AK;Zanesville|OH;Victoria|TX;Helena|MT;Presque Isle|ME;Juneau|AK;Alpena|MI;North Platte|NE"""


def principal(name: str) -> str:
    base = re.sub(r"\s*\(.*?\)", "", name).split("–")[0].split(",")[0].strip()
    return {"Washington": "Washington", "Tri-Cities": "Johnson City"}.get(base, base)


def slug(name: str, st: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", f"{re.sub(r'[(),.]', '', name)}-{st}".lower()).strip("-")[:40]


def main():
    key, tf, out = os.environ["HERE_API_KEY"], TimezoneFinder(), []
    with httpx.Client(timeout=20) as c:
        for rank, entry in enumerate(RAW.split(";"), 1):
            name, rest = entry.split("|")
            st, _, override = rest.partition(":")
            city = override or principal(name)
            r = c.get("https://geocode.search.hereapi.com/v1/geocode",
                      params={"q": f"{city}, {st}, USA", "types": "city", "limit": 1, "apiKey": key}).json()
            item = (r.get("items") or [None])[0]
            if not item:
                print("NO GEOCODE", name, file=sys.stderr)
                continue
            p = item["position"]
            out.append({"slug": slug(name, st), "rank": rank, "name": name, "state": st, "principal_city": city,
                        "lat": round(p["lat"], 5), "lng": round(p["lng"], 5),
                        "timezone": tf.timezone_at(lat=p["lat"], lng=p["lng"])})
    path = Path(__file__).parents[1] / "data" / "us_dmas.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=0))
    print(len(out), "written")


if __name__ == "__main__":
    main()
