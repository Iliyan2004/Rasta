"""A rough Urdu -> Latin transliteration, for names the map has in Urdu only."""
import re

UR = re.compile(r"[\u0600-\u06ff]")
TR = {"ا": "a", "آ": "aa", "ب": "b", "پ": "p", "ت": "t", "ٹ": "t", "ث": "s", "ج": "j", "چ": "ch", "ح": "h", "خ": "kh",
      "د": "d", "ڈ": "d", "ذ": "z", "ر": "r", "ڑ": "r", "ز": "z", "ژ": "zh", "س": "s", "ش": "sh", "ص": "s", "ض": "z",
      "ط": "t", "ظ": "z", "ع": "a", "غ": "gh", "ف": "f", "ق": "q", "ک": "k", "ك": "k", "گ": "g", "ل": "l", "م": "m",
      "ن": "n", "ں": "n", "و": "o", "ہ": "h", "ھ": "h", "ة": "a", "ء": "", "ی": "i", "ي": "i", "ئ": "i", "ے": "e",
      "ۓ": "e", "ٔ": "", "َ": "a", "ِ": "i", "ُ": "u", "ّ": "", "ْ": "", "۰": "0", "۱": "1", "۲": "2", "۳": "3",
      "۴": "4", "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9"}
WORDS = {"روڈ": "Road", "سڑک": "Road", "شاہراہ": "Highway", "چوک": "Chowk", "گلی": "Street", "اسٹریٹ": "Street",
         "سٹریٹ": "Street", "ایونیو": "Avenue", "بازار": "Bazaar", "مارگلہ": "Margalla", "جناح": "Jinnah", "خیابان": "Khayaban",
         "فیصل": "Faisal", "مسجد": "Masjid", "میجر": "Major", "سعد": "Saad", "بن": "Bin", "وقاص": "Waqas", "انڈر": "Under", "پاس": "Pass",
         "چاندنی": "Chandni", "کشمیر": "Kashmir", "بائیسکل": "Bicycle", "فراش": "Farash", "راجگان": "Rajgan", "اللہ": "Allah", "دتہ": "Ditta", "مکی": "Makki",
         "راول": "Rawal", "حاجی": "Haji", "فیروز": "Feroz", "کھوکھر": "Khokhar", "عمر": "Umar", "فاروق": "Farooq", "احمد": "Ahmed", "فراز": "Faraz", "نمبر2": "No. 2"}


def translit(s):
    out = []
    for w in s.split():
        if w in WORDS: out.append(WORDS[w]); continue
        t = "".join(TR.get(c, c) for c in w)
        out.append(t[:1].upper() + t[1:])
    return " ".join(out)
