"""Страны: название, номер скорой, часовой пояс. Номера сверены 28.12.2026; спорные страны не включены, там говорим «местный номер»."""
import re
# код: по-русски, по-английски, скорая, пояс, несколько ли поясов
C = {
    "ru": ("🇷🇺 Россия", "Russia", "103 или 112", "Europe/Moscow", 0), "th": ("🇹🇭 Таиланд", "Thailand", "1669", "Asia/Bangkok", 0), "tr": ("🇹🇷 Турция", "Turkey", "112", "Europe/Istanbul", 0),
    "ae": ("🇦🇪 ОАЭ", "UAE", "998", "Asia/Dubai", 0), "vn": ("🇻🇳 Вьетнам", "Vietnam", "115", "Asia/Ho_Chi_Minh", 0), "id": ("🇮🇩 Индонезия", "Indonesia", "119", "Asia/Makassar", 1),
    "kz": ("🇰🇿 Казахстан", "Kazakhstan", "103", "Asia/Almaty", 0), "ge": ("🇬🇪 Грузия", "Georgia", "112", "Asia/Tbilisi", 0), "rs": ("🇷🇸 Сербия", "Serbia", "194", "Europe/Belgrade", 0),
    "de": ("🇩🇪 Германия", "Germany", "112", "Europe/Berlin", 0), "es": ("🇪🇸 Испания", "Spain", "112", "Europe/Madrid", 0), "us": ("🇺🇸 США", "USA", "911", "America/New_York", 1),
    "gb": ("🇬🇧 Британия", "United Kingdom", "999", "Europe/London", 0), "br": ("🇧🇷 Бразилия", "Brazil", "192", "America/Sao_Paulo", 1), "in": ("🇮🇳 Индия", "India", "108", "Asia/Kolkata", 0),
    "by": ("🇧🇾 Беларусь", "Belarus", "103", "Europe/Minsk", 0), "am": ("🇦🇲 Армения", "Armenia", "103", "Asia/Yerevan", 0), "uz": ("🇺🇿 Узбекистан", "Uzbekistan", "103", "Asia/Tashkent", 0), "kg": ("🇰🇬 Киргизия", "Kyrgyzstan", "112", "Asia/Bishkek", 0),
    "il": ("🇮🇱 Израиль", "Israel", "101", "Asia/Jerusalem", 0), "eg": ("🇪🇬 Египет", "Egypt", "123", "Africa/Cairo", 0), "cy": ("🇨🇾 Кипр", "Cyprus", "112", "Asia/Nicosia", 0), "me": ("🇲🇪 Черногория", "Montenegro", "124", "Europe/Podgorica", 0),
    "it": ("🇮🇹 Италия", "Italy", "112", "Europe/Rome", 0), "fr": ("🇫🇷 Франция", "France", "112", "Europe/Paris", 0), "pt": ("🇵🇹 Португалия", "Portugal", "112", "Europe/Lisbon", 0), "gr": ("🇬🇷 Греция", "Greece", "112", "Europe/Athens", 0), "pl": ("🇵🇱 Польша", "Poland", "112", "Europe/Warsaw", 0),
    "cn": ("🇨🇳 Китай", "China", "120", "Asia/Shanghai", 0), "jp": ("🇯🇵 Япония", "Japan", "119", "Asia/Tokyo", 0), "kr": ("🇰🇷 Южная Корея", "South Korea", "119", "Asia/Seoul", 0), "my": ("🇲🇾 Малайзия", "Malaysia", "999", "Asia/Kuala_Lumpur", 0),
    "sg": ("🇸🇬 Сингапур", "Singapore", "995", "Asia/Singapore", 0), "ph": ("🇵🇭 Филиппины", "Philippines", "911", "Asia/Manila", 0), "ca": ("🇨🇦 Канада", "Canada", "911", "America/Toronto", 1), "mx": ("🇲🇽 Мексика", "Mexico", "911", "America/Mexico_City", 1),
    "ar": ("🇦🇷 Аргентина", "Argentina", "107", "America/Argentina/Buenos_Aires", 0), "au": ("🇦🇺 Австралия", "Australia", "000", "Australia/Sydney", 1)}
TOP = 15
def name(c, en=False, flag=False):
    if not c: return ""
    if c not in C: return c.lstrip("*")
    n = C[c][0] if flag or not en else C[c][1]
    return (n.split(" ", 1)[0] + " " + C[c][1] if en else n) if flag else C[c][1] if en else n.split(" ", 1)[1]
def number(c): return C[c][2] if c in C else ""
def valid(c): return c in C or c == "" or bool(re.fullmatch(r"\*[A-Za-zА-Яа-яЁё '\-]{2,40}", c or ""))
def find(text):
    """Название, которое человек написал сам -> код или '*Норвегия'."""
    t = re.sub(r"[^A-Za-zА-Яа-яЁё '\-]", "", str(text or "")).strip()[:40]; low = t.lower().replace("ё", "е")
    alias = {"тайланд": "th", "тай": "th", "эмираты": "ae", "дубай": "ae", "америка": "us", "сша": "us", "usa": "us", "united states": "us", "america": "us", "англия": "gb", "великобритания": "gb", "uk": "gb", "england": "gb", "корея": "kr", "korea": "kr", "казакстан": "kz", "белоруссия": "by", "кыргызстан": "kg", "uae": "ae", "dubai": "ae", "бали": "id", "bali": "id", "пхукет": "th", "phuket": "th"}
    if low in alias: return alias[low]
    return next((c for c, v in C.items() if low in (v[0].split(" ", 1)[1].lower().replace("ё", "е"), v[1].lower())), "*" + t if len(t) > 1 else "")
