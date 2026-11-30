import os, re, json, difflib, datetime as dt, time, math, unicodedata
import base64
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote
import requests
import datalayer as dl
from indic_transliteration import sanscript
from flask import Flask, request, jsonify, send_from_directory

BASE = Path(__file__).parent
app = Flask(__name__, static_folder=str(BASE / "static"))
if not os.getenv("DATA_GOV_API_KEY") or not os.getenv("SARVAM_API_KEY"):
    env_file = BASE / ".env"
    if env_file.exists():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            name = name.strip()
            value = value.strip().strip('"').strip("'")
            if name and name not in os.environ:
                os.environ[name] = value
KEY = os.getenv("DATA_GOV_API_KEY", "").strip()
RES = dl.resource_id()
SARVAM_KEY = os.getenv("SARVAM_API_KEY", "").strip()
SARVAM_MODEL = os.getenv("SARVAM_MODEL", "saaras:v3")
SARVAM_MODE = os.getenv("SARVAM_MODE", "transcribe")
dl.KEY = KEY
dl.RES = RES
CACHE = Path(os.getenv("CACHE_FILE", "/tmp/kisanly_history.json"))
LOCAL = json.loads((BASE / "data" / "markets_local.json").read_text(encoding="utf-8"))
LOCAL_BY_EN = {v["en"].casefold(): v for v in LOCAL.values()}

CROPS = {
    "onion": ["onion", "kanda", "kande", "pyaaz", "pyaz", "प्याज", "पयाज", "कांदा", "कांदे", "कांद्याचा", "कांद्या"],
    "tomato": ["tomato", "tamatar", "tamata", "टमाटर", "टोमॅटो", "टोमाटो"],
    "soybean": ["soybean", "soyabean", "soyabin", "soya", "सोयाबीन", "सोयाबिन"],
    "cotton": ["cotton", "kapas", "kapus", "कपास", "कापूस", "कापसा"],
    "wheat": ["wheat", "gehu", "gahu", "गेहूं", "गेहूँ", "गेहु", "गहू", "गव्हा"],
    "rice": ["rice", "chawal", "chaval", "tandul", "tandla", "चावल", "भात", "तांदूळ", "तांदुळ"],
    "maize": ["maize", "corn", "makka", "maka", "मक्का", "मकई", "मका"],
    "potato": ["potato", "aloo", "आलू", "बटाटा"],
    "garlic": ["garlic", "lahsun", "lasun", "लहसुन", "लसूण"],
    "banana": ["banana", "kela", "kele", "केला", "केळी"],
    "groundnut": ["groundnut", "peanut", "moongphali", "shengdana", "मूंगफली", "शेंगदाणा", "शेंगदाणे"],
    "chickpea": ["chickpea", "chana", "gram", "harbhara", "चना", "हरभरा", "हरभरे"],
    "chilli": ["chilli", "chili", "mirchi", "मिर्च", "मिरची"],
}
API_CROP = {
    "onion": "Onion", "tomato": "Tomato", "soybean": "Soyabean", "cotton": "Cotton", "wheat": "Wheat",
    "rice": "Rice", "maize": "Maize", "potato": "Potato", "garlic": "Garlic", "banana": "Banana",
    "groundnut": "Groundnut", "chickpea": "Gram", "chilli": "Green Chilli",
}
CROP_NAME = {
    "hi": {
        "onion": "प्याज", "tomato": "टमाटर", "soybean": "सोयाबीन", "cotton": "कपास", "wheat": "गेहूं",
        "rice": "चावल", "maize": "मक्का", "potato": "आलू", "garlic": "लहसुन", "banana": "केला",
        "groundnut": "मूंगफली", "chickpea": "चना", "chilli": "हरी मिर्च",
    },
    "mr": {
        "onion": "कांदा", "tomato": "टोमॅटो", "soybean": "सोयाबीन", "cotton": "कापूस", "wheat": "गहू",
        "rice": "तांदूळ", "maize": "मका", "potato": "बटाटा", "garlic": "लसूण", "banana": "केळी",
        "groundnut": "शेंगदाणे", "chickpea": "हरभरा", "chilli": "मिरची",
    },
    "en": {
        "onion": "onion", "tomato": "tomato", "soybean": "soybean", "cotton": "cotton", "wheat": "wheat",
        "rice": "rice", "maize": "maize", "potato": "potato", "garlic": "garlic", "banana": "banana",
        "groundnut": "groundnut", "chickpea": "chickpea", "chilli": "green chilli",
    },
}
CROP_GEN = {  # Marathi possessive form, e.g. "कांद्याचा भाव"
    "hi": CROP_NAME["hi"], "en": CROP_NAME["en"],
    "mr": {
        "onion": "कांद्याचा", "tomato": "टोमॅटोचा", "soybean": "सोयाबीनचा", "cotton": "कापसाचा", "wheat": "गव्हाचा",
        "rice": "तांदळाचा", "maize": "मक्याचा", "potato": "बटाट्याचा", "garlic": "लसणाचा",
        "banana": "केळीचा", "groundnut": "शेंगदाण्याचा", "chickpea": "हरभऱ्याचा", "chilli": "मिरचीचा",
    },
}
for _lang, _labels in dl.LANG_CROP_LABELS.items():
    CROP_NAME[_lang] = _labels
    CROP_GEN[_lang] = _labels
MARKETS = {
    "Lasalgaon": ["lasalgaon", "lasalgav", "lasalgao", "lasalgam", "लासलगाव", "लासलगांव", "लासलगाँव"],
    "Pimpalgaon": ["pimpalgaon", "pimpalgav", "पिंपळगाव", "पिंपलगांव", "पिंपलगाँव", "पिंपलगाव"],
    "Nashik": ["nashik", "nasik", "नाशिक", "नासिक"],
    "Yeola": ["yeola", "येवला", "येवले"],
    "Indore": ["indore", "इंदौर", "इंदूर"],
    "Rajkot": ["rajkot", "राजकोट"],
    "Hubli": ["hubli", "हुबळी", "हुबली"],
    "Jaipur": ["jaipur", "जयपुर", "जयपूर"],
    "Lucknow": ["lucknow", "लखनऊ", "लखनौ"],
}
MARKET_NAME = {
    "hi": {
        "Lasalgaon": "लासलगाँव", "Pimpalgaon": "पिंपलगाँव", "Nashik": "नासिक", "Yeola": "येवला", "Indore": "इंदौर",
        "Rajkot": "राजकोट", "Hubli": "हुबली", "Jaipur": "जयपुर", "Lucknow": "लखनऊ",
    },
    "mr": {
        "Lasalgaon": "लासलगाव", "Pimpalgaon": "पिंपळगाव", "Nashik": "नाशिक", "Yeola": "येवला", "Indore": "इंदूर",
        "Rajkot": "राजकोट", "Hubli": "हुबळी", "Jaipur": "जयपूर", "Lucknow": "लखनौ",
    },
    "en": {},
}
for _lang in ("bn", "gu", "kn", "pa", "ta", "te"):
    MARKET_NAME[_lang] = {}
STATES = dl.STATE_NAMES
DEFAULT_MARKET = {
    "Maharashtra": "Lasalgaon", "Madhya Pradesh": "Indore", "Gujarat": "Rajkot",
    "Karnataka": "Hubli", "Rajasthan": "Jaipur", "Uttar Pradesh": "Lucknow",
}
MARKET_STATE = {
    "Lasalgaon": "Maharashtra", "Pimpalgaon": "Maharashtra", "Nashik": "Maharashtra", "Yeola": "Maharashtra",
    "Indore": "Madhya Pradesh", "Rajkot": "Gujarat", "Hubli": "Karnataka", "Jaipur": "Rajasthan",
    "Lucknow": "Uttar Pradesh",
}
STATE_OF = {market: state for market, state in MARKET_STATE.items()}
DISTRICT = {
    "Lasalgaon": "Nashik", "Pimpalgaon": "Nashik", "Nashik": "Nashik", "Yeola": "Nashik", "Indore": "Indore",
    "Rajkot": "Rajkot", "Hubli": "Dharwad", "Jaipur": "Jaipur", "Lucknow": "Lucknow",
}
_NUMS = [("dedh sau", 150), ("dhai sau", 250), ("paanch sau", 500), ("panch sau", 500), ("pachas", 50),
         ("chalis", 40), ("tees", 30), ("bees", 20), ("das", 10), ("sau", 100),
         ("डेढ़ सौ", 150), ("ढाई सौ", 250), ("पाँच सौ", 500), ("पांच सौ", 500), ("पचास", 50), ("चालीस", 40),
         ("तीस", 30), ("बीस", 20), ("दस", 10), ("सौ", 100),
         ("दीडशे", 150), ("पाचशे", 500), ("शंभर", 100), ("पन्नास", 50), ("चाळीस", 40), ("वीस", 20), ("दहा", 10),
         ("পঞ্চাশ", 50), ("চল্লিশ", 40), ("বিশ", 20), ("দশ", 10), ("একশ", 100),
         ("પચાસ", 50), ("ચાલીસ", 40), ("વીસ", 20), ("દસ", 10), ("સો", 100),
         ("ಐವತ್ತು", 50), ("ನಲವತ್ತು", 40), ("ಇಪ್ಪತ್ತು", 20), ("ಹತ್ತು", 10), ("ನೂರು", 100),
         ("ਪੰਜਾਹ", 50), ("ਚਾਲੀ", 40), ("ਵੀਹ", 20), ("ਦਸ", 10), ("ਸੌ", 100),
         ("ஐம்பது", 50), ("நாற்பது", 40), ("இருபது", 20), ("பத்து", 10), ("நூறு", 100),
         ("యాభై", 50), ("నలభై", 40), ("ఇరవై", 20), ("పది", 10), ("వంద", 100)]
NUMS = sorted(_NUMS, key=lambda x: -len(x[0]))
_HUNDRED_WORDS = (
    "hundred", "sau", "shambhar", "shambar", "सौ", "शंभर", "একশ", "শত",
    "સો", "ನೂರು", "ਸੌ", "நூறு", "వంద",
)
_FIFTEEN_WORDS = (
    "fifteen", "pandrah", "pandra", "पंद्रह", "पंधरा", "পনেরো", "পনের",
    "પંદર", "ಹದಿನೈದು", "ਪੰਦਰਾਂ", "பதினைந்து", "పదిహేను",
)
_CITY_TRANSLITERATION_SCHEMES = (
    sanscript.BENGALI, sanscript.GUJARATI, sanscript.KANNADA,
    sanscript.GURMUKHI, sanscript.TAMIL, sanscript.TELUGU,
)
_CITY_LOCATION_SUFFIXES = (
    "में", "मे", "पर", "से", "पास", "मध्ये", "मधून", "जवळ",
    "এ", "তে", "থেকে", "কাছে", "માં", "થી",
    "ನಲ್ಲಿ", "ಗೆ", "ದಿಂದ", "ಹತ್ತಿರ", "ਵਿੱਚ", "ਵਿਚ", "ਤੋਂ",
    "இல்", "வில்", "க்கு", "இருந்து", "లో", "కు", "నుండి", "దగ్గర",
)
_CITY_VIRAMAS = "\u094d\u09cd\u0acd\u0ccd\u0a4d\u0bcd\u0c4d"
MONTHS = {
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "mr": ["जानेवारी", "फेब्रुवारी", "मार्च", "एप्रिल", "मे", "जून", "जुलै", "ऑगस्ट", "सप्टेंबर", "ऑक्टोबर", "नोव्हेंबर", "डिसेंबर"],
    "bn": ["জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর"],
    "gu": ["જાન્યુઆરી", "ફેબ્રુઆરી", "માર્ચ", "એપ્રિલ", "મે", "જૂન", "જુલાઈ", "ઑગસ્ટ", "સપ્ટેમ્બર", "ઑક્ટોબર", "નવેમ્બર", "ડિસેમ્બર"],
    "kn": ["ಜನವರಿ", "ಫೆಬ್ರವರಿ", "ಮಾರ್ಚ್", "ಏಪ್ರಿಲ್", "ಮೇ", "ಜೂನ್", "ಜುಲೈ", "ಆಗಸ್ಟ್", "ಸೆಪ್ಟೆಂಬರ್", "ಅಕ್ಟೋಬರ್", "ನವೆಂಬರ್", "ಡಿಸೆಂಬರ್"],
    "pa": ["ਜਨਵਰੀ", "ਫਰਵਰੀ", "ਮਾਰਚ", "ਅਪ੍ਰੈਲ", "ਮਈ", "ਜੂਨ", "ਜੁਲਾਈ", "ਅਗਸਤ", "ਸਤੰਬਰ", "ਅਕਤੂਬਰ", "ਨਵੰਬਰ", "ਦਸੰਬਰ"],
    "ta": ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"],
    "te": ["జనవరి", "ఫిబ్రవరి", "మార్చి", "ఏప్రిల్", "మే", "జూన్", "జూలై", "ఆగస్టు", "సెప్టెంబర్", "అక్టోబర్", "నవంబర్", "డిసెంబర్"],
}


DEV = {  # English market/district name (lowercase) -> Devanagari spellings (first is shown)
 "lasalgaon": ["लासलगाव", "लासलगांव", "लासलगाँव"], "pimpalgaon": ["पिंपळगाव", "पिंपलगाव", "पिंपलगांव", "पिंपळगांव", "पिंपलगाँव"],
 "nashik": ["नाशिक", "नासिक"], "yeola": ["येवला"], "manmad": ["मनमाड"], "malegaon": ["मालेगाव", "मालेगांव"],
 "sinnar": ["सिन्नर"], "niphad": ["निफाड"], "chandwad": ["चांदवड"], "kalwan": ["कळवण", "कलवण"], "dindori": ["दिंडोरी"],
 "nandgaon": ["नांदगाव", "नांदगांव"], "umrane": ["उमराणे"], "sangamner": ["संगमनेर"], "ahmednagar": ["अहमदनगर"],
 "ahilyanagar": ["अहिल्यानगर"], "rahuri": ["राहुरी"], "shrirampur": ["श्रीरामपूर"], "kopargaon": ["कोपरगाव", "कोपरगांव"],
 "pune": ["पुणे", "पुना"], "mumbai": ["मुंबई", "मुम्बई"], "nagpur": ["नागपूर", "नागपुर"], "solapur": ["सोलापूर", "सोलापुर"],
 "satara": ["सातारा"], "kolhapur": ["कोल्हापूर", "कोल्हापुर"], "sangli": ["सांगली"], "jalgaon": ["जळगाव", "जलगांव", "जळगांव"],
 "dhule": ["धुळे", "धुले"], "nandurbar": ["नंदुरबार"], "amravati": ["अमरावती"], "akola": ["अकोला"], "latur": ["लातूर", "लातुर"],
 "aurangabad": ["औरंगाबाद"], "chhatrapati sambhajinagar": ["छत्रपती संभाजीनगर", "संभाजीनगर"], "beed": ["बीड"],
 "jalna": ["जालना"], "parbhani": ["परभणी"], "nanded": ["नांदेड"], "yavatmal": ["यवतमाळ"], "wardha": ["वर्धा"],
 "chandrapur": ["चंद्रपूर", "चंद्रपुर"], "buldhana": ["बुलढाणा", "बुलढाना"], "washim": ["वाशिम"], "hingoli": ["हिंगोली"],
 "osmanabad": ["उस्मानाबाद"], "dharashiv": ["धाराशिव"], "pandharpur": ["पंढरपूर"], "baramati": ["बारामती"],
 "karad": ["कराड"], "junnar": ["जुन्नर"], "indapur": ["इंदापूर"], "indore": ["इंदौर", "इंदूर"], "bhopal": ["भोपाल"],
 "ujjain": ["उज्जैन"], "ahmedabad": ["अहमदाबाद"], "rajkot": ["राजकोट"], "hubli": ["हुबळी", "हुबली"], "jaipur": ["जयपुर"],
 "lucknow": ["लखनऊ"], "delhi": ["दिल्ली"],
}

@lru_cache(maxsize=4096)
def market_aliases(name):
    base = market_city(name)
    aliases = {base}
    aliases.update(DEV.get(base.casefold(), []))
    local = LOCAL_BY_EN.get(base.casefold())
    devanagari = {
        alias for alias in aliases
        if any("\u0900" <= char <= "\u097f" for char in alias)
    }
    if local:
        aliases.update((local["hi"], local["mr"]))
        devanagari.update((local["hi"], local["mr"]))
    generated = sanscript.transliterate(base.lower(), sanscript.ITRANS, sanscript.DEVANAGARI)
    if any("\u0900" <= char <= "\u097f" for char in generated):
        generated = generated.rstrip(_CITY_VIRAMAS)
        aliases.add(generated)
        devanagari.add(generated)
    for alias in devanagari:
        for scheme in _CITY_TRANSLITERATION_SCHEMES:
            translated = sanscript.transliterate(alias, sanscript.DEVANAGARI, scheme)
            aliases.add(translated)
            aliases.add(translated.rstrip(_CITY_VIRAMAS))
    return tuple(sorted((alias for alias in aliases if alias), key=len, reverse=True))

def _wordchar(char):
    return bool(char) and unicodedata.category(char)[0] in "LMN"

def _native_market_alias_match(text, alias):
    start = 0
    while True:
        index = text.find(alias, start)
        if index < 0:
            return False
        before = text[index - 1] if index else ""
        if not _wordchar(before):
            end = index + len(alias)
            after = text[end] if end < len(text) else ""
            if not _wordchar(after):
                return True
            tail = text[end:]
            if any(tail.startswith(suffix) for suffix in _CITY_LOCATION_SUFFIXES):
                return True
        start = index + 1

def disp_market(m, lang):
    base = market_city(m)
    if lang == "en":
        return base
    local = next((v for v in LOCAL.values() if v["en"].casefold() == base.casefold()), None)
    return (MARKET_NAME.get(lang, {}).get(m) or
            (local.get(lang) if local and lang in ("hi", "mr") else None) or
            (DEV.get(base.lower(), [base])[0] if lang in ("hi", "mr") else base))

def disp_district(dname, lang):
    return dname if lang not in ("hi", "mr") or not dname else DEV.get(dname.lower(), [dname])[0]

NOTE = {
 "hi": ["Kisanly - बिक्री नोट", "फसल: {crop}", "मात्रा: {q} क्विंटल", "मंडी: {market}",
        "संदर्भ औसत भाव: ₹{modal} प्रति क्विंटल ({date})", "अनुमानित मूल्य: ₹{lo} से ₹{hi}",
        "ध्यान दें: यह मंडी का दर्ज थोक भाव है, पक्का भाव नहीं।"],
 "mr": ["Kisanly - विक्री नोंद", "पीक: {crop}", "प्रमाण: {q} क्विंटल", "बाजार: {market}",
        "संदर्भ सरासरी भाव: ₹{modal} प्रति क्विंटल ({date})", "अंदाजे किंमत: ₹{lo} ते ₹{hi}",
        "लक्षात ठेवा: हा बाजारातील नोंदवलेला घाऊक भाव आहे, पक्का भाव नाही."],
 "en": ["Sale note (Kisanly)", "Crop: {crop}", "Quantity: {q} quintal", "Mandi: {market}",
        "Reference modal price: Rs {modal}/quintal ({date})", "Estimated value range: Rs {lo} to Rs {hi}",
        "Note: reported wholesale price, not a guaranteed offer."],
 "bn": ["Kisanly - বিক্রির নোট", "ফসল: {crop}", "পরিমাণ: {q} কুইন্টাল", "বাজার: {market}",
        "রেফারেন্স গড় দর: প্রতি কুইন্টাল {modal} টাকা ({date})", "আনুমানিক মূল্য: {lo} থেকে {hi} টাকা",
        "মনে রাখবেন: এটি নথিভুক্ত পাইকারি দর, নিশ্চিত প্রস্তাব নয়।"],
 "gu": ["Kisanly - વેચાણ નોંધ", "પાક: {crop}", "જથ્થો: {q} ક્વિન્ટલ", "બજાર: {market}",
        "સંદર્ભ સરેરાશ ભાવ: પ્રતિ ક્વિન્ટલ ₹{modal} ({date})", "અંદાજિત કિંમત: ₹{lo} થી ₹{hi}",
        "નોંધ: આ નોંધાયેલ જથ્થાબંધ ભાવ છે, ખાતરીપૂર્વકની ઓફર નથી."],
 "kn": ["Kisanly - ಮಾರಾಟದ ಟಿಪ್ಪಣಿ", "ಬೆಳೆ: {crop}", "ಪ್ರಮಾಣ: {q} ಕ್ವಿಂಟಾಲ್", "ಮಾರುಕಟ್ಟೆ: {market}",
        "ಉಲ್ಲೇಖ ಸರಾಸರಿ ಬೆಲೆ: ಪ್ರತಿ ಕ್ವಿಂಟಾಲ್ ₹{modal} ({date})", "ಅಂದಾಜು ಮೌಲ್ಯ: ₹{lo} ರಿಂದ ₹{hi}",
        "ಗಮನಿಸಿ: ಇದು ದಾಖಲಾದ ಸಗಟು ಬೆಲೆ, ಖಚಿತ ಕೊಡುಗೆಯಲ್ಲ."],
 "pa": ["Kisanly - ਵਿਕਰੀ ਨੋਟ", "ਫ਼ਸਲ: {crop}", "ਮਾਤਰਾ: {q} ਕੁਇੰਟਲ", "ਮੰਡੀ: {market}",
        "ਹਵਾਲਾ ਔਸਤ ਭਾਅ: ₹{modal} ਪ੍ਰਤੀ ਕੁਇੰਟਲ ({date})", "ਅੰਦਾਜ਼ਨ ਕੀਮਤ: ₹{lo} ਤੋਂ ₹{hi}",
        "ਨੋਟ: ਇਹ ਦਰਜ ਕੀਤਾ ਥੋਕ ਭਾਅ ਹੈ, ਪੱਕੀ ਪੇਸ਼ਕਸ਼ ਨਹੀਂ।"],
 "ta": ["Kisanly - விற்பனை குறிப்பு", "பயிர்: {crop}", "அளவு: {q} குவிண்டால்", "சந்தை: {market}",
        "குறிப்பு சராசரி விலை: குவிண்டாலுக்கு ₹{modal} ({date})", "மதிப்பிடப்பட்ட தொகை: ₹{lo} முதல் ₹{hi}",
        "குறிப்பு: இது பதிவு செய்யப்பட்ட மொத்த விலை; உறுதியான விலை அல்ல."],
 "te": ["Kisanly - అమ్మకం గమనిక", "పంట: {crop}", "పరిమాణం: {q} క్వింటాళ్లు", "మార్కెట్: {market}",
        "సూచన సగటు ధర: క్వింటాల్‌కు ₹{modal} ({date})", "అంచనా విలువ: ₹{lo} నుండి ₹{hi}",
        "గమనిక: ఇది నమోదైన టోకు ధర మాత్రమే, ఖచ్చితమైన ఆఫర్ కాదు."],
}

OFFER_TEXT = {
 "hi": {"ask": "व्यापारी का भाव कितने रुपये प्रति क्विंटल है?", "below": "व्यापारी का भाव ₹{offer} है, मंडी औसत ₹{avg} से ₹{diff} कम है{near}।", "near": " और न्यूनतम ₹{min} के करीब है", "low": "व्यापारी का भाव ₹{offer} है, मंडी औसत ₹{avg} से ₹{diff} कम और न्यूनतम ₹{min} से भी कम है।", "fair": "व्यापारी का भाव ₹{offer} है, आज की मंडी सीमा ₹{min} से ₹{max} के अंदर है; औसत ₹{avg} है।", "high": "व्यापारी का भाव ₹{offer} है, आज के अधिकतम मंडी भाव ₹{max} से ऊपर है; औसत ₹{avg} है।"},
 "mr": {"ask": "व्यापारी किती रुपये प्रति क्विंटल भाव देत आहे?", "below": "व्यापाऱ्याचा भाव ₹{offer} आहे, बाजाराच्या सरासरी ₹{avg} पेक्षा ₹{diff} कमी आहे{near}.", "near": " आणि किमान ₹{min} च्या जवळ आहे", "low": "व्यापाऱ्याचा भाव ₹{offer} आहे, बाजाराच्या सरासरी ₹{avg} पेक्षा ₹{diff} कमी आणि किमान ₹{min} पेक्षाही कमी आहे.", "fair": "व्यापाऱ्याचा भाव ₹{offer} आहे, आजच्या बाजारभावाच्या ₹{min} ते ₹{max} मर्यादेत आहे; सरासरी ₹{avg} आहे.", "high": "व्यापाऱ्याचा भाव ₹{offer} आहे, आजच्या कमाल बाजारभाव ₹{max} पेक्षा जास्त आहे; सरासरी ₹{avg} आहे."},
 "en": {"ask": "What price is the trader offering per quintal?", "below": "The offer is ₹{offer}, ₹{diff} below the mandi average of ₹{avg}{near}.", "near": " and close to the minimum of ₹{min}", "low": "The offer is ₹{offer}, ₹{diff} below the mandi average of ₹{avg}, and below the minimum of ₹{min}.", "fair": "The offer is ₹{offer}, within today's mandi range of ₹{min} to ₹{max}. The average is ₹{avg}.", "high": "The offer is ₹{offer}, above today's mandi maximum of ₹{max}. The average is ₹{avg}."},
 "bn": {"ask": "ব্যবসায়ী প্রতি কুইন্টালে কত দাম দিচ্ছেন?", "below": "প্রস্তাব ₹{offer}, বাজারের গড় ₹{avg}-এর চেয়ে ₹{diff} কম{near}।", "near": " এবং সর্বনিম্ন ₹{min}-এর কাছাকাছি", "low": "প্রস্তাব ₹{offer}, বাজারের গড় ₹{avg}-এর চেয়ে ₹{diff} কম এবং সর্বনিম্ন ₹{min}-এরও কম।", "fair": "প্রস্তাব ₹{offer}, আজকের বাজারদর ₹{min} থেকে ₹{max}-এর মধ্যে। গড় ₹{avg}।", "high": "প্রস্তাব ₹{offer}, আজকের সর্বোচ্চ বাজারদর ₹{max}-এর বেশি। গড় ₹{avg}।"},
 "gu": {"ask": "વેપારી પ્રતિ ક્વિન્ટલ કેટલો ભાવ આપે છે?", "below": "ઓફર ₹{offer} છે, બજારની સરેરાશ ₹{avg} કરતાં ₹{diff} ઓછી છે{near}.", "near": " અને લઘુત્તમ ₹{min}ની નજીક છે", "low": "ઓફર ₹{offer} છે, બજારની સરેરાશ ₹{avg} કરતાં ₹{diff} ઓછી અને લઘુત્તમ ₹{min}થી પણ ઓછી છે.", "fair": "ઓફર ₹{offer} છે, આજની બજાર મર્યાદા ₹{min}થી ₹{max}ની અંદર છે. સરેરાશ ₹{avg} છે.", "high": "ઓફર ₹{offer} આજના મહત્તમ બજારભાવ ₹{max}થી વધુ છે. સરેરાશ ₹{avg} છે."},
 "kn": {"ask": "ವ್ಯಾಪಾರಿ ಪ್ರತಿ ಕ್ವಿಂಟಾಲ್‌ಗೆ ಎಷ್ಟು ಬೆಲೆ ನೀಡುತ್ತಿದ್ದಾರೆ?", "below": "ಆಫರ್ ₹{offer}, ಮಾರುಕಟ್ಟೆ ಸರಾಸರಿ ₹{avg}ಗಿಂತ ₹{diff} ಕಡಿಮೆ{near}.", "near": " ಮತ್ತು ಕನಿಷ್ಠ ₹{min}ಕ್ಕೆ ಹತ್ತಿರವಿದೆ", "low": "ಆಫರ್ ₹{offer}, ಮಾರುಕಟ್ಟೆ ಸರಾಸರಿ ₹{avg}ಗಿಂತ ₹{diff} ಕಡಿಮೆ ಮತ್ತು ಕನಿಷ್ಠ ₹{min}ಗಿಂತಲೂ ಕಡಿಮೆ.", "fair": "ಆಫರ್ ₹{offer}, ಇಂದಿನ ಮಾರುಕಟ್ಟೆ ಬೆಲೆ ₹{min}ರಿಂದ ₹{max}ರ ಒಳಗಿದೆ. ಸರಾಸರಿ ₹{avg}.", "high": "ಆಫರ್ ₹{offer} ಇಂದಿನ ಗರಿಷ್ಠ ಮಾರುಕಟ್ಟೆ ಬೆಲೆ ₹{max}ಕ್ಕಿಂತ ಹೆಚ್ಚಾಗಿದೆ. ಸರಾಸರಿ ₹{avg}."},
 "pa": {"ask": "ਵਪਾਰੀ ਪ੍ਰਤੀ ਕੁਇੰਟਲ ਕਿੰਨਾ ਭਾਅ ਦੇ ਰਿਹਾ ਹੈ?", "below": "ਪੇਸ਼ਕਸ਼ ₹{offer} ਹੈ, ਮੰਡੀ ਦੀ ਔਸਤ ₹{avg} ਤੋਂ ₹{diff} ਘੱਟ ਹੈ{near}।", "near": " ਅਤੇ ਘੱਟੋ-ਘੱਟ ₹{min} ਦੇ ਨੇੜੇ ਹੈ", "low": "ਪੇਸ਼ਕਸ਼ ₹{offer} ਹੈ, ਮੰਡੀ ਦੀ ਔਸਤ ₹{avg} ਤੋਂ ₹{diff} ਘੱਟ ਅਤੇ ਘੱਟੋ-ਘੱਟ ₹{min} ਤੋਂ ਵੀ ਘੱਟ ਹੈ।", "fair": "ਪੇਸ਼ਕਸ਼ ₹{offer} ਅੱਜ ਦੀ ਮੰਡੀ ਹੱਦ ₹{min} ਤੋਂ ₹{max} ਦੇ ਅੰਦਰ ਹੈ। ਔਸਤ ₹{avg} ਹੈ।", "high": "ਪੇਸ਼ਕਸ਼ ₹{offer} ਅੱਜ ਦੇ ਵੱਧ ਤੋਂ ਵੱਧ ਮੰਡੀ ਭਾਅ ₹{max} ਤੋਂ ਉੱਪਰ ਹੈ। ਔਸਤ ₹{avg} ਹੈ।"},
 "ta": {"ask": "வியாபாரி ஒரு குவிண்டாலுக்கு எவ்வளவு விலை சொல்கிறார்?", "below": "சலுகை ₹{offer}, சந்தை சராசரி ₹{avg}-ஐ விட ₹{diff} குறைவு{near}.", "near": " மற்றும் குறைந்தபட்சம் ₹{min}-க்கு அருகில் உள்ளது", "low": "சலுகை ₹{offer}, சந்தை சராசரி ₹{avg}-ஐ விட ₹{diff} குறைவு; குறைந்தபட்சம் ₹{min}-க்கும் குறைவு.", "fair": "சலுகை ₹{offer}, இன்றைய சந்தை வரம்பான ₹{min} முதல் ₹{max} வரை உள்ளது. சராசரி ₹{avg}.", "high": "சலுகை ₹{offer}, இன்றைய அதிகபட்ச சந்தை விலையான ₹{max}-ஐ விட அதிகம். சராசரி ₹{avg}."},
 "te": {"ask": "వ్యాపారి క్వింటాల్‌కు ఎంత ధర ఇస్తున్నారు?", "below": "ఆఫర్ ₹{offer}, మార్కెట్ సగటు ₹{avg} కంటే ₹{diff} తక్కువ{near}.", "near": " మరియు కనిష్ఠ ధర ₹{min}కు దగ్గరగా ఉంది", "low": "ఆఫర్ ₹{offer}, మార్కెట్ సగటు ₹{avg} కంటే ₹{diff} తక్కువ, కనిష్ఠ ధర ₹{min} కంటే కూడా తక్కువ.", "fair": "ఆఫర్ ₹{offer}, నేటి మార్కెట్ ధర ₹{min} నుంచి ₹{max} పరిధిలో ఉంది. సగటు ₹{avg}.", "high": "ఆఫర్ ₹{offer}, నేటి గరిష్ఠ మార్కెట్ ధర ₹{max} కంటే ఎక్కువ. సగటు ₹{avg}."},
}
COST_LABELS = {
 "hi": {"commission": "कमीशन (%)", "transport": "ढुलाई खर्च (₹)", "net": "खर्च के बाद अनुमानित रकम",
        "optional": "वैकल्पिक", "hint": "बिना खर्च के नोट के लिए दोनों खाली छोड़ें।", "pair_error": "दोनों खर्च भरें या दोनों खाली छोड़ें।"},
 "mr": {"commission": "कमिशन (%)", "transport": "वाहतूक खर्च (₹)", "net": "खर्चानंतर अंदाजे रक्कम",
        "optional": "ऐच्छिक", "hint": "खर्चांशिवाय नोंदीसाठी दोन्ही रिकामे ठेवा.", "pair_error": "दोन्ही खर्च भरा किंवा दोन्ही रिकामे ठेवा."},
 "en": {"commission": "Commission (%)", "transport": "Transport cost (₹)", "net": "Estimated after-cost range",
        "optional": "optional", "hint": "Leave both blank to make a note without after-cost estimates.",
        "pair_error": "Enter both costs or leave both blank."},
 "bn": {"commission": "কমিশন (%)", "transport": "পরিবহন খরচ (₹)", "net": "খরচের পর আনুমানিক মূল্য",
        "optional": "ঐচ্ছিক", "hint": "খরচ-পরবর্তী হিসাব ছাড়া নোটের জন্য দুটিই ফাঁকা রাখুন।",
        "pair_error": "দুটো খরচই লিখুন, অথবা দুটোই ফাঁকা রাখুন।"},
 "gu": {"commission": "કમિશન (%)", "transport": "પરિવહન ખર્ચ (₹)", "net": "ખર્ચ પછીનો અંદાજ",
        "optional": "વૈકલ્પિક", "hint": "ખર્ચ પછીના અંદાજ વિના નોંધ માટે બંને ખાલી રાખો.",
        "pair_error": "બંને ખર્ચ દાખલ કરો અથવા બંને ખાલી રાખો."},
 "kn": {"commission": "ಕಮಿಷನ್ (%)", "transport": "ಸಾರಿಗೆ ವೆಚ್ಚ (₹)", "net": "ವೆಚ್ಚದ ನಂತರದ ಅಂದಾಜು",
        "optional": "ಐಚ್ಛಿಕ", "hint": "ವೆಚ್ಚದ ನಂತರದ ಅಂದಾಜಿಲ್ಲದ ಟಿಪ್ಪಣಿಗೆ ಎರಡನ್ನೂ ಖಾಲಿ ಬಿಡಿ.",
        "pair_error": "ಎರಡೂ ವೆಚ್ಚಗಳನ್ನು ನಮೂದಿಸಿ ಅಥವಾ ಎರಡನ್ನೂ ಖಾಲಿ ಬಿಡಿ."},
 "pa": {"commission": "ਕਮਿਸ਼ਨ (%)", "transport": "ਢੋਆ-ਢੁਆਈ ਖਰਚਾ (₹)", "net": "ਖਰਚੇ ਤੋਂ ਬਾਅਦ ਅੰਦਾਜ਼ਾ",
        "optional": "ਵਿਕਲਪਿਕ", "hint": "ਖਰਚੇ ਤੋਂ ਬਾਅਦ ਦੇ ਅੰਦਾਜ਼ੇ ਤੋਂ ਬਿਨਾਂ ਨੋਟ ਲਈ ਦੋਵੇਂ ਖਾਲੀ ਛੱਡੋ।",
        "pair_error": "ਦੋਵੇਂ ਖਰਚੇ ਭਰੋ ਜਾਂ ਦੋਵੇਂ ਖਾਲੀ ਛੱਡੋ।"},
 "ta": {"commission": "கமிஷன் (%)", "transport": "போக்குவரத்து செலவு (₹)", "net": "செலவுக்குப் பிந்தைய மதிப்பீடு",
        "optional": "விருப்பத்தேர்வு", "hint": "செலவுக்குப் பிந்தைய மதிப்பீடு இல்லாத குறிப்புக்கு இரண்டையும் காலியாக விடவும்.",
        "pair_error": "இரண்டு செலவுகளையும் உள்ளிடவும் அல்லது இரண்டையும் காலியாக விடவும்."},
 "te": {"commission": "కమీషన్ (%)", "transport": "రవాణా ఖర్చు (₹)", "net": "ఖర్చుల తర్వాత అంచనా",
        "optional": "ఐచ్ఛికం", "hint": "ఖర్చుల తర్వాత అంచనా లేని నోట్ కోసం రెండింటినీ ఖాళీగా ఉంచండి.",
        "pair_error": "రెండు ఖర్చులనూ నమోదు చేయండి లేదా రెండింటినీ ఖాళీగా ఉంచండి."},
}
NOTE_COST = {
 "hi": ["कमीशन: {commission}%", "ढुलाई खर्च: ₹{transport}", "खर्च के बाद अनुमानित रकम: ₹{net_lo} से ₹{net_hi}"],
 "mr": ["कमिशन: {commission}%", "वाहतूक खर्च: ₹{transport}", "खर्चानंतर अंदाजे रक्कम: ₹{net_lo} ते ₹{net_hi}"],
 "en": ["Commission: {commission}%", "Transport cost: ₹{transport}", "Estimated after-cost range: ₹{net_lo} to ₹{net_hi}"],
 "bn": ["কমিশন: {commission}%", "পরিবহন খরচ: ₹{transport}", "খরচের পর আনুমানিক মূল্য: ₹{net_lo} থেকে ₹{net_hi}"],
 "gu": ["કમિશન: {commission}%", "પરિવહન ખર્ચ: ₹{transport}", "ખર્ચ પછીનો અંદાજ: ₹{net_lo} થી ₹{net_hi}"],
 "kn": ["ಕಮಿಷನ್: {commission}%", "ಸಾರಿಗೆ ವೆಚ್ಚ: ₹{transport}", "ವೆಚ್ಚದ ನಂತರದ ಅಂದಾಜು: ₹{net_lo} ರಿಂದ ₹{net_hi}"],
 "pa": ["ਕਮਿਸ਼ਨ: {commission}%", "ਢੋਆ-ਢੁਆਈ ਖਰਚਾ: ₹{transport}", "ਖਰਚੇ ਤੋਂ ਬਾਅਦ ਅੰਦਾਜ਼ਾ: ₹{net_lo} ਤੋਂ ₹{net_hi}"],
 "ta": ["கமிஷன்: {commission}%", "போக்குவரத்து செலவு: ₹{transport}", "செலவுக்குப் பிந்தைய மதிப்பீடு: ₹{net_lo} முதல் ₹{net_hi}"],
 "te": ["కమీషన్: {commission}%", "రవాణా ఖర్చు: ₹{transport}", "ఖర్చుల తర్వాత అంచనా: ₹{net_lo} నుంచి ₹{net_hi}"],
}

T = {
 "hi": {
  "unit": "प्रति क्विंटल", "to": "से",
  "price": "{market} मंडी में {date} को {crop} का औसत भाव {modal} रुपये प्रति क्विंटल रहा। कम से कम {min}, ज़्यादा से ज़्यादा {max}। यह दर्ज किया गया थोक भाव है, आपको मिलने वाला भाव क्वालिटी और मात्रा पर निर्भर करेगा।",
  "up": " पिछले {days} दिनों में भाव {diff} रुपये बढ़ा है।", "down": " पिछले {days} दिनों में भाव {diff} रुपये घटा है।",
  "flat": " पिछले {days} दिनों से भाव लगभग वही है।", "few": " अभी सिर्फ़ {n} दिन का डेटा है, इसलिए रुझान पक्का नहीं।",
  "trend_none": "रुझान के लिए अभी डेटा नहीं है।",
  "compare": "{crop} के आसपास की मंडियाँ: ", "item": "{market} {modal} रुपये ({date})",
  "ask_crop": "किस फसल का भाव चाहिए? प्याज, टमाटर, सोयाबीन, कपास, गेहूं, चावल, मक्का, आलू, लहसुन, केला, मूंगफली, चना या मिर्च?",
  "no_data": "{market} में {crop} का भाव नहीं मिला। आसपास की मंडी देखें।",
  "live_timeout": " लाइव मंडी सेवा से जवाब नहीं मिला। अभी कोई भाव नहीं दिखाया जा रहा है।",
  "live_unavailable": " लाइव मंडी सेवा अभी उपलब्ध नहीं है।",
  "live_not_configured": " DATA_GOV_API_KEY सेट नहीं है। लाइव भाव पाने के लिए अपनी .env जाँचें।",
  "live_no_records": " चुनी हुई मंडी और फसल के लिए लाइव रिकॉर्ड नहीं मिला।",
  "ask_qty": "कितने क्विंटल हैं?",
  "confirm": "{qty} क्विंटल {crop}, {market}, संदर्भ भाव {modal} प्रति क्विंटल। सही है?",
  "unrelated": "मैं सिर्फ़ मंडी भाव बता सकता हूँ। फसल का नाम बोलिए।"},
 "mr": {
  "unit": "प्रति क्विंटल", "to": "ते",
  "price": "{market} बाजार समितीत {date} रोजी {cropg} सरासरी भाव {modal} रुपये प्रति क्विंटल होता. किमान {min}, कमाल {max}. हा नोंदवलेला घाऊक भाव आहे, प्रत्यक्ष भाव दर्जा आणि प्रमाणावर अवलंबून असतो.",
  "up": " गेल्या {days} दिवसांत भाव {diff} रुपयांनी वाढला आहे.", "down": " गेल्या {days} दिवसांत भाव {diff} रुपयांनी कमी झाला आहे.",
  "flat": " गेल्या {days} दिवसांपासून भाव जवळपास तसाच आहे.", "few": " सध्या फक्त {n} दिवसांचा डेटा आहे, त्यामुळे कल पक्का नाही.",
  "trend_none": "कल सांगण्यासाठी अजून डेटा नाही.",
  "compare": "{crop} साठी जवळचे बाजार: ", "item": "{market} {modal} रुपये ({date})",
  "ask_crop": "कोणत्या पिकाचा भाव हवा? कांदा, टोमॅटो, सोयाबीन, कापूस, गहू, तांदूळ, मका, बटाटा, लसूण, केळी, शेंगदाणे, हरभरा की मिरची?",
  "no_data": "{market} मध्ये {cropg} भाव मिळाला नाही. जवळचा बाजार पाहा.",
  "live_timeout": " लाईव्ह बाजारसेवेकडून उत्तर मिळाले नाही. सध्या कोणताही भाव दाखवला जात नाही.",
  "live_unavailable": " लाईव्ह बाजारसेवा सध्या उपलब्ध नाही.",
  "live_not_configured": " DATA_GOV_API_KEY सेट नाही. लाईव्ह भावांसाठी तुमची .env तपासा.",
  "live_no_records": " या बाजारासाठी आणि पिकासाठी लाईव्ह नोंद मिळाली नाही.",
  "ask_qty": "किती क्विंटल आहे?",
  "confirm": "{qty} क्विंटल {crop}, {market}, संदर्भ भाव {modal} प्रति क्विंटल. बरोबर आहे का?",
  "unrelated": "मी फक्त बाजारभाव सांगू शकतो. पिकाचे नाव सांगा."},
 "en": {
  "unit": "per quintal", "to": "to",
  "price": "On {date}, the modal price of {crop} at {market} was {modal} rupees per quintal. Minimum {min}, maximum {max}. This is a reported wholesale price; what you get depends on quality and quantity.",
  "up": " Over the last {days} days the price rose by {diff} rupees.", "down": " Over the last {days} days the price fell by {diff} rupees.",
  "flat": " The price has been about the same for {days} days.", "few": " Only {n} days of data so far, so the trend is not firm.",
  "trend_none": "Not enough data for a trend yet.",
  "compare": "Nearby markets for {crop}: ", "item": "{market} {modal} rupees ({date})",
  "ask_crop": "Which crop? Onion, tomato, soybean, cotton, wheat, rice, maize, potato, garlic, banana, groundnut, chickpea or chilli?",
  "no_data": "No price found for {crop} at {market}. Try a nearby market.",
  "live_timeout": " The live mandi service did not respond. No price is being shown.",
  "live_unavailable": " The live mandi service is currently unavailable.",
  "live_not_configured": " DATA_GOV_API_KEY is not set. Check your .env for live prices.",
  "live_no_records": " No live records were found for this crop and market.",
  "ask_qty": "How many quintals do you have?",
  "confirm": "{qty} quintals of {crop}, {market}, reference price {modal} per quintal. Correct?",
  "unrelated": "I can only tell mandi prices. Please say a crop name."},
 "bn": {
  "unit": "প্রতি কুইন্টাল", "to": "থেকে",
  "price": "{date} তারিখে {market} বাজারে {crop}-এর গড় দর ছিল প্রতি কুইন্টাল {modal} টাকা। সর্বনিম্ন {min}, সর্বোচ্চ {max}। এটি নথিভুক্ত পাইকারি দর; আপনার প্রাপ্ত দাম মান ও পরিমাণের উপর নির্ভর করবে।",
  "up": " গত {days} দিনে দর {diff} টাকা বেড়েছে।", "down": " গত {days} দিনে দর {diff} টাকা কমেছে।",
  "flat": " গত {days} দিন ধরে দর প্রায় একই আছে।", "few": " এখনও মাত্র {n} দিনের তথ্য আছে, তাই প্রবণতা নিশ্চিত নয়।",
  "trend_none": "প্রবণতা জানাতে এখনও যথেষ্ট তথ্য নেই।", "compare": "{crop}-এর কাছাকাছি বাজার: ",
  "item": "{market} {modal} টাকা ({date})", "ask_crop": "কোন ফসলের দাম জানতে চান? পেঁয়াজ, টমেটো, আলু, গম, চাল, সয়াবিন, তুলা বা ভুট্টা বলুন।",
  "no_data": "{market}-এ এখন {crop}-এর দাম পাওয়া যায়নি। কাছের বাজার দেখুন।",
  "live_timeout": " লাইভ বাজার পরিষেবা উত্তর দেয়নি; এখন দাম দেখানো যাচ্ছে না।",
  "live_unavailable": " লাইভ বাজার পরিষেবা এখন উপলব্ধ নয়।", "live_not_configured": " লাইভ দামের জন্য DATA_GOV_API_KEY সেট করুন।",
  "live_no_records": " এই বাজার ও ফসলের জন্য লাইভ তথ্য পাওয়া যায়নি।", "ask_qty": "কত কুইন্টাল আছে?",
  "confirm": "{market}-এ {crop} {qty} কুইন্টাল, রেফারেন্স দর প্রতি কুইন্টাল {modal} টাকা। ঠিক আছে?",
  "unrelated": "আমি শুধু বাজারদর বলতে পারি। ফসলের নাম বলুন।"},
 "gu": {
  "unit": "પ્રતિ ક્વિન્ટલ", "to": "થી",
  "price": "{date}ના રોજ {market} બજારમાં {crop}નો સરેરાશ ભાવ પ્રતિ ક્વિન્ટલ ₹{modal} હતો. લઘુત્તમ {min}, મહત્તમ {max}. આ નોંધાયેલ જથ્થાબંધ ભાવ છે; તમને મળતો ભાવ ગુણવત્તા અને જથ્થા પર આધાર રાખે છે.",
  "up": " છેલ્લા {days} દિવસમાં ભાવ ₹{diff} વધ્યો છે.", "down": " છેલ્લા {days} દિવસમાં ભાવ ₹{diff} ઘટ્યો છે.",
  "flat": " છેલ્લા {days} દિવસથી ભાવ લગભગ સરખો છે.", "few": " અત્યારે માત્ર {n} દિવસનો ડેટા છે, તેથી વલણ નક્કી નથી.",
  "trend_none": "વલણ બતાવવા હજી પૂરતો ડેટા નથી.", "compare": "{crop} માટે નજીકના બજારો: ",
  "item": "{market} ₹{modal} ({date})", "ask_crop": "કયા પાકનો ભાવ જોઈએ? ડુંગળી, ટામેટાં, બટાકા, ઘઉં, ચોખા, સોયાબીન, કપાસ કે મકાઈ કહો.",
  "no_data": "{market}માં અત્યારે {crop}નો ભાવ મળ્યો નથી. નજીકનું બજાર જુઓ.",
  "live_timeout": " લાઇવ બજાર સેવાએ જવાબ આપ્યો નથી; અત્યારે ભાવ બતાવી શકાતો નથી.",
  "live_unavailable": " લાઇવ બજાર સેવા અત્યારે ઉપલબ્ધ નથી.", "live_not_configured": " લાઇવ ભાવ માટે DATA_GOV_API_KEY સેટ કરો.",
  "live_no_records": " આ બજાર અને પાક માટે લાઇવ નોંધ મળી નથી.", "ask_qty": "કેટલા ક્વિન્ટલ છે?",
  "confirm": "{market}માં {crop} {qty} ક્વિન્ટલ, સંદર્ભ ભાવ પ્રતિ ક્વિન્ટલ ₹{modal}. સાચું છે?",
  "unrelated": "હું ફક્ત બજારભાવ કહી શકું છું. પાકનું નામ કહો."},
 "kn": {
  "unit": "ಪ್ರತಿ ಕ್ವಿಂಟಾಲ್", "to": "ರಿಂದ",
  "price": "{date}ರಂದು {market} ಮಾರುಕಟ್ಟೆಯಲ್ಲಿ {crop} ಸರಾಸರಿ ಬೆಲೆ ಪ್ರತಿ ಕ್ವಿಂಟಾಲ್ ₹{modal} ಆಗಿತ್ತು. ಕನಿಷ್ಠ {min}, ಗರಿಷ್ಠ {max}. ಇದು ದಾಖಲಾದ ಸಗಟು ಬೆಲೆ; ನಿಮಗೆ ಸಿಗುವ ಬೆಲೆ ಗುಣಮಟ್ಟ ಮತ್ತು ಪ್ರಮಾಣವನ್ನು ಅವಲಂಬಿಸಿರುತ್ತದೆ.",
  "up": " ಕಳೆದ {days} ದಿನಗಳಲ್ಲಿ ಬೆಲೆ ₹{diff} ಏರಿದೆ.", "down": " ಕಳೆದ {days} ದಿನಗಳಲ್ಲಿ ಬೆಲೆ ₹{diff} ಇಳಿದಿದೆ.",
  "flat": " ಕಳೆದ {days} ದಿನಗಳಿಂದ ಬೆಲೆ ಬಹುತೇಕ ಒಂದೇ ಇದೆ.", "few": " ಈಗ ಕೇವಲ {n} ದಿನಗಳ ಮಾಹಿತಿ ಇದೆ, ಆದ್ದರಿಂದ ಪ್ರವೃತ್ತಿ ಖಚಿತವಲ್ಲ.",
  "trend_none": "ಪ್ರವೃತ್ತಿ ತಿಳಿಸಲು ಇನ್ನೂ ಸಾಕಷ್ಟು ಮಾಹಿತಿ ಇಲ್ಲ.", "compare": "{crop} ಸಮೀಪದ ಮಾರುಕಟ್ಟೆಗಳು: ",
  "item": "{market} ₹{modal} ({date})", "ask_crop": "ಯಾವ ಬೆಳೆಯ ಬೆಲೆ ಬೇಕು? ಈರುಳ್ಳಿ, ಟೊಮೇಟೊ, ಆಲೂಗಡ್ಡೆ, ಗೋಧಿ, ಅಕ್ಕಿ, ಸೋಯಾಬೀನ್, ಹತ್ತಿ ಅಥವಾ ಮೆಕ್ಕೆಜೋಳ ಎಂದು ಹೇಳಿ.",
  "no_data": "{market}ನಲ್ಲಿ ಈಗ {crop} ಬೆಲೆ ಸಿಗಲಿಲ್ಲ. ಹತ್ತಿರದ ಮಾರುಕಟ್ಟೆ ನೋಡಿ.",
  "live_timeout": " ಲೈವ್ ಮಾರುಕಟ್ಟೆ ಸೇವೆಯಿಂದ ಉತ್ತರ ಬಂದಿಲ್ಲ; ಈಗ ಬೆಲೆ ತೋರಿಸಲಾಗುತ್ತಿಲ್ಲ.",
  "live_unavailable": " ಲೈವ್ ಮಾರುಕಟ್ಟೆ ಸೇವೆ ಈಗ ಲಭ್ಯವಿಲ್ಲ.", "live_not_configured": " ಲೈವ್ ಬೆಲೆಗಾಗಿ DATA_GOV_API_KEY ಹೊಂದಿಸಿ.",
  "live_no_records": " ಈ ಮಾರುಕಟ್ಟೆ ಮತ್ತು ಬೆಳೆಗೆ ಲೈವ್ ದಾಖಲೆ ಸಿಗಲಿಲ್ಲ.", "ask_qty": "ಎಷ್ಟು ಕ್ವಿಂಟಾಲ್ ಇದೆ?",
  "confirm": "{market}ನಲ್ಲಿ {crop} {qty} ಕ್ವಿಂಟಾಲ್, ಉಲ್ಲೇಖ ಬೆಲೆ ಪ್ರತಿ ಕ್ವಿಂಟಾಲ್ ₹{modal}. ಸರಿಯೇ?",
  "unrelated": "ನಾನು ಮಾರುಕಟ್ಟೆ ಬೆಲೆಗಳನ್ನು ಮಾತ್ರ ಹೇಳಬಲ್ಲೆ. ಬೆಳೆಯ ಹೆಸರನ್ನು ಹೇಳಿ."},
 "pa": {
  "unit": "ਪ੍ਰਤੀ ਕੁਇੰਟਲ", "to": "ਤੋਂ",
  "price": "{date} ਨੂੰ {market} ਮੰਡੀ ਵਿੱਚ {crop} ਦਾ ਔਸਤ ਭਾਅ ਪ੍ਰਤੀ ਕੁਇੰਟਲ ₹{modal} ਸੀ। ਘੱਟੋ-ਘੱਟ {min}, ਵੱਧ ਤੋਂ ਵੱਧ {max}। ਇਹ ਦਰਜ ਕੀਤਾ ਥੋਕ ਭਾਅ ਹੈ; ਤੁਹਾਨੂੰ ਮਿਲਣ ਵਾਲਾ ਭਾਅ ਗੁਣਵੱਤਾ ਅਤੇ ਮਾਤਰਾ ਉੱਤੇ ਨਿਰਭਰ ਕਰਦਾ ਹੈ।",
  "up": " ਪਿਛਲੇ {days} ਦਿਨਾਂ ਵਿੱਚ ਭਾਅ ₹{diff} ਵਧਿਆ ਹੈ।", "down": " ਪਿਛਲੇ {days} ਦਿਨਾਂ ਵਿੱਚ ਭਾਅ ₹{diff} ਘਟਿਆ ਹੈ।",
  "flat": " ਪਿਛਲੇ {days} ਦਿਨਾਂ ਤੋਂ ਭਾਅ ਲਗਭਗ ਇੱਕੋ ਜਿਹਾ ਹੈ।", "few": " ਹਾਲੇ ਸਿਰਫ਼ {n} ਦਿਨਾਂ ਦਾ ਡਾਟਾ ਹੈ, ਇਸ ਲਈ ਰੁਝਾਨ ਪੱਕਾ ਨਹੀਂ।",
  "trend_none": "ਰੁਝਾਨ ਦੱਸਣ ਲਈ ਹਾਲੇ ਕਾਫ਼ੀ ਜਾਣਕਾਰੀ ਨਹੀਂ।", "compare": "{crop} ਲਈ ਨੇੜਲੀਆਂ ਮੰਡੀਆਂ: ",
  "item": "{market} ₹{modal} ({date})", "ask_crop": "ਕਿਹੜੀ ਫ਼ਸਲ ਦਾ ਭਾਅ ਚਾਹੀਦਾ ਹੈ? ਪਿਆਜ਼, ਟਮਾਟਰ, ਆਲੂ, ਕਣਕ, ਚੌਲ, ਸੋਇਆਬੀਨ, ਕਪਾਹ ਜਾਂ ਮੱਕੀ ਕਹੋ।",
  "no_data": "{market} ਵਿੱਚ ਇਸ ਵੇਲੇ {crop} ਦਾ ਭਾਅ ਨਹੀਂ ਮਿਲਿਆ। ਨੇੜਲੀ ਮੰਡੀ ਵੇਖੋ।",
  "live_timeout": " ਲਾਈਵ ਮੰਡੀ ਸੇਵਾ ਨੇ ਜਵਾਬ ਨਹੀਂ ਦਿੱਤਾ; ਇਸ ਵੇਲੇ ਭਾਅ ਨਹੀਂ ਦਿਖਾਇਆ ਜਾ ਸਕਦਾ।",
  "live_unavailable": " ਲਾਈਵ ਮੰਡੀ ਸੇਵਾ ਇਸ ਵੇਲੇ ਉਪਲਬਧ ਨਹੀਂ ਹੈ।", "live_not_configured": " ਲਾਈਵ ਭਾਅ ਲਈ DATA_GOV_API_KEY ਸੈੱਟ ਕਰੋ।",
  "live_no_records": " ਇਸ ਮੰਡੀ ਅਤੇ ਫ਼ਸਲ ਲਈ ਲਾਈਵ ਰਿਕਾਰਡ ਨਹੀਂ ਮਿਲਿਆ।", "ask_qty": "ਕਿੰਨੇ ਕੁਇੰਟਲ ਹਨ?",
  "confirm": "{market} ਵਿੱਚ {crop} {qty} ਕੁਇੰਟਲ, ਹਵਾਲਾ ਭਾਅ ₹{modal} ਪ੍ਰਤੀ ਕੁਇੰਟਲ। ਠੀਕ ਹੈ?",
  "unrelated": "ਮੈਂ ਸਿਰਫ਼ ਮੰਡੀ ਦੇ ਭਾਅ ਦੱਸ ਸਕਦਾ ਹਾਂ। ਫ਼ਸਲ ਦਾ ਨਾਮ ਦੱਸੋ।"},
 "ta": {
  "unit": "ஒரு குவிண்டாலுக்கு", "to": "முதல்",
  "price": "{date} அன்று {market} சந்தையில் {crop} சராசரி விலை குவிண்டாலுக்கு ₹{modal}. குறைந்தபட்சம் {min}, அதிகபட்சம் {max}. இது பதிவு செய்யப்பட்ட மொத்த விலை; உங்களுக்குக் கிடைக்கும் விலை தரம் மற்றும் அளவைப் பொறுத்தது.",
  "up": " கடந்த {days} நாட்களில் விலை ₹{diff} உயர்ந்துள்ளது.", "down": " கடந்த {days} நாட்களில் விலை ₹{diff} குறைந்துள்ளது.",
  "flat": " கடந்த {days} நாட்களாக விலை ஏறக்குறைய மாறவில்லை.", "few": " இப்போது {n} நாட்களுக்கான தகவல் மட்டுமே உள்ளது; போக்கை உறுதியாகக் கூற முடியாது.",
  "trend_none": "போக்கைக் கூற இன்னும் போதுமான தகவல் இல்லை.", "compare": "{crop} அருகிலுள்ள சந்தைகள்: ",
  "item": "{market} ₹{modal} ({date})", "ask_crop": "எந்தப் பயிரின் விலை வேண்டும்? வெங்காயம், தக்காளி, உருளைக்கிழங்கு, கோதுமை, அரிசி, சோயாபீன், பருத்தி அல்லது மக்காச்சோளம் என்று சொல்லுங்கள்.",
  "no_data": "{market} சந்தையில் இப்போது {crop} விலை கிடைக்கவில்லை. அருகிலுள்ள சந்தையைப் பாருங்கள்.",
  "live_timeout": " நேரடி சந்தை சேவை பதிலளிக்கவில்லை; இப்போது விலையைக் காட்ட முடியவில்லை.",
  "live_unavailable": " நேரடி சந்தை சேவை இப்போது கிடைக்கவில்லை.", "live_not_configured": " நேரடி விலைக்கு DATA_GOV_API_KEY அமைக்கவும்.",
  "live_no_records": " இந்தச் சந்தை மற்றும் பயிருக்கு நேரடிப் பதிவு இல்லை.", "ask_qty": "எத்தனை குவிண்டால் உள்ளது?",
  "confirm": "{market} சந்தையில் {crop} {qty} குவிண்டால், குறிப்பு விலை குவிண்டாலுக்கு ₹{modal}. சரியா?",
  "unrelated": "நான் சந்தை விலைகளை மட்டுமே கூறுவேன். பயிரின் பெயரைச் சொல்லுங்கள்."},
 "te": {
  "unit": "క్వింటాల్‌కు", "to": "నుండి",
  "price": "{date}న {market} మార్కెట్‌లో {crop} సగటు ధర క్వింటాల్‌కు ₹{modal}. కనిష్ఠం {min}, గరిష్ఠం {max}. ఇది నమోదైన టోకు ధర; మీకు వచ్చే ధర నాణ్యత, పరిమాణంపై ఆధారపడి ఉంటుంది.",
  "up": " గత {days} రోజుల్లో ధర ₹{diff} పెరిగింది.", "down": " గత {days} రోజుల్లో ధర ₹{diff} తగ్గింది.",
  "flat": " గత {days} రోజులుగా ధర దాదాపు ఒకేలా ఉంది.", "few": " ప్రస్తుతం {n} రోజుల సమాచారం మాత్రమే ఉంది, కాబట్టి ధోరణి ఖచ్చితం కాదు.",
  "trend_none": "ధోరణి చెప్పడానికి ఇంకా సరిపడా సమాచారం లేదు.", "compare": "{crop} సమీప మార్కెట్లు: ",
  "item": "{market} ₹{modal} ({date})", "ask_crop": "ఏ పంట ధర కావాలి? ఉల్లిపాయ, టమాటా, బంగాళాదుంప, గోధుమ, బియ్యం, సోయాబీన్, పత్తి లేదా మొక్కజొన్న అని చెప్పండి.",
  "no_data": "{market}లో ప్రస్తుతం {crop} ధర దొరకలేదు. దగ్గరలోని మార్కెట్ చూడండి.",
  "live_timeout": " లైవ్ మార్కెట్ సేవ స్పందించలేదు; ఇప్పుడు ధర చూపించడం సాధ్యం కాదు.",
  "live_unavailable": " లైవ్ మార్కెట్ సేవ ప్రస్తుతం అందుబాటులో లేదు.", "live_not_configured": " లైవ్ ధరల కోసం DATA_GOV_API_KEY సెట్ చేయండి.",
  "live_no_records": " ఈ మార్కెట్, పంటకు లైవ్ రికార్డు దొరకలేదు.", "ask_qty": "ఎన్ని క్వింటాళ్లు ఉన్నాయి?",
  "confirm": "{market}లో {crop} {qty} క్వింటాళ్లు, సూచన ధర క్వింటాల్‌కు ₹{modal}. సరేనా?",
  "unrelated": "నేను మార్కెట్ ధరలు మాత్రమే చెబుతాను. పంట పేరు చెప్పండి."},
}

def norm(s):
    digits = "०१२३४५६७८९০১২৩৪৫৬৭৮৯૦૧૨૩૪૫૬૭૮૯೦೧೨೩೪೫೬೭೮೯੦੧੨੩੪੫੬੭੮੯௦௧௨௩௪௫௬௭௮௯౦౧౨౩౪౫౬౭౮౯"
    return s.lower().translate(str.maketrans(digits, "0123456789" * 7))

def find_key(text, table):
    for k, words in table.items():
        if any(w in text for w in words):
            return k

def find_qty(text):
    text = norm(text)
    for word in _HUNDRED_WORDS:
        m = re.search(r"(?<!\w)(\d+(?:\.\d+)?)\s*" + re.escape(word) + r"(?!\w)", text)
        if m:
            return float(m.group(1)) * 100
    for number_word in _FIFTEEN_WORDS:
        for hundred_word in _HUNDRED_WORDS:
            pattern = (r"(?<!\w)" + re.escape(number_word) + r"\s+"
                       + re.escape(hundred_word) + r"(?!\w)")
            if re.search(pattern, text):
                return 1500
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    if m:
        return float(m.group(1))
    for w, v in NUMS:
        if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", text):
            return v

def build_board(crop, state):
    state = state if state in STATES else "Maharashtra"
    return dl.board(crop, state)

def get_records(crop, market, state="Maharashtra"):
    recs = dl.records(crop, market)
    return recs, ("live" if recs else "none"), ("live" if recs else dl.snapshot(state)["status"])

def find_local_market(text):
    for v in sorted(LOCAL.values(), key=lambda v: -len(v["hi"])):
        if v["hi"] in text or v["mr"] in text or v["en"].lower() in text:
            return v["en"]

def market_city(name):
    base = name.split("(")[0].strip()
    return re.sub(r"^(?:a\.?\s*p\.?\s*m\.?\s*c\.?\s*)", "", base, flags=re.IGNORECASE).strip(" -")

def speech_market_name(name, lang):
    city = market_city(name)
    if lang in ("hi", "mr"):
        local = next((v for v in LOCAL.values() if v["en"].casefold() == city.casefold()), None)
        if local:
            return local[lang]
        devanagari = DEV.get(city.casefold())
        if devanagari:
            return devanagari[0]
    return city

def resolve_market(name, available_markets):
    if name in available_markets:
        return name
    requested = market_city(name).casefold()
    for k in available_markets:
        if market_city(k).casefold() == requested:
            return k
    return name

def guess_market(text, available_markets):
    text = text.casefold()
    candidates = set(available_markets)
    candidates.update(v["en"] for v in LOCAL.values())
    candidates.update(DEV)
    for k in sorted(candidates, key=lambda name: -len(market_city(name))):
        aliases = set(market_aliases(k))
        base = market_city(k).lower()
        aliases.add(re.sub(r"[^a-z0-9]+", "", base))
        for alias in aliases:
            if alias.isascii():
                found = re.search(r"(?<![a-z])" + re.escape(alias.casefold()) + r"(?![a-z])", text)
            else:
                found = (alias.casefold() in text if len(alias) >= 5
                         else _native_market_alias_match(text, alias.casefold()))
            if found:
                return resolve_market(k, available_markets)
    names = {market_city(k).lower(): k for k in candidates}
    for w in re.findall(r"[a-z]{4,}", text):
        m = difflib.get_close_matches(w, list(names), n=1, cutoff=0.84)
        if m:
            return names[m[0]]

def mentions_location(text):
    markers = (
        " in ", " at ", " near ", " from ", "में", "मे", "पर", "से", "पास", "मध्ये", "जवळ",
        "বাজারে", "কাছাকাছি", "માં", "બજારમાં", "પાસે", "ನಲ್ಲಿ", "ಹತ್ತಿರ", "ਵਿੱਚ", "ਨੇੜੇ",
        "இல்", "அருகில்", "சந்தையில்", "లో", "దగ్గర", "మార్కెట్‌లో",
    )
    padded = f" {text.casefold()} "
    return any(marker in padded for marker in markers)

@app.get("/api/board")
def board():
    lang = request.args.get("lang", "hi")[:2]
    state = request.args.get("state", "Maharashtra")
    b = build_board(request.args.get("crop", ""), state)
    for r in b["rows"]:
        r["label"] = disp_market(r["market"], lang)
        r["dlabel"] = disp_district(r.get("district", ""), lang)
    return jsonify(b)

@app.route("/api/refresh", methods=["GET", "POST"])
def refresh():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        state = d.get("state")
    else:
        state = request.args.get("state")
    if state not in STATES:
        return jsonify(error="invalid_state"), 400
    if request.method == "POST":
        if not dl.KEY:
            return jsonify(error="not_configured"), 503
        dl.refresh_async(state, force=True)
    snap = dl.snapshot(state)
    return jsonify(refreshing=snap["refreshing"], error=snap["error"], status=snap["status"])

@app.get("/api/meta")
def meta():
    lang = request.args.get("lang", "hi")[:2]
    state = request.args.get("state", "Maharashtra")
    state = state if state in STATES else "Maharashtra"
    c = dl.commodities(state, lang)
    return jsonify(state=state, status=c["status"], commodities=c["items"],
                   states=[{"id": x["en"], "label": x.get(lang, x["en"])} for x in dl.STATE_TABLE])

@app.get("/api/diag")
def diag():
    return jsonify(dl.diagnose())

EXTRA = {
 "hi": {"live_loading": " लाइव मंडी डेटा लोड हो रहा है, कुछ देर रुकिए।", "live_key": " API key स्वीकार नहीं हुई। .env में DATA_GOV_API_KEY जाँचें।",
        "no_crop_here": "{crop} का भाव {state} में अभी नहीं मिला।"},
 "mr": {"live_loading": " लाईव्ह मंडी माहिती लोड होत आहे, थोडा वेळ थांबा.", "live_key": " API key स्वीकारली गेली नाही. .env मध्ये DATA_GOV_API_KEY तपासा.",
        "no_crop_here": "{crop} चा भाव {state} मध्ये सध्या मिळाला नाही."},
 "en": {"live_loading": " Live mandi data is loading, please wait a moment.", "live_key": " The API key was not accepted. Check DATA_GOV_API_KEY in .env.",
        "no_crop_here": "No price for {crop} in {state} right now."},
 "bn": {"live_loading": " লাইভ বাজারের তথ্য লোড হচ্ছে, একটু অপেক্ষা করুন।", "live_key": " API key গ্রহণ করা হয়নি। .env-এ DATA_GOV_API_KEY পরীক্ষা করুন।",
        "no_crop_here": "এখন {state}-এ {crop}-এর দাম নেই।"},
 "gu": {"live_loading": " લાઇવ બજાર માહિતી લોડ થાય છે, થોડી રાહ જુઓ.", "live_key": " API key સ્વીકારાઈ નથી. .env માં DATA_GOV_API_KEY તપાસો.",
        "no_crop_here": "અત્યારે {state}માં {crop}નો ભાવ નથી."},
 "kn": {"live_loading": " ಲೈವ್ ಮಾರುಕಟ್ಟೆ ಮಾಹಿತಿ ಲೋಡ್ ಆಗುತ್ತಿದೆ, ಸ್ವಲ್ಪ ಕಾಯಿರಿ.", "live_key": " API key ಸ್ವೀಕರಿಸಲಿಲ್ಲ. .env ನಲ್ಲಿ DATA_GOV_API_KEY ಪರಿಶೀಲಿಸಿ.",
        "no_crop_here": "ಈಗ {state}ನಲ್ಲಿ {crop} ಬೆಲೆ ಇಲ್ಲ."},
 "pa": {"live_loading": " ਲਾਈਵ ਮੰਡੀ ਜਾਣਕਾਰੀ ਲੋਡ ਹੋ ਰਹੀ ਹੈ, ਥੋੜ੍ਹਾ ਇੰਤਜ਼ਾਰ ਕਰੋ।", "live_key": " API key ਸਵੀਕਾਰ ਨਹੀਂ ਹੋਈ। .env ਵਿੱਚ DATA_GOV_API_KEY ਜਾਂਚੋ।",
        "no_crop_here": "ਹੁਣ {state} ਵਿੱਚ {crop} ਦਾ ਭਾਅ ਨਹੀਂ ਹੈ।"},
 "ta": {"live_loading": " நேரடி சந்தைத் தகவல் ஏற்றப்படுகிறது, சிறிது காத்திருக்கவும்.", "live_key": " API key ஏற்கப்படவில்லை. .env-இல் DATA_GOV_API_KEY சரிபார்க்கவும்.",
        "no_crop_here": "தற்போது {state}-இல் {crop} விலை இல்லை."},
 "te": {"live_loading": " లైవ్ మార్కెట్ సమాచారం లోడ్ అవుతోంది, కొంచెం వేచి ఉండండి.", "live_key": " API key అంగీకరించలేదు. .envలో DATA_GOV_API_KEY చూడండి.",
        "no_crop_here": "ప్రస్తుతం {state}లో {crop} ధర లేదు."},
}
for _l, _d in EXTRA.items():
    T[_l].update(_d)

def live_status_message(messages, status):
    if status == "loading":
        return messages["live_loading"]
    if status in ("http_401", "http_403"):
        return messages["live_key"]
    if status == "timeout":
        return messages["live_timeout"]
    if status in ("no_records", "stale", "none"):
        return messages["live_no_records"]
    if status == "not_configured":
        return messages["live_not_configured"]
    if status == "live":
        return ""
    return messages["live_unavailable"]

def trend(recs):
    if len(recs) < 2:
        return None
    latest = recs[0]
    cut = (dt.date.fromisoformat(latest["date"]) - dt.timedelta(days=7)).isoformat()
    older = [r for r in recs[1:] if r["date"] <= cut]
    base = older[0] if older else recs[-1]
    days = (dt.date.fromisoformat(latest["date"]) - dt.date.fromisoformat(base["date"])).days
    return {"diff": latest["modal"] - base["modal"], "days": days, "full": bool(older), "n": len(recs)}

def fmt_date(iso, lang="en"):
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {MONTHS[lang][d.month - 1]}" if lang in MONTHS else d.strftime("%d %b")

def make_note(crop, market, qty, rec, lang, commission_percent=None, transport_cost=None):
    lang = lang if lang in NOTE else "hi"
    q = int(qty) if float(qty).is_integer() else qty
    vals = dict(crop=CROP_NAME[lang].get(dl.comm_key(crop)) or dl.label(crop, lang), q=q, market=disp_market(market, lang), modal=rec["modal"],
                date=fmt_date(rec["date"], lang), lo=int(rec["min"] * qty), hi=int(rec["max"] * qty))
    lines = [line.format(**vals) for line in NOTE[lang]]
    if commission_percent is not None and transport_cost is not None:
        factor = 1 - commission_percent / 100
        vals.update(commission=f"{commission_percent:g}", transport=f"{transport_cost:g}",
                    net_lo=round(rec["min"] * qty * factor - transport_cost),
                    net_hi=round(rec["max"] * qty * factor - transport_cost))
        lines.extend(line.format(**vals) for line in NOTE_COST[lang])
    text = "\n".join(lines)
    return text, "https://wa.me/?text=" + quote(text)

@app.post("/api/query")
def query():
    d = request.get_json(force=True)
    lang = (d.get("lang") or "hi")[:2]
    lang = lang if lang in T else "hi"
    t = T[lang]
    text = norm(d.get("text", ""))
    ctx = d.get("ctx") if isinstance(d.get("ctx"), dict) else {}
    state = d.get("state") or ctx.get("state") or "Maharashtra"
    state = dl.find_state(text) or (state if state in STATES else "Maharashtra")
    available_markets = dl.markets(state)
    sname = dl.state_label(state, lang)
    crop, hit = dl.find_commodity(text, state, CROP_GEN.get(lang, {}))
    if not crop and not hit:
        c = d.get("crop") or ctx.get("crop")
        crop = c if c and dl.has_commodity(c, state) else None
    mn = lambda m: disp_market(m, lang)
    if re.search(r"trader|offer|offering|bid|व्यापारी|व्यापाऱ|बोलतोय|बोलतो|দাম দিচ্ছে|વેપારી|વેપારીએ|ವ್ಯಾಪಾರಿ|ਵਪਾਰੀ|வியாபாரி|వ్యాపారి", text):
        intent = "offer"
    elif re.search(r"note|नोट|नोंद|bech|sell|विक|बेच|বিক্রি|বিক্রয়|વેચાણ|વેચવા|ಮಾರಾಟ|ਵੇਚ|ਵਿਕਰੀ|விற்க|விற்பனை|అమ్మక", text):
        intent = "note"
    elif re.search(r"hafte|hapta|week|trend|pichle|पिछल|हफ्त|हफ़्त|आठवड|गेल्या|প্রবণতা|গত সপ্তাহ|વલણ|છેલ્લા અઠવાડિયા|ಪ್ರವೃತ್ತಿ|ಕಳೆದ ವಾರ|ਰੁਝਾਨ|ਪਿਛਲੇ ਹਫ਼ਤੇ|போக்கு|கடந்த வாரம்|ధోరణి|గత వారం", text):
        intent = "trend"
    elif re.search(r"compare|kahan|kuthe|zyada|aaspaas|nearby|कहाँ|कहां|कुठे|जास्त|ज़्यादा|ज्यादा|आसपास|आजूबाजू|তুলনা|কাছাকাছি|આસપાસ|સરખામણી|ಹೋಲಿಕೆ|ಹತ್ತಿರ|ਤੁਲਨਾ|ਨੇੜੇ|ஒப்பிடு|அருகில்|పోల్చు|దగ్గర", text):
        intent = "compare"
    else:
        intent = "price"
    base_ctx = {"state": state}
    if not crop:
        if hit:
            cname = dl.label(hit, lang)
            snap = dl.snapshot(state)
            reply = t["no_crop_here"].format(crop=cname, state=sname) + (live_status_message(t, snap["status"]) if snap["status"] != "live" else "")
            return jsonify(type="nodata", reply=reply, source="none", live_status=snap["status"], state=state, ctx=base_ctx)
        asking = find_key(text, MARKETS) or any(k in text for k in [
            "bhav", "rate", "price", "भाव", "दर", "দাম", "দর", "ભાવ", "કિંમત",
            "ಬೆಲೆ", "ದರ", "ਭਾਅ", "ਕੀਮਤ", "விலை", "விலை", "ధర", "రేటు",
        ])
        return jsonify(type="clarify", reply=t["ask_crop"] if asking else t["unrelated"], state=state, ctx=base_ctx)
    key = dl.comm_key(crop)
    cn = CROP_NAME[lang].get(key) or dl.label(crop, lang)
    cg = CROP_GEN[lang].get(key, cn)
    qty = find_qty(text)
    bd = build_board(crop, state)
    rows = bd["rows"]
    if not rows:
        reply = t["no_data"].format(market=sname, crop=cn, cropg=cg) + live_status_message(t, bd["live_status"])
        return jsonify(type="nodata", reply=reply, source="none", live_status=bd["live_status"], state=state,
                       crop=crop, ctx={**base_ctx, "crop": crop})
    if intent == "compare":
        items = rows[:3]
        reply = t["compare"].format(crop=cn) + "; ".join(
            t["item"].format(market=mn(i["market"]), modal=i["modal"], date=fmt_date(i["date"], lang)) for i in items) + "."
        return jsonify(type="compare", reply=reply, items=items, source="live", live_status="live", state=state,
                       crop=crop, ctx={**base_ctx, "crop": crop})
    names = {r["market"]: r for r in rows}
    asked = d.get("market") or guess_market(text, available_markets) or find_key(text, MARKETS) or find_local_market(text)
    asked = resolve_market(asked, available_markets) if asked else None
    if not asked and mentions_location(text):
        items = rows[:3]
        reply = t["compare"].format(crop=cn) + "; ".join(
            t["item"].format(market=mn(i["market"]), modal=i["modal"], date=fmt_date(i["date"], lang)) for i in items) + "."
        return jsonify(type="compare", reply=reply, items=items, source="live", live_status="live", state=state,
                       crop=crop, ctx={**base_ctx, "crop": crop})
    if asked and asked not in names:
        items = rows[:3]
        reply = t["no_data"].format(market=mn(asked), crop=cn, cropg=cg) + " " + t["compare"].format(crop=cn) + "; ".join(
            t["item"].format(market=mn(i["market"]), modal=i["modal"], date=fmt_date(i["date"], lang)) for i in items) + "."
        return jsonify(type="compare", reply=reply, items=items, source="live", live_status="live", state=state,
                       crop=crop, ctx={**base_ctx, "crop": crop})
    ctx_m = ctx.get("market") if ctx.get("state", state) == state else None
    market = asked or (ctx_m if ctx_m in names else None) or rows[0]["market"]
    recs, source, live_status = get_records(crop, market, state)
    if not recs:
        recs, source, live_status = [{k: names[market][k] for k in ("date", "min", "max", "modal")}], "live", "live"
    ctx = {**base_ctx, "crop": crop, "market": market}
    r = recs[0]
    current_rows = [x for x in dl.snapshot(state)["rows"]
                    if x["commodity"] == crop and x["market"] == market and x["date"] == r["date"]]
    if current_rows:
        r = {**r, "varieties": current_rows[0].get("varieties", [])}
    fetched = dl.snapshot(state)["fetched"]
    tr = trend(recs)
    if intent == "offer":
        offer = find_qty(text)
        if offer is None or offer < 0:
            return jsonify(type="offer_check", reply=OFFER_TEXT[lang]["ask"], state=state,
                           crop=crop, ctx=ctx)
        if offer.is_integer():
            offer = int(offer)
        if offer < r["min"]:
            template = OFFER_TEXT[lang]["low"]
            values = dict(offer=offer, avg=r["modal"], diff=r["modal"] - offer, min=r["min"])
        elif offer > r["max"]:
            template = OFFER_TEXT[lang]["high"]
            values = dict(offer=offer, max=r["max"], avg=r["modal"])
        elif offer < r["modal"]:
            close_to_min = offer - r["min"] <= (r["max"] - r["min"]) * 0.2
            template = OFFER_TEXT[lang]["below"]
            values = dict(offer=offer, avg=r["modal"], diff=r["modal"] - offer,
                          near=OFFER_TEXT[lang]["near"].format(min=r["min"]) if close_to_min else "")
        else:
            template = OFFER_TEXT[lang]["fair"]
            values = dict(offer=offer, min=r["min"], max=r["max"], avg=r["modal"])
        return jsonify(type="offer_check", reply=template.format(**values), record=r,
                       source=source, live_status=live_status, state=state, crop=crop, ctx=ctx,
                       updated_at=fetched)
    if intent == "note":
        if not qty:
            return jsonify(type="ask_qty", reply=t["ask_qty"], live_status=live_status, state=state, crop=crop, ctx=ctx)
        q = int(qty) if float(qty).is_integer() else qty
        return jsonify(type="confirm_note", reply=t["confirm"].format(qty=q, crop=cn, market=mn(market), modal=r["modal"]),
                       pending={"crop": crop, "market": market, "qty": qty, "state": state}, record=r, source=source,
                       live_status=live_status, state=state, crop=crop, ctx=ctx,
                       cost_labels=COST_LABELS[lang], updated_at=fetched)
    base = t["price"].format(market=mn(market), date=fmt_date(r["date"], lang), crop=cn, cropg=cg,
                             modal=r["modal"], min=r["min"], max=r["max"])
    extra = ""
    if intent == "trend" and not tr:
        extra = " " + t["trend_none"]
    elif tr:
        if tr["days"] < 7 and intent == "trend":
            extra = t["few"].format(n=tr["n"])
        if abs(tr["diff"]) < 20:
            extra += t["flat"].format(days=tr["days"])
        else:
            extra += t["up" if tr["diff"] > 0 else "down"].format(days=tr["days"], diff=abs(tr["diff"]))
    reply = (base if intent == "price" else "") + extra
    if intent == "trend" and not reply.strip():
        reply = t["trend_none"]
    voice_market = speech_market_name(market, lang)
    speech_reply = reply.strip().replace(mn(market), voice_market)
    return jsonify(type="price", reply=reply.strip(), record=r, trend=tr, source=source, ctx=ctx,
                   live_status=live_status, state=state, crop=crop, updated_at=fetched,
                   history=[x["modal"] for x in reversed(recs[:14])],
                   title=f"{cn[:1].upper() + cn[1:] if lang == 'en' else cn} · {mn(market)}",
                   speech_title=f"{cn} · {voice_market}", speech_reply=speech_reply,
                   detail=f"₹{r['modal'] / 100:.2f}/kg · ₹{r['modal'] / 5:.2f}/20 kg · {fmt_date(r['date'], lang)} · ₹{r['min']} {t['to']} ₹{r['max']} per quintal")

@app.post("/api/note")
def note():
    d = request.get_json(force=True)
    commission = d.get("commission_percent")
    transport = d.get("transport_cost")
    if commission is None and transport is None:
        commission_value = transport_value = None
    elif (commission is None or transport is None or isinstance(commission, bool) or
          isinstance(transport, bool) or not isinstance(commission, (int, float)) or
          not isinstance(transport, (int, float)) or not math.isfinite(commission) or
          not math.isfinite(transport) or not 0 <= commission <= 100 or transport < 0):
        return jsonify(error="invalid_costs"), 400
    else:
        commission_value, transport_value = float(commission), float(transport)
    recs, source, live_status = get_records(d["crop"], d["market"], d.get("state", "Maharashtra"))
    if not recs:
        return jsonify(error="no data", live_status=live_status), 404
    text, link = make_note(d["crop"], d["market"], float(d["qty"]), recs[0], d.get("lang", "hi"),
                           commission_value, transport_value)
    return jsonify(note=text, whatsapp=link, source=source, live_status=live_status)

@app.get("/api/health")
def health():
    return jsonify(ok=True, mode="configured" if KEY else "unconfigured",
                   data_api="configured" if KEY else "not_configured",
                   stt="sarvam" if SARVAM_KEY else "browser",
                   tts="sarvam" if SARVAM_KEY else "browser")

@app.post("/api/tts")
def tts():
    if not SARVAM_KEY:
        return jsonify(error="tts_not_configured"), 503
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="invalid_tts_request"), 400
    text = data.get("text")
    raw_lang = data.get("lang") or "mr"
    lang = raw_lang[:2] if isinstance(raw_lang, str) else ""
    languages = {
        "bn": "bn-IN", "en": "en-IN", "gu": "gu-IN", "hi": "hi-IN", "kn": "kn-IN",
        "mr": "mr-IN", "pa": "pa-IN", "ta": "ta-IN", "te": "te-IN",
    }
    speakers = {
        "bn": "roopa_bn_conversational", "en": "shubh_en_narration",
        "gu": "pooja_gu_conversational", "hi": "ritu_hi_conversation",
        "kn": "chaitra_kn_conversation", "mr": "ritu_mr_narration",
        "pa": "anand_pa_conversation", "ta": "gokul_ta_narration",
        "te": "kavitha_te_conversation",
    }
    if not isinstance(text, str) or not text.strip() or len(text) > 2500 or lang not in languages:
        return jsonify(error="invalid_tts_request"), 400
    try:
        response = requests.post(
            "https://api.sarvam.ai/text-to-speech",
            timeout=(5, 45),
            allow_redirects=False,
            headers={"api-subscription-key": SARVAM_KEY, "Content-Type": "application/json"},
            json={
                "text": text.strip(),
                "language_code": languages[lang],
                "model": "bulbul:v4-flash",
                "speaker": speakers[lang],
                "output_audio_codec": "wav",
                "enable_preprocessing": True,
            },
        )
    except requests.RequestException:
        return jsonify(error="tts_unavailable"), 502
    if response.status_code != 200:
        return jsonify(error="tts_failed", status=response.status_code), 502
    try:
        audio = base64.b64decode(response.json()["audios"][0], validate=True)
    except (ValueError, TypeError, KeyError, IndexError):
        return jsonify(error="invalid_tts_response"), 502
    return app.response_class(audio, mimetype="audio/wav")

@app.post("/api/stt")
def stt():
    if not SARVAM_KEY:
        return jsonify(error="no_key"), 501
    f = request.files.get("file")
    if not f:
        return jsonify(error="no_audio"), 400
    try:
        r = requests.post("https://api.sarvam.ai/speech-to-text", timeout=25,
                          headers={"api-subscription-key": SARVAM_KEY},
                          files={"file": ("speech.wav", f.read(), "audio/wav")},
                          data={"model": SARVAM_MODEL, "language_code": request.form.get("lang", "hi-IN"), "mode": SARVAM_MODE})
        if r.status_code != 200:
            return jsonify(error="stt_failed", status=r.status_code, detail=r.text[:300]), 502
        j = r.json()
        return jsonify(transcript=j.get("transcript", ""), language=j.get("language_code"))
    except Exception as e:
        return jsonify(error="stt_failed", detail=str(e)[:200]), 502

if KEY:
    dl.refresh_async("Maharashtra")

@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")
