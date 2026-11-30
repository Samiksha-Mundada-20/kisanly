# Kisanly: voice mandi price assistant for farmers

Ask in Marathi, Hindi, Bengali, Gujarati, Kannada, Punjabi, Tamil, Telugu or English about **any crop** in **any state**. Prices come live from the government Agmarknet dataset on data.gov.in. The app never shows made-up prices.

## Run
    cp .env.example .env      # then put your keys in .env (never commit it)
    docker compose up --build
Open http://localhost:8000 in Chrome. The first load of a state can take 1-2 minutes (the government API is slow); data is cached on disk for 10 minutes and survives restarts. The app checks for updates automatically every 10 minutes while open, and farmers can use “Check for updated prices” to check sooner.

Vercel functions are pinned to Mumbai (`bom1`) to reach the India-hosted market data API.

## Keys (environment variables)
| Name | Required | Purpose |
|---|---|---|
| DATA_GOV_API_KEY | Yes, for prices | data.gov.in key. Without it the app says no live data |
| SARVAM_API_KEY | No | Sarvam speech-to-text and text-to-speech for all nine app languages; browser speech recognition/voice is used when unavailable |

## If prices do not appear
Open http://localhost:8000/api/diag . It tests the API with your key (the key is never shown) and tells you the exact reason: wrong key, timeout, wrong filter, or empty data.

## How it works
Background loader pulls a whole state (paged, long timeouts, retries) -> crops and markets are discovered from the data -> price board, voice/typed questions, 7-day trend (builds up from daily snapshots), WhatsApp-ready sale note.

The price board shows variety-wise prices, per-kg and per-20-kg equivalents, and how recently data was refreshed. Farmers can ask by voice whether a trader's offer is below, within, or above the mandi's reported range. Sale notes ask for commission and transport costs before estimating take-home proceeds; neither cost is assumed by default.
