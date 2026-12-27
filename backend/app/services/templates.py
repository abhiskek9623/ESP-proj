from __future__ import annotations

from backend.app.schemas.chat import LanguageCode

IMD_URL = "https://mausam.imd.gov.in"

GREETING_MESSAGES: dict[LanguageCode, str] = {
    "en": "Hello! Ask me about current weather, rain, or the 7-day forecast for any city.",
    "hi": "नमस्ते! किसी भी शहर के आज के मौसम, बारिश या 7 दिनों के पूर्वानुमान के बारे में पूछें।",
    "kn": "ನಮಸ್ಕಾರ! ಯಾವುದೇ ನಗರದ ಪ್ರಸ್ತುತ ಹವಾಮಾನ, ಮಳೆ ಅಥವಾ 7 ದಿನಗಳ ಮುನ್ಸೂಚನೆಯ ಬಗ್ಗೆ ಕೇಳಿ.",
    "te": "నమస్కారం! ఏదైనా నగరంలో ప్రస్తుత వాతావరణం, వర్షం లేదా 7 రోజుల సూచన గురించి అడగండి.",
}

OFF_TOPIC_MESSAGES: dict[LanguageCode, str] = {
    "en": "I only answer weather and forecast questions. Try asking about temperature, rain, or the week ahead.",
    "hi": "मैं केवल मौसम और पूर्वानुमान से जुड़े सवालों के जवाब देता हूँ। तापमान, बारिश या अगले सप्ताह के मौसम के बारे में पूछें।",
    "kn": "ನಾನು ಕೇವಲ ಹವಾಮಾನ ಮತ್ತು ಮುನ್ಸೂಚನೆ ಪ್ರಶ್ನೆಗಳಿಗೆ ಮಾತ್ರ ಉತ್ತರಿಸುತ್ತೇನೆ. ತಾಪಮಾನ, ಮಳೆ ಅಥವಾ ಮುಂದಿನ ವಾರದ ಹವಾಮಾನದ ಬಗ್ಗೆ ಕೇಳಿ.",
    "te": "నేను వాతావరణం మరియు సూచనలకు సంబంధించిన ప్రశ్నలకు మాత్రమే సమాధానం ఇస్తాను. ఉష్ణోగ్రత, వర్షం లేదా రాబోయే వారం గురించి అడగండి.",
}

WARNING_MESSAGES: dict[LanguageCode, str] = {
    "en": f"Official weather warnings are not provided here. Please check India Meteorological Department alerts at {IMD_URL}.",
    "hi": f"आधिकारिक मौसम चेतावनियाँ यहाँ उपलब्ध नहीं हैं। कृपया आधिकारिक अलर्ट के लिए {IMD_URL} देखें।",
    "kn": f"ಅಧಿಕೃತ ಹವಾಮಾನ ಎಚ್ಚರಿಕೆಗಳನ್ನು ಇಲ್ಲಿ ನೀಡಲಾಗುವುದಿಲ್ಲ. ದಯವಿಟ್ಟು {IMD_URL} ನಲ್ಲಿ ಪರಿಶೀಲಿಸಿ.",
    "te": f"అధికారిక వాతావరణ హెచ్చరికలు ఇక్కడ అందించబడవు. దయచేసి {IMD_URL} లో తనిఖీ చేయండి.",
}

RETRY_OR_SUGGESTION_MESSAGES: dict[LanguageCode, str] = {
    "en": "I couldn't understand that right now. Please try again or use one of the suggestion buttons.",
    "hi": "अभी आपका प्रश्न समझ नहीं आया। कृपया फिर से प्रयास करें या सुझाव बटन का उपयोग करें।",
    "kn": "ಈಗ ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ಅರ್ಥಮಾಡಿಕೊಳ್ಳಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ ಅಥವಾ ಸಲಹೆ ಬಟನ್‌ಗಳನ್ನು ಬಳಸಿ.",
    "te": "ప్రస్తుతం మీ ప్రశ్నను అర్థం చేసుకోలేకపోయాను. దయచేసి మళ్లీ ప్రయత్నించండి లేదా సూచన బటన్లను ఉపయోగించండి.",
}

LOCATION_REQUIRED_MESSAGES: dict[LanguageCode, str] = {
    "en": "Choose a place or share your location to get a forecast.",
    "hi": "मौसम जानने के लिए कृपया कोई स्थान चुनें या अपनी लोकेशन साझा करें।",
    "kn": "ಹವಾಮಾನ ತಿಳಿಯಲು ದಯವಿಟ್ಟು ಸ್ಥಳವನ್ನು ಆಯ್ಕೆಮಾಡಿ ಅಥವಾ ನಿಮ್ಮ ಸ್ಥಳವನ್ನು ಹಂಚಿಕೊಳ್ಳಿ.",
    "te": "వాతావరణం తెలుసుకోవడానికి దయచేసి ఒక స్థలాన్ని ఎంచుకోండి లేదా మీ లొకేషన్‌ను షేర్ చేయండి.",
}


def format_current_template(
    language: LanguageCode,
    location_name: str,
    temp: float | int | None,
    temp_unit: str,
    condition: str | None,
    humidity: float | int | None,
) -> str:
    if language == "hi":
        parts = [f"{location_name} में अभी तापमान {temp}{temp_unit}" if temp is not None else f"{location_name} का वर्तमान मौसम"]
        if humidity is not None:
            parts.append(f"नमी {humidity}%")
        return f"{', '.join(parts)} है। स्रोत: Open-Meteo।"
    if language == "kn":
        parts = [f"{location_name} ನಲ್ಲಿ ಪ್ರಸ್ತುತ ತಾಪಮಾನ {temp}{temp_unit}" if temp is not None else f"{location_name} ಪ್ರಸ್ತುತ ಹವಾಮಾನ"]
        if humidity is not None:
            parts.append(f"ಆರ್ದ್ರತೆ {humidity}%")
        return f"{', '.join(parts)} ಇದೆ. ಮೂಲ: Open-Meteo."
    if language == "te":
        parts = [f"{location_name} లో ప్రస్తుతం ఉష్ణోగ్రత {temp}{temp_unit}" if temp is not None else f"{location_name} ప్రస్తుత వాతావరణం"]
        if humidity is not None:
            parts.append(f"తేమ {humidity}%")
        return f"{', '.join(parts)} ఉంది. మూలం: Open-Meteo."

    details: list[str] = []
    if temp is not None:
        details.append(f"{temp} {temp_unit}")
    if condition:
        details.append(condition)
    if humidity is not None:
        details.append(f"{humidity}% relative humidity")
    return f"{location_name} is currently {', '.join(details)}. This is Open-Meteo model data."


def format_precipitation_template(
    language: LanguageCode,
    location_name: str,
    period_label: str,
    min_prob: float | int,
    max_prob: float | int,
    min_amt: float | int | None,
    max_amt: float | int | None,
) -> str:
    if language == "hi":
        msg = f"{location_name} में बारिश की संभावना {min_prob}% से {max_prob}% तक है"
        if min_amt is not None and max_amt is not None:
            msg += f" और बारिश {min_amt} से {max_amt} mm हो सकती है"
        return msg + "। स्रोत: Open-Meteo।"
    if language == "kn":
        msg = f"{location_name} ನಲ್ಲಿ ಮಳೆಯ ಸಾಧ್ಯತೆ {min_prob}% ರಿಂದ {max_prob}% ರಷ್ಟಿದೆ"
        if min_amt is not None and max_amt is not None:
            msg += f" ಮತ್ತು {min_amt} ರಿಂದ {max_amt} mm ಮಳೆ ನಿರೀಕ್ಷಿಸಲಾಗಿದೆ"
        return msg + ". ಮೂಲ: Open-Meteo."
    if language == "te":
        msg = f"{location_name} లో వర్షం పడే అవకాశం {min_prob}% నుండి {max_prob}% వరకు ఉంది"
        if min_amt is not None and max_amt is not None:
            msg += f" మరియు {min_amt} నుండి {max_amt} mm వర్షం ఉండవచ్చు"
        return msg + ". మూలం: Open-Meteo."

    detail = f"Open-Meteo's precipitation probability for {location_name} {period_label.lower()} ranges from {min_prob}% to {max_prob}%"
    if min_amt is not None and max_amt is not None:
        detail += f", with hourly precipitation values from {min_amt} to {max_amt} mm"
    return detail + ". This is a model forecast, not an official warning."


def format_daily_template(
    language: LanguageCode,
    location_name: str,
    day_count: int,
    first_day: str,
    last_day: str,
    min_low: float | int | None,
    max_high: float | int | None,
    unit: str,
    rain_days: int,
    condition: str | None = None,
) -> str:
    if day_count > 1:
        if language == "hi":
            return f"{location_name} ({first_day} से {last_day}) के {day_count} दिनों के पूर्वानुमान में तापमान {min_low}{unit} से {max_high}{unit} के बीच रहेगा और {rain_days} दिन बारिश की संभावना है। स्रोत: Open-Meteo।"
        if language == "kn":
            return f"{location_name} ({first_day} ರಿಂದ {last_day}) {day_count} ದಿನಗಳ ಮುನ್ಸೂಚನೆಯಲ್ಲಿ ತಾಪಮಾನ {min_low}{unit} ರಿಂದ {max_high}{unit} ವರೆಗೆ ಇರುತ್ತದೆ ಮತ್ತು {rain_days} ದಿನ ಮಳೆ ಸಾಧ್ಯತೆ ಇದೆ. ಮೂಲ: Open-Meteo."
        if language == "te":
            return f"{location_name} ({first_day} నుండి {last_day}) {day_count} రోజుల సూచనలో ఉష్ణోగ్రత {min_low}{unit} నుండి {max_high}{unit} వరకు ఉంటుంది మరియు {rain_days} రోజులు వర్షం పడే అవకాశం ఉంది. మూలం: Open-Meteo."

        summary_parts: list[str] = []
        if min_low is not None and max_high is not None:
            summary_parts.append(f"temperatures ranging from {min_low}{unit} to {max_high}{unit}")
        if rain_days > 0:
            summary_parts.append(f"precipitation expected on {rain_days} day(s)")
        detail = " with ".join(summary_parts) if summary_parts else "daily forecast data available"
        return f"For {location_name} ({first_day} to {last_day}), the {day_count}-day forecast shows {detail}. Source: Open-Meteo."

    if language == "hi":
        return f"{location_name} में {first_day} को अधिकतम तापमान {max_high}{unit} और न्यूनतम {min_low}{unit} रहने का अनुमान है। स्रोत: Open-Meteo।"
    if language == "kn":
        return f"{location_name} ನಲ್ಲಿ {first_day} ರಂದು ಗರಿಷ್ಠ {max_high}{unit} ಮತ್ತು ಕನಿಷ್ಠ {min_low}{unit} ತಾಪಮಾನ ಇರಲಿದೆ. ಮೂಲ: Open-Meteo."
    if language == "te":
        return f"{location_name} లో {first_day} న గరిష్ట ఉష్ణోగ్రత {max_high}{unit} మరియు కనిష్ట {min_low}{unit} ఉండవచ్చు. మూలం: Open-Meteo."

    parts: list[str] = []
    if max_high is not None and min_low is not None:
        parts.append(f"a high of {max_high}{unit} and a low of {min_low}{unit}")
    if condition:
        parts.append(condition)
    return f"For {location_name} on {first_day}, the forecast shows {' and '.join(parts)}. Source: Open-Meteo."
