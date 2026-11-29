"""
US LOCATION WORDS (plain code, no guessing)
===========================================
Finds exact words on a saved page or in a headline that state a US location.
Only these shapes count, so a customer's city or a privacy notice that says
"residents of Texas" does not:
  1. a street-style address        "Seattle, WA 98109"
  2. headquarters wording          "headquartered in Atlanta", "US HQ ..."
  3. an offices list               "Our Offices Dallas"
  4. "<US place>-based" / "<US place> cybersecurity startup"
It will miss other wordings; then the location stays "not found".
"""
import re

STATES = ("Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|"
          "Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|"
          "Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|"
          "North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|"
          "Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming")
CITIES = ("San Francisco|New York|Austin|Boston|Seattle|Palo Alto|Atlanta|Chicago|Denver|Dallas|Houston|Columbus|"
          "Bentonville|Birmingham|Clearwater|Tampa|Miami|Los Angeles|San Diego|San Jose|Sunnyvale|Mountain View|"
          "Menlo Park|Redwood City|Washington, D\\.C\\.|Arlington|Reston|Raleigh|Nashville|Portland|Salt Lake City|"
          "Pittsburgh|Philadelphia|Baltimore|Detroit|Minneapolis|Phoenix|Silicon Valley|Bay Area|Santa Clara|"
          "Redmond|Herndon|McLean|Boulder|Portsmouth")
ABBR = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|"
        "OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC")
PLACE = rf"(?:{CITIES}|{STATES})"

ADDRESS = re.compile(rf"\b[A-Z][a-zA-Z]+(?:[ ][A-Z][a-zA-Z]+)?,\s(?:{ABBR})\s\d{{5}}\b")
HQ = re.compile(rf"(?i:\bheadquarter(?:s|ed)?\b|\bUS HQ\b)[^.!?]{{0,60}}?\b{PLACE}\b")
OFFICES = re.compile(rf"(?i:\boffices\b)[ :\-]{{1,4}}\b{PLACE}\b")
BASED = re.compile(rf"\b{PLACE}(?:-based|\s+(?:cybersecurity\s+|cyber\s+|AI security\s+|security\s+)?startup)")


def find_us(text):
    """Returns the exact words that state a US location, or None."""
    text = " ".join(text.split())
    for rx in (HQ, ADDRESS, OFFICES, BASED):
        m = rx.search(text)
        if m:
            return m.group(0)
    return None
