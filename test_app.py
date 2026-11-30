import unittest, tempfile, base64, io
from pathlib import Path
from unittest.mock import Mock, patch
import datalayer as dl
dl.CACHE_DIR = Path(tempfile.mkdtemp()); dl._HIST = None
import app

def rec(state, district, market, commodity, modal, date="27/11/2026", variety="Other"):
    return {"state": state, "district": district, "market": market, "commodity": commodity, "variety": variety,
            "arrival_date": date, "min_price": str(modal - 300), "max_price": str(modal + 300), "modal_price": str(modal)}

MH = [rec("Maharashtra", "Nashik", "Lasalgaon", "Onion", 1700), rec("Maharashtra", "Nashik", "Lasalgaon", "Onion", 1750, variety="Red"),
      rec("Maharashtra", "Pune", "Pune", "Onion", 1500), rec("Maharashtra", "Pune", "Pune", "Rice", 3100),
      rec("Maharashtra", "Nashik", "Nashik", "Rice", 3000), rec("Maharashtra", "Nashik", "Nashik", "Bhindi(Ladies Finger)", 3500),
      rec("Maharashtra", "Nashik", "Nashik", "Wheat", 2800)]
PB = [rec("Punjab", "Ludhiana", "Ludhiana", "Wheat", 2500), rec("Punjab", "Ludhiana", "Ludhiana", "Paddy(Dhan)(Common)", 2300)]

def fake_get(params, timeout=None, tries=3):
    key = [v for k, v in params.items() if k.startswith("filters")]
    data = PB if key and key[0] == "Punjab" else MH if key and key[0] == "Maharashtra" else []
    return {"total": len(data), "records": data}, None

class T(unittest.TestCase):
    def setUp(self):
        dl.KEY = "x"; app.KEY = "x"; dl._S.clear(); dl._HIST = {}
        self.c = app.app.test_client()
        with patch.object(dl, "_get", fake_get):
            dl._entry("Maharashtra"); dl._refresh("Maharashtra"); dl._entry("Punjab"); dl._refresh("Punjab")

    def q(self, text, lang="en", **kw):
        return self.c.post("/api/query", json={"text": text, "lang": lang, **kw}).get_json()

    def test_any_crop_from_data_not_a_fixed_list(self):
        ids = {c["id"] for c in self.c.get("/api/meta?state=Maharashtra&lang=en").get_json()["commodities"]}
        self.assertTrue({"Onion", "Rice", "Wheat", "Bhindi(Ladies Finger)"} <= ids)

    def test_rice_typed_in_english_and_marathi(self):
        self.assertEqual(self.q("rice price in Pune")["title"], "Rice · Pune")
        r = self.q("पुण्यात तांदळाचा भाव", "mr")
        self.assertEqual(r["type"], "price"); self.assertIn("तांदूळ", r["title"]); self.assertIn("पुणे", r["title"])

    def test_city_query_matches_market_with_apmc_prefix(self):
        rows = dl._S["Maharashtra"]["rows"]
        rows[:] = [r for r in rows if r["market"] != "Pune"]
        rows.append({"commodity": "Rice", "market": "APMC Pune", "district": "Pune",
                     "date": "2026-11-27", "min": 2800, "max": 3400, "modal": 3100})
        r = self.q("rice price in Pune")
        self.assertEqual(r["type"], "price")
        self.assertEqual(r["record"]["modal"], 3100)

    def test_query_uses_live_market_names_after_previous_city_and_crop(self):
        dl._S["Maharashtra"]["rows"].append(
            {"commodity": "Rice", "market": "Mangaon", "district": "Raigad",
             "date": "2026-11-28", "min": 3000, "max": 3600, "modal": 3300})
        previous = self.q("onion price in Lasalgaon")
        result = self.q("rice price in Mangaon", state="Maharashtra", crop=previous["crop"],
                        ctx=previous["ctx"])
        self.assertEqual(result["title"], "Rice · Mangaon")
        self.assertEqual(result["record"]["modal"], 3300)

    def test_marathi_maize_forms_and_city_do_not_reuse_selected_onion(self):
        dl._S["Maharashtra"]["rows"].append(
            {"commodity": "Maize", "market": "APMC Barshi", "district": "Barshi",
             "date": "2026-11-30", "min": 3900, "max": 4300, "modal": 4100})
        for form in ("मक्याचा", "मकाचा"):
            with self.subTest(form=form):
                result = self.q(f"आज बार्शीमध्ये {form} भाव काय आहे?", "mr", state="Maharashtra",
                                crop="Onion", ctx={"state": "Maharashtra", "crop": "Onion", "market": "Lasalgaon"})
                self.assertEqual(result["crop"], "Maize")
                self.assertEqual(result["record"]["modal"], 4100)
                self.assertEqual(result["title"], "मका · बार्शी")

    def test_marathi_karjat_is_reported_as_missing_instead_of_generic_markets(self):
        dl._S["Maharashtra"]["rows"].append(
            {"commodity": "Maize", "market": "APMC Beed", "district": "Beed",
             "date": "2026-11-30", "min": 3000, "max": 3300, "modal": 3150})
        result = self.q("आज कर्जतमध्ये मकाचा भाव काय आहे?", "mr", state="Maharashtra",
                        crop="Onion", ctx={"state": "Maharashtra", "crop": "Onion", "market": "Lasalgaon"})
        self.assertEqual(result["type"], "compare")
        self.assertIn("कर्जत", result["reply"])
        self.assertIn("मका", result["reply"])
        self.assertNotIn("कांदा", result["reply"])

    def test_crop_forms_are_recognized_in_all_supported_languages(self):
        cases = {
            "en": "onions price",
            "hi": "प्याज का भाव",
            "mr": "कांद्याचा भाव",
            "bn": "পেঁয়াজের দাম",
            "gu": "ડુંગળીનો ભાવ",
            "kn": "ಈರುಳ್ಳಿಯ ಬೆಲೆ",
            "pa": "ਪਿਆਜ਼ ਦਾ ਭਾਅ",
            "ta": "வெங்காயம் விலை",
            "te": "ఉల్లిపాయ ధర",
        }
        for lang, text in cases.items():
            with self.subTest(lang=lang):
                result = self.q(text, lang)
                self.assertEqual(result["crop"], "Onion")

    def test_all_supported_crop_labels_match_for_every_crop(self):
        rows = [{"commodity": entry["subs"][0], "market": "Pune"} for entry in dl.COMM]
        locales = {
            "en": {entry["key"]: entry["al"][0] for entry in dl.COMM},
            "hi": {entry["key"]: entry["hi"] for entry in dl.COMM},
            "mr": {entry["key"]: entry["mr"] for entry in dl.COMM},
            **dl.LANG_CROP_LABELS,
        }
        with patch.object(dl, "snapshot", return_value={"rows": rows}):
            for lang, labels in locales.items():
                for key, label in labels.items():
                    with self.subTest(lang=lang, crop=key):
                        _, detected = dl.find_commodity(label, "Maharashtra", app.CROP_GEN.get(lang, {}))
                        self.assertEqual(detected, key)

    def test_local_city_names_match_across_all_supported_indic_scripts(self):
        markets = [f"APMC {entry['en']}" for entry in app.LOCAL.values()]
        schemes = {
            "bn": app.sanscript.BENGALI, "gu": app.sanscript.GUJARATI,
            "kn": app.sanscript.KANNADA, "pa": app.sanscript.GURMUKHI,
            "ta": app.sanscript.TAMIL, "te": app.sanscript.TELUGU,
        }
        for entry in app.LOCAL.values():
            expected = f"APMC {entry['en']}"
            for alias in (entry["hi"], entry["mr"]):
                with self.subTest(city=entry["en"], alias=alias):
                    self.assertEqual(app.guess_market(alias, markets), expected)
            for lang, scheme in schemes.items():
                alias = app.sanscript.transliterate(entry["hi"], app.sanscript.DEVANAGARI, scheme)
                for spelling in (alias, alias.rstrip(app._CITY_VIRAMAS)):
                    with self.subTest(city=entry["en"], lang=lang, spelling=spelling):
                        self.assertEqual(app.guess_market(spelling, markets), expected)

    def test_dynamic_market_names_get_indic_aliases(self):
        market = "Mangaon"
        dev_name = app.sanscript.transliterate(market.lower(), app.sanscript.ITRANS, app.sanscript.DEVANAGARI)
        self.assertEqual(app.guess_market(dev_name, [market]), market)
        for scheme in app._CITY_TRANSLITERATION_SCHEMES:
            alias = app.sanscript.transliterate(dev_name, app.sanscript.DEVANAGARI, scheme)
            with self.subTest(scheme=scheme):
                self.assertEqual(app.guess_market(alias, [market]), market)

    def test_unknown_explicit_city_does_not_reuse_previous_market(self):
        previous = self.q("onion price in Lasalgaon")
        result = self.q("rice price in Nowhereville", state="Maharashtra", crop=previous["crop"],
                        ctx=previous["ctx"])
        self.assertEqual(result["type"], "compare")
        self.assertNotIn("market", result["ctx"])

    def test_spoken_price_report_localizes_apmc_city(self):
        dl._S["Maharashtra"]["rows"].append(
            {"commodity": "Wheat", "market": "APMC Beed", "district": "Beed",
             "date": "2026-11-28", "min": 3500, "max": 3738, "modal": 3619})
        r = self.q("Beed mein gehu ka bhav", "hi")
        self.assertEqual(r["speech_title"], "गेहूं · बीड")
        self.assertIn("बीड मंडी में", r["speech_reply"])
        self.assertNotIn("APMC", r["speech_reply"])
        r = self.q("Beed madhe gahu cha bhav", "mr")
        self.assertEqual(r["speech_title"], "गहू · बीड")
        self.assertIn("बीड बाजार समितीत", r["speech_reply"])

    def test_okra_by_hindi_name(self):
        self.assertEqual(self.q("भिंडी का भाव", "hi")["crop"], "Bhindi(Ladies Finger)")

    def test_state_switch_by_voice(self):
        r = self.q("Punjab mein gehu ka bhav", "hi")
        self.assertEqual(r["state"], "Punjab"); self.assertEqual(r["record"]["modal"], 2500)

    def test_board_is_filtered_to_state_and_crop(self):
        b = self.c.get("/api/board?crop=Wheat&state=Punjab&lang=en").get_json()
        self.assertEqual([r["market"] for r in b["rows"]], ["Ludhiana"])
        b = self.c.get("/api/board?crop=Onion&state=Maharashtra&lang=en").get_json()
        self.assertEqual(b["count"], 2); self.assertEqual(b["rows"][0]["market"], "Lasalgaon")
        self.assertEqual(b["rows"][0]["modal"], 1725)
        self.assertEqual({v["variety"]: v["modal"] for v in b["rows"][0]["varieties"]},
                         {"Other": 1700, "Red": 1750})
        self.assertTrue(b["fetched"])

    def test_board_change_identifies_previous_record_date(self):
        dl._HIST["Onion|Lasalgaon"] = {"2026-11-26": [1400, 2000, 1600]}
        b = self.c.get("/api/board?crop=Onion&state=Maharashtra&lang=en").get_json()
        lasalgaon = next(r for r in b["rows"] if r["market"] == "Lasalgaon")
        self.assertEqual(lasalgaon["previous_date"], "2026-11-26")
        self.assertEqual(lasalgaon["change"], 125)

    def test_manual_refresh_bypasses_cache_ttl(self):
        with patch.object(dl, "refresh_async") as refresh:
            response = self.c.post("/api/refresh", json={"state": "Maharashtra"})
        self.assertEqual(response.status_code, 200)
        refresh.assert_any_call("Maharashtra", force=True)

    def test_manual_refresh_rejects_unknown_state(self):
        response = self.c.post("/api/refresh", json={"state": "Not a state"})
        self.assertEqual(response.status_code, 400)

    def test_empty_resource_id_uses_default(self):
        with patch.dict("os.environ", {"DATA_GOV_RESOURCE_ID": "  "}):
            self.assertEqual(dl.resource_id(), dl.DEFAULT_RESOURCE_ID)

    def test_connection_diagnostics_include_types_not_exception_text(self):
        error = dl.requests.ConnectionError("api-key=must-not-leak")
        error.__cause__ = OSError("sensitive network detail")
        self.assertEqual(dl._exception_type_chain(error), "ConnectionError/OSError")

    def test_crop_not_sold_in_that_market_offers_best_markets(self):
        r = self.q("rice price in Lasalgaon")
        self.assertEqual(r["type"], "compare"); self.assertTrue(r["items"])

    def test_no_sample_prices_when_loading(self):
        dl._S["Kerala"] = {"rows": [], "fetched": 0, "loading": True, "error": None, "next_try": 0}
        self.assertEqual(self.c.get("/api/board?crop=Rice&state=Kerala").get_json()["live_status"], "loading")

    def test_sale_note(self):
        r = self.q("rice 40 quintal sale note in Pune")
        self.assertEqual(r["type"], "confirm_note")
        n = self.c.post("/api/note", json={**r["pending"], "lang": "en",
                                           "commission_percent": 2.5, "transport_cost": 2000}).get_json()
        self.assertIn("40", n["note"])
        self.assertIn("Estimated after-cost range: ₹107200 to ₹130600", n["note"])
        for lang in app.NOTE:
            localized = self.c.post("/api/note", json={**r["pending"], "lang": lang,
                                                       "commission_percent": 2.5,
                                                       "transport_cost": 2000}).get_json()
            self.assertIn("Kisanly", localized["note"].splitlines()[0])

    def test_sale_note_can_be_created_without_cost_estimates(self):
        r = self.q("rice 40 quintal sale note in Pune")
        n = self.c.post("/api/note", json={**r["pending"], "lang": "en"}).get_json()
        self.assertIn("Estimated value range:", n["note"])
        self.assertNotIn("Commission:", n["note"])
        self.assertNotIn("Estimated after-cost range:", n["note"])

    def test_trader_offer_check_uses_localized_digits_and_context(self):
        result = self.q("व्यापारी १५०० बोलतोय", "mr",
                        ctx={"crop": "Onion", "market": "Lasalgaon", "state": "Maharashtra"})
        self.assertEqual(result["type"], "offer_check")
        self.assertIn("₹1500", result["reply"])
        self.assertIn("₹225", result["reply"])
        self.assertIn("किमान ₹1400 च्या जवळ", result["reply"])

    def test_trader_offer_parses_fifteen_hundred(self):
        for text in ("trader offering 15 sau", "trader offering 15 hundred",
                     "व्यापारी १५ सौ बोलतोय", "व्यापारी पंधरा शंभर बोलतोय"):
            with self.subTest(text=text):
                result = self.q(text, "mr",
                                ctx={"crop": "Onion", "market": "Lasalgaon", "state": "Maharashtra"})
                self.assertEqual(result["type"], "offer_check")
                self.assertIn("₹1500", result["reply"])
        for phrase in ("fifteen hundred", "पंद्रह सौ", "পনেরো একশ", "પંદર સો",
                       "ಹದಿನೈದು ನೂರು", "ਪੰਦਰਾਂ ਸੌ", "பதினைந்து நூறு", "పదిహేను వంద"):
            with self.subTest(phrase=phrase):
                self.assertEqual(app.find_qty(phrase), 1500)

    def test_trader_offer_inside_market_range_is_fair(self):
        result = self.q("trader offering 1800", ctx={"crop": "Onion", "market": "Lasalgaon"})
        self.assertEqual(result["type"], "offer_check")
        self.assertIn("within today's mandi range", result["reply"])

    def test_note_rejects_invalid_costs(self):
        result = self.c.post("/api/note", json={"crop": "Rice", "market": "Pune", "qty": 2,
                                                 "commission_percent": 101, "transport_cost": 0})
        self.assertEqual(result.status_code, 400)
        partial = self.c.post("/api/note", json={"crop": "Rice", "market": "Pune", "qty": 2,
                                                  "commission_percent": 2.5})
        self.assertEqual(partial.status_code, 400)

    def test_marathi_tts_returns_audio_from_sarvam(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"audios": [base64.b64encode(b"wav-data").decode("ascii")]}
        with patch.object(app, "SARVAM_KEY", "test-key"), patch.object(app.requests, "post", return_value=response) as post:
            result = self.c.post("/api/tts", json={"text": "सांगली बाजार समितीत भाव आहे", "lang": "mr"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.mimetype, "audio/wav")
        self.assertEqual(result.data, b"wav-data")
        self.assertEqual(post.call_args.kwargs["json"]["language_code"], "mr-IN")

    def test_sarvam_tts_supports_all_added_languages(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"audios": [base64.b64encode(b"wav-data").decode("ascii")]}
        expected = {
            "bn": ("bn-IN", "roopa_bn_conversational"),
            "gu": ("gu-IN", "pooja_gu_conversational"),
            "kn": ("kn-IN", "chaitra_kn_conversation"),
            "pa": ("pa-IN", "anand_pa_conversation"),
            "ta": ("ta-IN", "gokul_ta_narration"),
            "te": ("te-IN", "kavitha_te_conversation"),
        }
        with patch.object(app, "SARVAM_KEY", "test-key"), patch.object(app.requests, "post", return_value=response) as post:
            for lang, (code, speaker) in expected.items():
                result = self.c.post("/api/tts", json={"text": "price report", "lang": lang})
                self.assertEqual(result.status_code, 200, lang)
                payload = post.call_args.kwargs["json"]
                self.assertEqual(payload["language_code"], code)
                self.assertEqual(payload["speaker"], speaker)

    def test_new_languages_localize_crop_query_and_reply(self):
        cases = {
            "bn": ("গমের দাম", "গম"),
            "gu": ("ઘઉંનો ભાવ", "ઘઉં"),
            "kn": ("ಗೋಧಿ ಬೆಲೆ", "ಗೋಧಿ"),
            "pa": ("ਕਣਕ ਦਾ ਭਾਅ", "ਕਣਕ"),
            "ta": ("கோதுமை விலை", "கோதுமை"),
            "te": ("గోధుమ ధర", "గోధుమ"),
        }
        for lang, (text, crop_label) in cases.items():
            result = self.q(text, lang)
            self.assertEqual(result["type"], "price", lang)
            self.assertIn(crop_label, result["title"], lang)
            self.assertTrue(result["reply"], lang)

    def test_localized_sale_intent_and_spoken_quantities(self):
        requests = {
            "bn": "গম বিক্রি পঞ্চাশ কুইন্টাল",
            "gu": "ઘઉં વેચાણ પચાસ ક્વિન્ટલ",
            "kn": "ಗೋಧಿ ಮಾರಾಟ ಐವತ್ತು ಕ್ವಿಂಟಾಲ್",
            "pa": "ਕਣਕ ਵੇਚੋ ਪੰਜਾਹ ਕੁਇੰਟਲ",
            "ta": "கோதுமை விற்க ஐம்பது குவிண்டால்",
            "te": "గోధుమ అమ్మకం యాభై క్వింటాళ్లు",
        }
        for lang, text in requests.items():
            result = self.q(text, lang)
            self.assertEqual(result["type"], "confirm_note", lang)
            self.assertEqual(result["pending"]["qty"], 50, lang)

    def test_sarvam_stt_receives_selected_indic_language(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"transcript": "crop price", "language_code": "bn-IN"}
        for lang in ("bn-IN", "gu-IN", "kn-IN", "pa-IN", "ta-IN", "te-IN"):
            audio = io.BytesIO(b"wav-data")
            with patch.object(app, "SARVAM_KEY", "test-key"), patch.object(app.requests, "post", return_value=response) as post:
                result = self.c.post("/api/stt", data={"lang": lang, "file": (audio, "speech.wav")},
                                     content_type="multipart/form-data")
            self.assertEqual(result.status_code, 200)
            self.assertEqual(post.call_args.kwargs["data"]["language_code"], lang)

    def test_tts_rejects_unsupported_language(self):
        with patch.object(app, "SARVAM_KEY", "test-key"), patch.object(app.requests, "post") as post:
            result = self.c.post("/api/tts", json={"text": "hello", "lang": "xx"})
        self.assertEqual(result.status_code, 400)
        post.assert_not_called()


class ScriptOverlapTests(unittest.TestCase):
    def test_gujarati_groundnut_is_not_mistaken_for_moong(self):
        with patch.object(dl, "snapshot", return_value={"rows": [
                {"commodity": "Groundnut", "market": "Rajkot"}, {"commodity": "Green Gram (Moong)(Whole)", "market": "Rajkot"}],
                "status": "live", "fetched": 0, "refreshing": False}):
            self.assertEqual(dl.find_commodity("\u0aae\u0a97\u0aab\u0ab3\u0ac0\u0aa8\u0acb \u0aad\u0abe\u0ab5", "Gujarat")[0], "Groundnut")
            self.assertEqual(dl.find_commodity("\u0aae\u0a97 \u0aad\u0abe\u0ab5", "Gujarat")[0], "Green Gram (Moong)(Whole)")


if __name__ == "__main__":
    unittest.main()