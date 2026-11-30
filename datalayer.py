"""Live Agmarknet data layer: background loading, retries, disk cache, any state, any commodity."""
import unicodedata, os, re, json, time, threading, difflib, datetime as dt
from pathlib import Path
import requests

KEY = os.getenv("DATA_GOV_API_KEY", "").strip()
DEFAULT_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"

def resource_id():
    return os.getenv("DATA_GOV_RESOURCE_ID", "").strip() or DEFAULT_RESOURCE_ID

RES = resource_id()
URL = "https://api.data.gov.in/resource/{}"
CACHE_DIR = Path(os.getenv("CACHE_DIR", "/tmp/kisanly_cache"))
try:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass
TTL = int(os.getenv("DATA_TTL_SECONDS", "600"))
STYLES = ["filters[state.keyword]", "filters[state]"]
_style = None
_lock = threading.Lock()
_S = {}
_HIST = None

# English | Hindi | Marathi | alternative spellings used in the government data
_STATES = """Andaman and Nicobar Islands|अंडमान और निकोबार द्वीपसमूह|अंदमान आणि निकोबार द्वीपसमूह|
Andhra Pradesh|आंध्र प्रदेश|आंध्र प्रदेश|
Arunachal Pradesh|अरुणाचल प्रदेश|अरुणाचल प्रदेश|
Assam|असम|आसाम|
Bihar|बिहार|बिहार|
Chandigarh|चंडीगढ़|चंडीगढ|
Chhattisgarh|छत्तीसगढ़|छत्तीसगड|Chattisgarh
Delhi|दिल्ली|दिल्ली|NCT of Delhi
Dadra and Nagar Haveli and Daman and Diu|दादरा और नगर हवेली तथा दमन और दीव|दादरा आणि नगर हवेली आणि दमण आणि दीव|
Goa|गोवा|गोवा|
Gujarat|गुजरात|गुजरात|
Haryana|हरियाणा|हरियाणा|
Himachal Pradesh|हिमाचल प्रदेश|हिमाचल प्रदेश|
Jammu and Kashmir|जम्मू और कश्मीर|जम्मू आणि काश्मीर|
Jharkhand|झारखंड|झारखंड|
Karnataka|कर्नाटक|कर्नाटक|
Kerala|केरल|केरळ|
Ladakh|लद्दाख|लडाख|
Lakshadweep|लक्षद्वीप|लक्षद्वीप|
Madhya Pradesh|मध्य प्रदेश|मध्य प्रदेश|
Maharashtra|महाराष्ट्र|महाराष्ट्र|
Manipur|मणिपुर|मणिपूर|
Meghalaya|मेघालय|मेघालय|
Mizoram|मिजोरम|मिझोरम|
Nagaland|नागालैंड|नागालँड|
Odisha|ओडिशा|ओडिशा|Orissa
Punjab|पंजाब|पंजाब|
Puducherry|पुडुचेरी|पुडुचेरी|
Rajasthan|राजस्थान|राजस्थान|
Sikkim|सिक्किम|सिक्किम|
Tamil Nadu|तमिलनाडु|तामिळनाडू|
Telangana|तेलंगाना|तेलंगणा|
Tripura|त्रिपुरा|त्रिपुरा|
Uttar Pradesh|उत्तर प्रदेश|उत्तर प्रदेश|
Uttarakhand|उत्तराखंड|उत्तराखंड|Uttrakhand
West Bengal|पश्चिम बंगाल|पश्चिम बंगाल|"""
STATE_TABLE = []
for line in _STATES.splitlines():
    en, hi, mr, alt = line.split("|")
    STATE_TABLE.append({"en": en, "hi": hi, "mr": mr, "api": [en] + ([alt] if alt else [])})
STATE_NAMES = [s["en"] for s in STATE_TABLE]

# key | substrings of the API commodity name | Hindi | Marathi | spoken/typed aliases
_COMM = """onion|onion|प्याज|कांदा|onion,kanda,kande,pyaaz,pyaz,प्याज,पयाज,कांदा,कांदे,कांद्या
tomato|tomato|टमाटर|टोमॅटो|tomato,tamatar,tamata,टमाटर,टोमॅटो,टोमाटो
potato|potato|आलू|बटाटा|potato,aloo,alu,batata,आलू,बटाटा,बटाट्या
wheat|wheat|गेहूं|गहू|wheat,gehu,gehun,gahu,गेहूं,गेहूँ,गेहु,गहू,गव्हा
rice|rice|चावल|तांदूळ|rice,chawal,chaval,tandul,तांदूळ,चावल,तांदळ
paddy|paddy|धान|भात|paddy,dhan,dhaan,धान,भात
soybean|soyabean,soybean|सोयाबीन|सोयाबीन|soybean,soyabean,soyabin,soya,सोयाबीन,सोयाबिन
cotton|cotton|कपास|कापूस|cotton,kapas,kapus,कपास,कापूस,कापसा
maize|maize|मक्का|मका|maize,corn,makka,maka,मक्का,मकई,मका
bajra|bajra|बाजरा|बाजरी|bajra,bajri,बाजरा,बाजरी
jowar|jowar|ज्वार|ज्वारी|jowar,jwari,ज्वार,ज्वारी
moong|green gram|मूंग|मूग|moong,mung,मूंग,मूग
urad|black gram|उड़द|उडीद|urad,udid,उड़द,उडीद
tur|arhar|अरहर|तूर|tur,toor,arhar,अरहर,तूर
chickpea|bengal gram,gram|चना|हरभरा|chickpea,chana,harbhara,चना,हरभरा
masur|masur,lentil|मसूर|मसूर|masur,lentil,मसूर
groundnut|groundnut|मूंगफली|शेंगदाणे|groundnut,peanut,moongphali,shengdana,मूंगफली,शेंगदाणा,शेंगदाणे
mustard|mustard|सरसों|मोहरी|mustard,sarson,sarso,mohari,सरसों,मोहरी
sunflower|sunflower|सूरजमुखी|सूर्यफूल|sunflower,suryamukhi,सूरजमुखी,सूर्यफूल
sesame|sesamum|तिल|तीळ|sesame,til,तिल,तीळ
garlic|garlic|लहसुन|लसूण|garlic,lahsun,lasun,लहसुन,लसूण
ginger|ginger|अदरक|आले|ginger,adrak,ale,अदरक
chilli|chilli|हरी मिर्च|मिरची|chilli,chili,mirchi,मिर्च,मिरची
brinjal|brinjal|बैंगन|वांगी|brinjal,baingan,vangi,eggplant,बैंगन,वांगी,वांगे
cabbage|cabbage|पत्ता गोभी|कोबी|cabbage,patta gobhi,kobi,पत्ता गोभी,पत्तागोभी,कोबी
cauliflower|cauliflower|फूलगोभी|फ्लॉवर|cauliflower,phool gobhi,flower,फूलगोभी,फूल गोभी,फ्लॉवर
okra|bhindi,ladies|भिंडी|भेंडी|bhindi,bhendi,okra,भिंडी,भेंडी
peas|peas|मटर|वाटाणा|peas,matar,vatana,मटर,वाटाणा
carrot|carrot|गाजर|गाजर|carrot,gajar,गाजर
cucumber|cucumbar,cucumber|खीरा|काकडी|cucumber,kheera,kakdi,खीरा,काकडी
pumpkin|pumpkin|कद्दू|भोपळा|pumpkin,kaddu,bhopla,कद्दू,भोपळा
bottlegourd|bottle gourd|लौकी|दुधी भोपळा|bottle gourd,lauki,dudhi,लौकी,दुधी
bittergourd|bitter gourd|करेला|कारले|bitter gourd,karela,karle,करेला,कारले
spinach|spinach|पालक|पालक|spinach,palak,पालक
methi|methi|मेथी|मेथी|methi,fenugreek,मेथी
coriander|coriander|धनिया|कोथिंबीर|coriander,dhania,kothimbir,धनिया,कोथिंबीर
banana|banana|केला|केळी|banana,kela,keli,केला,केळी,केळ
apple|apple|सेब|सफरचंद|apple,seb,safarchand,सेब,सफरचंद
mango|mango|आम|आंबा|mango,aam,amba,आंबा,आम
grapes|grapes|अंगूर|द्राक्षे|grapes,angur,draksha,अंगूर,द्राक्ष
pomegranate|pomegranate|अनार|डाळिंब|pomegranate,anar,dalimb,अनार,डाळिंब
orange|orange|संतरा|संत्री|orange,santra,santri,संतरा,संत्री
papaya|papaya|पपीता|पपई|papaya,papita,papai,पपीता,पपई
lemon|lemon|नींबू|लिंबू|lemon,nimbu,limbu,नींबू,लिंबू
coconut|coconut|नारियल|नारळ|coconut,nariyal,naral,नारियल,नारळ
turmeric|turmeric|हल्दी|हळद|turmeric,haldi,halad,हल्दी,हळद
jaggery|jaggery|गुड़|गूळ|jaggery,gur,gud,गुड़,गूळ
barley|barley|जौ|जव|barley,jau,जौ
sugarcane|sugarcane|गन्ना|ऊस|sugarcane,ganna,gannaa,गन्ना,ऊस"""
COMM = []
for line in _COMM.splitlines():
    k, subs, hi, mr, al = line.split("|")
    COMM.append({"key": k, "subs": subs.split(","), "hi": hi, "mr": mr, "al": al.split(",")})

for entry in COMM:
    for lang in ("hi", "mr"):
        if entry[lang] and entry[lang] not in entry["al"]:
            entry["al"].append(entry[lang])

def _english_plural(phrase):
    words = phrase.lower().split()
    if not words or not all(re.fullmatch(r"[a-z]+", word) for word in words):
        return None
    word = words[-1]
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        words[-1] = word[:-1] + "ies"
    elif word.endswith("i"):
        words[-1] = word[:-1] + "ies"
    elif word in ("mango", "potato", "tomato"):
        words[-1] = word + "es"
    elif word.endswith(("s", "x", "z", "ch", "sh")):
        words[-1] = word + "es"
    else:
        words[-1] = word + "s"
    return " ".join(words)

for entry in COMM:
    plurals = []
    for name in entry["al"]:
        if name.isascii():
            plural = _english_plural(name)
            if plural and plural not in entry["al"]:
                plurals.append(plural)
    entry["al"].extend(plurals)

LANG_CROP_LABELS = {
    "bn": {
        "onion": "পেঁয়াজ", "tomato": "টমেটো", "potato": "আলু", "wheat": "গম", "rice": "চাল",
        "paddy": "ধান", "soybean": "সয়াবিন", "cotton": "তুলা", "maize": "ভুট্টা", "bajra": "বাজরা",
        "jowar": "জোয়ার", "moong": "মুগ", "urad": "মাষকলাই", "tur": "তুর ডাল", "chickpea": "ছোলা",
        "masur": "মসুর ডাল", "groundnut": "চিনাবাদাম", "mustard": "সরিষা", "garlic": "রসুন",
        "ginger": "আদা", "chilli": "কাঁচা মরিচ", "brinjal": "বেগুন", "cabbage": "বাঁধাকপি",
        "cauliflower": "ফুলকপি", "okra": "ঢেঁড়স", "peas": "মটরশুঁটি", "carrot": "গাজর",
        "banana": "কলা", "apple": "আপেল", "mango": "আম", "grapes": "আঙুর", "orange": "কমলা",
        "pomegranate": "ডালিম", "lemon": "লেবু", "coconut": "নারকেল", "turmeric": "হলুদ",
        "jaggery": "গুড়", "barley": "যব", "sugarcane": "আখ", "cucumber": "শসা",
        "pumpkin": "কুমড়ো", "bottlegourd": "লাউ", "bittergourd": "করলা",
        "spinach": "পালং শাক", "methi": "মেথি শাক", "coriander": "ধনেপাতা", "papaya": "পেঁপে",
        "sunflower": "সূর্যমুখী", "sesame": "তিল",
    },
    "gu": {
        "onion": "ડુંગળી", "tomato": "ટામેટાં", "potato": "બટાકા", "wheat": "ઘઉં", "rice": "ચોખા",
        "paddy": "ડાંગર", "soybean": "સોયાબીન", "cotton": "કપાસ", "maize": "મકાઈ", "bajra": "બાજરી",
        "jowar": "જુવાર", "moong": "મગ", "urad": "અડદ", "tur": "તુવેર", "chickpea": "ચણા",
        "masur": "મસૂર", "groundnut": "મગફળી", "mustard": "રાઈ", "garlic": "લસણ", "ginger": "આદુ",
        "chilli": "મરચાં", "brinjal": "રીંગણ", "cabbage": "કોબી", "cauliflower": "ફૂલકોબી",
        "okra": "ભીંડા", "peas": "વટાણા", "carrot": "ગાજર", "banana": "કેળાં", "apple": "સફરજન",
        "mango": "કેરી", "grapes": "દ્રાક્ષ", "orange": "નારંગી", "pomegranate": "દાડમ",
        "lemon": "લીંબુ", "coconut": "નાળિયેર", "turmeric": "હળદર", "jaggery": "ગોળ",
        "barley": "જવ", "sugarcane": "શેરડી", "cucumber": "કાકડી", "pumpkin": "કોળું",
        "bottlegourd": "દૂધી", "bittergourd": "કારેલા", "spinach": "પાલક", "methi": "મેથી",
        "coriander": "કોથમીર", "papaya": "પપૈયું", "sunflower": "સૂર્યમુખી", "sesame": "તલ",
    },
    "kn": {
        "onion": "ಈರುಳ್ಳಿ", "tomato": "ಟೊಮೇಟೊ", "potato": "ಆಲೂಗಡ್ಡೆ", "wheat": "ಗೋಧಿ", "rice": "ಅಕ್ಕಿ",
        "paddy": "ಭತ್ತ", "soybean": "ಸೋಯಾಬೀನ್", "cotton": "ಹತ್ತಿ", "maize": "ಮೆಕ್ಕೆಜೋಳ", "bajra": "ಸಜ್ಜೆ",
        "jowar": "ಜೋಳ", "moong": "ಹೆಸರುಕಾಳು", "urad": "ಉದ್ದು", "tur": "ತೊಗರಿ", "chickpea": "ಕಡಲೆ",
        "masur": "ಮಸೂರ ಬೇಳೆ", "groundnut": "ಕಡಲೆಕಾಯಿ", "mustard": "ಸಾಸಿವೆ", "garlic": "ಬೆಳ್ಳುಳ್ಳಿ",
        "ginger": "ಶುಂಠಿ", "chilli": "ಮೆಣಸಿನಕಾಯಿ", "brinjal": "ಬದನೆಕಾಯಿ", "cabbage": "ಎಲೆಕೋಸು",
        "cauliflower": "ಹೂಕೋಸು", "okra": "ಬೆಂಡೆಕಾಯಿ", "peas": "ಬಟಾಣಿ", "carrot": "ಕ್ಯಾರೆಟ್",
        "banana": "ಬಾಳೆಹಣ್ಣು", "apple": "ಸೇಬು", "mango": "ಮಾವು", "grapes": "ದ್ರಾಕ್ಷಿ", "orange": "ಕಿತ್ತಳೆ",
        "pomegranate": "ದಾಳಿಂಬೆ", "lemon": "ನಿಂಬೆ", "coconut": "ತೆಂಗಿನಕಾಯಿ", "turmeric": "ಅರಿಶಿನ",
        "jaggery": "ಬೆಲ್ಲ", "barley": "ಬಾರ್ಲಿ", "sugarcane": "ಕಬ್ಬು", "cucumber": "ಸೌತೆಕಾಯಿ",
        "pumpkin": "ಕುಂಬಳಕಾಯಿ", "bottlegourd": "ಸೋರೆಕಾಯಿ", "bittergourd": "ಹಾಗಲಕಾಯಿ",
        "spinach": "ಪಾಲಕ್", "methi": "ಮೆಂತ್ಯೆ", "coriander": "ಕೊತ್ತಂಬರಿ", "papaya": "ಪಪ್ಪಾಯಿ",
        "sunflower": "ಸೂರ್ಯಕಾಂತಿ", "sesame": "ಎಳ್ಳು",
    },
    "pa": {
        "onion": "ਪਿਆਜ਼", "tomato": "ਟਮਾਟਰ", "potato": "ਆਲੂ", "wheat": "ਕਣਕ", "rice": "ਚੌਲ",
        "paddy": "ਝੋਨਾ", "soybean": "ਸੋਇਆਬੀਨ", "cotton": "ਕਪਾਹ", "maize": "ਮੱਕੀ", "bajra": "ਬਾਜਰਾ",
        "jowar": "ਜਵਾਰ", "moong": "ਮੂੰਗੀ", "urad": "ਮਾਂਹ", "tur": "ਅਰਹਰ", "chickpea": "ਛੋਲੇ",
        "masur": "ਮਸਰ", "groundnut": "ਮੂੰਗਫਲੀ", "mustard": "ਸਰ੍ਹੋਂ", "garlic": "ਲਸਣ", "ginger": "ਅਦਰਕ",
        "chilli": "ਮਿਰਚ", "brinjal": "ਬੈਂਗਣ", "cabbage": "ਬੰਦ ਗੋਭੀ", "cauliflower": "ਫੁੱਲ ਗੋਭੀ",
        "okra": "ਭਿੰਡੀ", "peas": "ਮਟਰ", "carrot": "ਗਾਜਰ", "banana": "ਕੇਲਾ", "apple": "ਸੇਬ",
        "mango": "ਅੰਬ", "grapes": "ਅੰਗੂਰ", "orange": "ਸੰਤਰਾ", "pomegranate": "ਅਨਾਰ",
        "lemon": "ਨਿੰਬੂ", "coconut": "ਨਾਰੀਅਲ", "turmeric": "ਹਲਦੀ", "jaggery": "ਗੁੜ",
        "barley": "ਜੌਂ", "sugarcane": "ਗੰਨਾ", "cucumber": "ਖੀਰਾ", "pumpkin": "ਕੱਦੂ",
        "bottlegourd": "ਲੌਕੀ", "bittergourd": "ਕਰੇਲਾ", "spinach": "ਪਾਲਕ", "methi": "ਮੇਥੀ",
        "coriander": "ਧਨੀਆ", "papaya": "ਪਪੀਤਾ", "sunflower": "ਸੂਰਜਮੁਖੀ", "sesame": "ਤਿਲ",
    },
    "ta": {
        "onion": "வெங்காயம்", "tomato": "தக்காளி", "potato": "உருளைக்கிழங்கு", "wheat": "கோதுமை",
        "rice": "அரிசி", "paddy": "நெல்", "soybean": "சோயாபீன்", "cotton": "பருத்தி",
        "maize": "மக்காச்சோளம்", "bajra": "கம்பு", "jowar": "சோளம்", "moong": "பாசிப்பயறு",
        "urad": "உளுந்து", "tur": "துவரை", "chickpea": "கொண்டைக்கடலை", "masur": "சிவப்பு பருப்பு",
        "groundnut": "நிலக்கடலை", "mustard": "கடுகு", "garlic": "பூண்டு", "ginger": "இஞ்சி",
        "chilli": "மிளகாய்", "brinjal": "கத்தரிக்காய்", "cabbage": "முட்டைக்கோஸ்",
        "cauliflower": "காலிஃபிளவர்", "okra": "வெண்டைக்காய்", "peas": "பட்டாணி", "carrot": "கேரட்",
        "banana": "வாழைப்பழம்", "apple": "ஆப்பிள்", "mango": "மாம்பழம்", "grapes": "திராட்சை",
        "orange": "ஆரஞ்சு", "pomegranate": "மாதுளை", "lemon": "எலுமிச்சை", "coconut": "தேங்காய்",
        "turmeric": "மஞ்சள்",         "jaggery": "வெல்லம்", "barley": "பார்லி", "sugarcane": "கரும்பு", "cucumber": "வெள்ளரிக்காய்",
        "pumpkin": "பூசணிக்காய்", "bottlegourd": "சுரைக்காய்", "bittergourd": "பாகற்காய்",
        "spinach": "கீரை", "methi": "வெந்தயக்கீரை", "coriander": "கொத்தமல்லி", "papaya": "பப்பாளி",
        "sunflower": "சூரியகாந்தி", "sesame": "எள்",
    },
    "te": {
        "onion": "ఉల్లిపాయ", "tomato": "టమాటా", "potato": "బంగాళాదుంప", "wheat": "గోధుమ",
        "rice": "బియ్యం", "paddy": "వరి", "soybean": "సోయాబీన్", "cotton": "పత్తి",
        "maize": "మొక్కజొన్న", "bajra": "సజ్జలు", "jowar": "జొన్నలు", "moong": "పెసలు",
        "urad": "మినుములు", "tur": "కందులు", "chickpea": "శనగలు", "masur": "మసూర్ పప్పు",
        "groundnut": "వేరుశెనగ", "mustard": "ఆవాలు", "garlic": "వెల్లుల్లి", "ginger": "అల్లం",
        "chilli": "మిరపకాయ", "brinjal": "వంకాయ", "cabbage": "క్యాబేజీ", "cauliflower": "కాలీఫ్లవర్",
        "okra": "బెండకాయ", "peas": "బఠానీలు", "carrot": "క్యారెట్", "banana": "అరటిపండు",
        "apple": "ఆపిల్", "mango": "మామిడి", "grapes": "ద్రాక్ష", "orange": "నారింజ",
        "pomegranate": "దానిమ్మ", "lemon": "నిమ్మకాయ", "coconut": "కొబ్బరి", "turmeric": "పసుపు",
        "jaggery": "బెల్లం", "barley": "బార్లీ", "sugarcane": "చెరకు", "cucumber": "దోసకాయ",
        "pumpkin": "గుమ్మడికాయ", "bottlegourd": "సొరకాయ", "bittergourd": "కాకరకాయ",
        "spinach": "పాలకూర", "methi": "మెంతికూర", "coriander": "కొత్తిమీర", "papaya": "బొప్పాయి",
        "sunflower": "పొద్దుతిరుగుడు", "sesame": "నువ్వులు",
    },
}
LANG_CROP_ALIASES = {
    "bn": {"onion": ["পেঁয়াজ"], "tomato": ["টমেটো"], "potato": ["আলু"], "wheat": ["গম"], "rice": ["চাল"], "soybean": ["সয়াবিন"], "cotton": ["তুলা"], "maize": ["ভুট্টা"], "chickpea": ["ছোলা"], "chilli": ["কাঁচা মরিচ"]},
    "gu": {"onion": ["ડુંગળી"], "tomato": ["ટામેટાં"], "potato": ["બટાકા"], "wheat": ["ઘઉં"], "rice": ["ચોખા"], "soybean": ["સોયાબીન"], "cotton": ["કપાસ"], "maize": ["મકાઈ"], "chickpea": ["ચણા"], "chilli": ["મરચાં"]},
    "kn": {"onion": ["ಈರುಳ್ಳಿ"], "tomato": ["ಟೊಮೇಟೊ"], "potato": ["ಆಲೂಗಡ್ಡೆ"], "wheat": ["ಗೋಧಿ"], "rice": ["ಅಕ್ಕಿ"], "soybean": ["ಸೋಯಾಬೀನ್"], "cotton": ["ಹತ್ತಿ"], "maize": ["ಮೆಕ್ಕೆಜೋಳ"], "chickpea": ["ಕಡಲೆ"], "chilli": ["ಮೆಣಸಿನಕಾಯಿ"]},
    "pa": {"onion": ["ਪਿਆਜ਼"], "tomato": ["ਟਮਾਟਰ"], "potato": ["ਆਲੂ"], "wheat": ["ਕਣਕ"], "rice": ["ਚੌਲ"], "soybean": ["ਸੋਇਆਬੀਨ"], "cotton": ["ਕਪਾਹ"], "maize": ["ਮੱਕੀ"], "chickpea": ["ਛੋਲੇ"], "chilli": ["ਮਿਰਚ"]},
    "ta": {"onion": ["வெங்காயம்"], "tomato": ["தக்காளி"], "potato": ["உருளைக்கிழங்கு"], "wheat": ["கோதுமை"], "rice": ["அரிசி"], "soybean": ["சோயாபீன்"], "cotton": ["பருத்தி"], "maize": ["மக்காச்சோளம்"], "chickpea": ["கொண்டைக்கடலை"], "chilli": ["மிளகாய்"]},
    "te": {"onion": ["ఉల్లిపాయ"], "tomato": ["టమాటా"], "potato": ["బంగాళాదుంప"], "wheat": ["గోధుమ"], "rice": ["బియ్యం"], "soybean": ["సోయాబీన్"], "cotton": ["పత్తి"], "maize": ["మొక్కజొన్న"], "chickpea": ["శనగలు"], "chilli": ["మిరపకాయ"]},
}
for lang, labels in LANG_CROP_LABELS.items():
    for entry in COMM:
        entry["al"].extend(LANG_CROP_ALIASES.get(lang, {}).get(entry["key"], []))
        label = labels.get(entry["key"])
        if label and label not in entry["al"]:
            entry["al"].append(label)
POPULAR = ["onion", "tomato", "potato", "wheat", "rice", "soybean", "cotton", "maize", "groundnut", "garlic", "chilli", "banana"]

def _wordchar(ch):
    return unicodedata.category(ch)[0] in "LMN"

def has(text, alias):
    if not alias:
        return False
    if alias.isascii():
        return re.search(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])", text) is not None
    dev = any("\u0900" <= ch <= "\u097F" for ch in alias)
    candidates = (text, text.replace("्य", "")) if dev else (text,)
    if len(alias) >= 4:
        return any(alias in candidate for candidate in candidates)
    # short non-Latin alias: must start a word; the longest matching alias wins in find_commodity
    for candidate in candidates:
        start = 0
        while True:
            i = candidate.find(alias, start)
            if i < 0:
                break
            before = candidate[i - 1] if i else ""
            after = candidate[i + len(alias)] if i + len(alias) < len(candidate) else ""
            tail = candidate[i + len(alias):]
            inflected = dev and tail.startswith((
                "चा", "ची", "चे", "च्या", "ाचा", "ाची", "ाचे", "ाच्या", "का", "की", "के", "को", "में",
            ))
            end_ok = not dev or not (after and _wordchar(after)) or inflected
            if not (before and _wordchar(before)) and end_ok:
                return True
            start = i + 1
    return False

def entry_for(name):
    n = (name or "").lower()
    for e in COMM:
        if any(s in n for s in e["subs"]):
            return e
    return None

def comm_key(name):
    e = entry_for(name)
    return e["key"] if e else ""

def label(name, lang):
    e = entry_for(name)
    if e:
        return LANG_CROP_LABELS.get(lang, {}).get(e["key"], e.get(lang, re.sub(r"\s+", " ", name.split("(")[0]).strip().title()))
    return re.sub(r"\s+", " ", name.split("(")[0]).strip().title() or name

def state_label(en, lang):
    for s in STATE_TABLE:
        if s["en"] == en:
            return s.get(lang, en)
    return en

def find_state(text):
    for s in STATE_TABLE:
        if any(has(text, a.lower()) if a.isascii() else has(text, a) for a in (s["en"], s["hi"], s["mr"])):
            return s["en"]

# ---------- HTTP ----------
def _exception_type_chain(error):
    names, pending, seen = [], [error], set()
    while pending and len(names) < 5:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        name = type(current).__name__
        if name not in names:
            names.append(name)
        for nested in (current.__cause__, current.__context__, *current.args):
            if isinstance(nested, BaseException):
                pending.append(nested)
    return "/".join(names)

def _get(params, timeout=(10, 90), tries=3):
    last = "upstream_error"
    for i in range(tries):
        try:
            r = requests.get(URL.format(RES), params=params, timeout=timeout,
                             headers={"Accept": "application/json", "User-Agent": "kisanly/1.0"})
            if r.status_code == 200:
                return r.json(), None
            last = f"http_{r.status_code}"
            if r.status_code in (400, 401, 403, 404):
                return None, last
        except requests.Timeout:
            last = "timeout"
        except requests.RequestException as e:
            last = _exception_type_chain(e)
        except ValueError:
            last = "invalid_response"
        time.sleep(1.5 * (i + 1))
    return None, last

def _pages(filters, limit=1000, max_pages=25):
    rows, off, err = [], 0, None
    for _ in range(max_pages):
        j, err = _get({"api-key": KEY, "format": "json", "limit": limit, "offset": off, **filters})
        if err:
            return rows, (None if rows else err)
        recs = j.get("records") if isinstance(j, dict) else None
        if not isinstance(recs, list):
            return rows, (None if rows else "invalid_response")
        rows += recs
        try:
            total = int(j.get("total") or 0)
        except (TypeError, ValueError):
            total = 0
        off += len(recs)
        if not recs or (total and off >= total) or (not total and len(recs) < limit):
            break
    return rows, None

def fetch_state_rows(state):
    global _style
    styles = ([_style] + [s for s in STYLES if s != _style]) if _style else list(STYLES)
    aliases = next((s["api"] for s in STATE_TABLE if s["en"] == state), [state])
    err = None
    for alias in aliases:
        for st in styles:
            rows, e = _pages({st: alias})
            if rows:
                _style = st
                return rows, None
            err = e or err
    return [], err or "no_records"

def aggregate_rows(raw):
    by = {}
    for x in raw:
        try:
            date = dt.datetime.strptime(x["arrival_date"], "%d/%m/%Y").date().isoformat()
            c, m = x["commodity"].strip(), x["market"].strip()
            mn, mx, md = int(float(x["min_price"])), int(float(x["max_price"])), int(float(x["modal_price"]))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if md <= 0 or not c or not m:
            continue
        details = ((x.get("district") or "").strip(), (x.get("variety") or "").strip(), (x.get("grade") or "").strip())
        by.setdefault((c, m, date), []).append((mn, mx, md, *details))
    out = []
    for (c, m, date), values in by.items():
        grouped = {}
        for value in values:
            grouped.setdefault((value[4], value[5]), []).append(value)
        varieties = []
        for (variety, grade), entries in grouped.items():
            varieties.append({
                "variety": variety, "grade": grade,
                "min": min(x[0] for x in entries), "max": max(x[1] for x in entries),
                "modal": round(sum(x[2] for x in entries) / len(entries)),
            })
        out.append({
            "commodity": c, "market": m, "district": values[0][3],
            "variety": values[0][4] if len(varieties) == 1 else "",
            "grade": values[0][5] if len(varieties) == 1 else "",
            "date": date, "min": min(x[0] for x in values), "max": max(x[1] for x in values),
            "modal": round(sum(x[2] for x in values) / len(values)), "varieties": varieties,
        })
    return out

# ---------- state store ----------
def _path(state):
    return CACHE_DIR / ("state_" + re.sub(r"\W+", "_", state.lower()) + ".json")

def _entry(state):
    with _lock:
        e = _S.get(state)
        if e is None:
            e = _S[state] = {"rows": [], "fetched": 0, "loading": False, "error": None, "next_try": 0}
            try:
                d = json.loads(_path(state).read_text())
                e["rows"], e["fetched"] = d["rows"], d["fetched"]
                if any("varieties" not in row for row in e["rows"]):
                    e["fetched"] = 0
            except Exception:
                pass
        return e

def _hist():
    global _HIST
    if _HIST is None:
        try:
            _HIST = json.loads((CACHE_DIR / "history.json").read_text())
        except Exception:
            _HIST = {}
    return _HIST

def _remember(rows):
    h = _hist()
    cutoff = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    for r in rows:
        d = h.setdefault(f"{r['commodity']}|{r['market']}", {})
        d[r["date"]] = [r["min"], r["max"], r["modal"]]
    for k in list(h):
        h[k] = {d: v for d, v in h[k].items() if d >= cutoff}
    try:
        (CACHE_DIR / "history.json").write_text(json.dumps(h))
    except Exception:
        pass

def _refresh(state):
    e = _entry(state)
    try:
        raw, err = fetch_state_rows(state)
        rows = aggregate_rows(raw)
        if rows:
            e.update(rows=rows, fetched=time.time(), error=None)
            try:
                _path(state).write_text(json.dumps({"rows": rows, "fetched": e["fetched"]}))
            except Exception:
                pass
            _remember(rows)
        else:
            e["error"] = err or "no_records"
            e["next_try"] = time.time() + 60
    except Exception:
        e["error"] = "upstream_error"
        e["next_try"] = time.time() + 60
    finally:
        e["loading"] = False

def refresh_async(state, force=False):
    if not KEY:
        return
    e = _entry(state)
    with _lock:
        fresh = e["rows"] and time.time() - e["fetched"] < TTL
        if e["loading"] or (not force and (fresh or time.time() < e["next_try"])):
            return
        e["loading"] = True
        e["error"] = None
    threading.Thread(target=_refresh, args=(state,), daemon=True).start()

def snapshot(state):
    refresh_async(state)
    e = _entry(state)
    if not KEY:
        status = "not_configured"
    elif e["rows"]:
        status = "live"
    elif e["loading"]:
        status = "loading"
    else:
        status = e["error"] or "loading"
    return {"rows": e["rows"], "status": status, "fetched": e["fetched"],
            "refreshing": e["loading"], "error": e["error"]}

# ---------- queries ----------
def markets(state):
    return sorted({r["market"] for r in snapshot(state)["rows"]})

def commodities(state, lang):
    snap = snapshot(state)
    cnt = {}
    latest_date = max((r["date"] for r in snap["rows"]), default=None)
    recent_keys = {comm_key(r["commodity"]) for r in snap["rows"] if r["date"] == latest_date}
    for r in snap["rows"]:
        cnt.setdefault(r["commodity"], set()).add(r["market"])
    out = [{"id": n, "key": comm_key(n), "label": label(n, lang), "n": len(m)} for n, m in cnt.items()]
    pop = {k: i for i, k in enumerate(POPULAR)}
    for o in out:
        o["popular"] = o["key"] in pop
        o["recent"] = o["key"] in recent_keys
    out.sort(key=lambda o: (
        0 if o["key"] in pop else (1 if o["recent"] else 2),
        pop.get(o["key"], 99),
        -o["n"],
        o["label"].lower()))
    # keep one tile per popular key (the commodity with most markets)
    seen, final = set(), []
    for o in out:
        if o["popular"]:
            if o["key"] in seen:
                o["popular"] = False
            seen.add(o["key"])
        final.append(o)
    return {"status": snap["status"], "items": final}

def find_commodity(text, state, extra_aliases=None):
    names = {}
    for r in snapshot(state)["rows"]:
        names.setdefault(r["commodity"], set()).add(r["market"])
    best, best_len = None, 0
    for e in COMM:  # the longest matching alias wins ("groundnut" beats "moong" when one word contains the other)
        aliases = e["al"]
        extra = (extra_aliases or {}).get(e["key"])
        if extra:
            aliases = (*aliases, extra)
        hit = max((len(a) for a in aliases if has(text, a.lower() if a.isascii() else a)), default=0)
        if hit > best_len:
            best, best_len = e, hit
    if best:
        cands = [n for n in names if entry_for(n) is best]
        if cands:
            return max(cands, key=lambda n: len(names[n])), best["key"]
        return None, best["key"]
    low = {n.split("(")[0].strip().lower(): n for n in names}
    for w in re.findall(r"[a-z]{4,}", text):
        if w in low:
            return low[w], ""
        m = difflib.get_close_matches(w, list(low), n=1, cutoff=0.86)
        if m:
            return low[m[0]], ""
    return None, ""

def has_commodity(name, state):
    return any(r["commodity"] == name for r in snapshot(state)["rows"])

def records(commodity, market):
    d = _hist().get(f"{commodity}|{market}", {})
    return sorted(({"date": k, "min": v[0], "max": v[1], "modal": v[2]} for k, v in d.items()),
                  key=lambda r: r["date"], reverse=True)

def board(commodity, state):
    snap = snapshot(state)
    rows = [r for r in snap["rows"] if r["commodity"] == commodity]
    out, avg = [], None
    if rows:
        top = max(r["date"] for r in rows)
        cutoff = (dt.date.fromisoformat(top) - dt.timedelta(days=2)).isoformat()
        latest = {}
        for r in rows:
            if r["date"] >= cutoff and (r["market"] not in latest or r["date"] > latest[r["market"]]["date"]):
                latest[r["market"]] = r
        for mk, r in latest.items():
            older = [x for x in records(commodity, mk) if x["date"] < r["date"]]
            previous = older[0] if older else None
            out.append({**r, "change": r["modal"] - previous["modal"] if previous else None,
                        "previous_date": previous["date"] if previous else None})
        avg = round(sum(r["modal"] for r in out) / len(out))
        for r in out:
            r["vs_avg"] = r["modal"] - avg
        out.sort(key=lambda r: -r["modal"])
    status = snap["status"]
    if snap["rows"] and not out:
        status = "no_records"
    latest_date = max((r["date"] for r in out), default=None)
    if latest_date and latest_date < dt.date.today().isoformat():
        status = "stale"
    return {"crop": commodity, "state": state, "source": "live" if out else "none", "avg": avg, "count": len(out),
            "date": max((r["date"] for r in out), default=None), "rows": out[:80], "fetched": snap["fetched"],
            "live_status": status, "refreshing": snap["refreshing"], "refresh_error": snap["error"]}

def diagnose():
    out = {"key_set": bool(KEY), "resource": RES, "checks": []}
    if not KEY:
        return out
    probes = [("no filter", {})] + [(f"{s}=Maharashtra", {s: "Maharashtra"}) for s in STYLES]
    for name, f in probes:
        t = time.time()
        j, err = _get({"api-key": KEY, "format": "json", "limit": 2, **f}, timeout=(10, 90), tries=1)
        rec = (j or {}).get("records") or []
        out["checks"].append({"probe": name, "error": err, "seconds": round(time.time() - t, 1),
                              "records": len(rec), "total": (j or {}).get("total"),
                              "message": str((j or {}).get("message", ""))[:120] or None,
                              "fields": list(rec[0].keys()) if rec else None,
                              "example": {k: rec[0].get(k) for k in ("state", "district", "market", "commodity", "arrival_date", "modal_price")} if rec else None})
    return out


for _e in COMM:  # extra spoken forms
    if _e["key"] == "rice":
        _e["al"] += ["\u09ad\u09be\u09a4"]