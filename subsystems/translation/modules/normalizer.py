import re


class Normalizer:

    # ==============================
    # کلمات اشتباه رایج
    # ==============================

    REPLACE_RULES = {

        # AI mistakes
        "هاکران": "هکرها",
        "هاکران‌ها": "هکرها",
        "هاکر ها": "هکرها",

        "مهاجمین": "مهاجمان",

        "می باشد": "است",
        "میباشد": "است",

        "می نماید": "می‌کند",
        "مینماید": "می‌کند",

        "خواهد نمود": "خواهد کرد",

        "را استفاده": "استفاده",

        "بررسی هدف": "اسکن هدف",

        "هدف را بررسی": "هدف را اسکن",

        "هدف را چک": "هدف را اسکن",

        "ترمینال را باز نمایید": "ترمینال را باز کنید",

        "امروز ما": "امروز",

        "اکسپلویت کردن": "بهره‌برداری",

        "اسکنینگ": "اسکن",

        "پویش": "اسکن",

        "سرویس را اجرا می‌کند": "سرویس روی این پورت در دسترس است",

        "اجرا می‌کند": "فعال است",

    }

    # ==============================
    # اصطلاحاتی که نباید فارسی شوند
    # ==============================

    PROTECTED_TERMS = {

        "نمپ": "Nmap",
        "انمپ": "Nmap",
        "ان مپ": "Nmap",

        "وایرشارک": "Wireshark",

        "برپ": "Burp",
        "برپ سوئیت": "Burp Suite",

        "متااسپلویت": "Metasploit",

        "پاورشل": "PowerShell",

        "سی ام دی": "CMD",

        "ترمینال": "Terminal",

        "اس اس اچ": "SSH",

        "اچ تی تی پی": "HTTP",

        "اچ تی تی پی اس": "HTTPS",

        "اف تی پی": "FTP",

        "دی ان اس": "DNS",

        "تی سی پی": "TCP",

        "یو دی پی": "UDP"

    }

    @staticmethod
    def normalize_spaces(text):

        text = re.sub(r"[ ]{2,}", " ", text)

        text = re.sub(r"\n{3,}", "\n\n", text)

        return text.strip()

    @staticmethod
    def apply_rules(text):

        for old, new in Normalizer.REPLACE_RULES.items():

            text = text.replace(old, new)

        return text

    @staticmethod
    def restore_terms(text):

        for old, new in Normalizer.PROTECTED_TERMS.items():

            text = text.replace(old, new)

        return text

    @staticmethod
    def normalize(text):

        text = Normalizer.apply_rules(text)

        text = Normalizer.restore_terms(text)

        text = Normalizer.normalize_spaces(text)

        return text