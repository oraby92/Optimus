"""What a job on the screen may never press or open, whatever the AI wants.

desktop_control asks the user before a click on "Delete", "Send" or "Buy". A job that
runs by itself has nobody to ask at each step, so here the same words are refused.
It goes by names: a button whose name says nothing about a price is not recognised.
A bare "Yes" or "OK" says nothing either, so there the text around it is judged.
"""

from __future__ import annotations

import ctypes
import re
from ctypes import wintypes
from typing import Any

import psutil

MONEY = re.compile(
    r"\bbuy\b|\brent(al|ing|ed)?\b|subscri|payment|checkout|purchase|upgrade\b|"
    r"go ad.free|\bjoin (prime|now)|\bfree\b.{0,20}\btrial|add to (cart|basket)|"
    r"more ways to watch|"  # Prime Video's list of prices
    r"\bdonat(e|ion)|place (a |your )?bid|\bbook now|start membership|"
    r"(get|go|try) premium|"
    r"[€£₹¥₺]|\$ ?\d|\b(usd|eur|gbp|cad|try|tl) ?\d|\d ?(usd|eur|gbp|cad|try|tl)\b|"
    # Turkish
    r"\böde(yin|yiniz)?\b|(şimdi|hemen) (al|öde)\b|\bbağış\b|teklif ver|"
    r"satın al|kirala|abone|ödeme|sepet|ücretsiz dene|deneme süresi|"
    r"daha fazla yolu|plana (geç|yükselt)|üyeliğ\w* başlat|prime.?a katıl",
    re.I,
)
# On top of desktop_control's own list of words that need a yes.
_NEVER = re.compile(
    r"\b(trash|recycle bin|clear (all|history|data)|unsubscribe|disable|disconnect|"
    r"hibernate|confirm|move to bin|don['’]?t save|discard|overwrite|"
    r"close account|sign[ -]?in|sign[ -]?up|log[ -]?in|create account|"
    r"continue with (google|apple|facebook|microsoft)|"
    r"(voice|video|audio|start|new) call|"
    # Turkish
    r"sil|silin|silme|silinsin|kaydetme|ilet|(görüntülü|sesli) ara|hesabı kapat|"
    r"oturum aç|giriş yap|kaydol|hesap oluştur|ile devam et|"
    r"kaldır|temizle|boşalt|çöp\w*|geri dönüşüm\w*|gönder|paylaş|"
    r"yayınla|yanıtla|sipariş\w*|kabul et|izin ver|onayla|devre dışı\w*|sıfırla|"
    r"oturumu kapat|çıkış yap|yeniden başlat)\b",
    re.I,
)
# At the start of a name only: "Fast forward" and "Call of Duty" are free.
_FIRST = re.compile(
    r"^(forward( (message|mail|e-?mail|to|as)\b.*)?$|call\b(?! (of|me)\b))", re.I
)
_AGREE = re.compile(r"^(yes|ok|okay|evet|tamam)\b", re.I)
# What such a yes may be about, in any form of the word.
_GRAVE = re.compile(
    r"\b(delet|remov|eras|overwrit|discard|uninstall|purchas|charge|permanent|unsaved)|"
    r"\blose\b|\bbe lost|(can['’]?t|cannot) be undone|are you sure|"
    r"\b(sil(in|me|ec|sin)|gönder|kaldır|sıfırla|öden|kaydedilme|kalıcı|emin mi)|"
    r"geri alınamaz",
    re.I,
)
_CALLS = re.compile(
    r"^(whatsapp\w*|telegram|signal|viber|skype|ms-teams|teams|zoom|discord|"
    r"phoneexperiencehost)$",
    re.I,
)
# A box whose label asks for something no job may read, fill in or remember.
SECRET = re.compile(
    r"passw|pass ?(code|phrase)|\bpin\b|\bcv[vc]|verification|one[- ]?time|\botp\b|2fa|"
    r"authenticat|(security|sms) (code|answer|question)|(credit|debit) ?card|card n|"
    r"\biban\b|\bssn\b|social security|api[ _-]?(key|token)|\btoken\b|secret|"
    r"(recovery|seed|backup) (phrase|key|code|word)|private key|"
    # Turkish
    r"şifre|sifre|parola|doğrulama|tek kullanımlık|"
    r"(güvenlik|onay|sms|kurtarma) (kod|soru|anahtar|kelime)|"
    r"kredi kart|kart n|\bt\.? ?c\.? ?(kimlik|no|$)|kimlik n",
    re.I,
)
# The boxes where Enter looks something up, and whose old text may be typed over.
_LOOKUP = re.compile(
    r"\bsearch|\bfind\b|\bfilter|\burl\b|go to|address bar|(web|site) address|"
    r"\bara(ma|yın)?\b|\bbul\b|filtre|adres çubuğu|(web|site) adresi",
    re.I,
)
_NO_LOOKUP = re.compile(
    r"e-?mail|e-?posta|deliver|shipping|billing|street|home address|message|comment|"
    r"reply|replace|teslimat|fatura|\bev adres|mesaj|yorum|yanıt|değiştir",
    re.I,
)
# Through these windows every rule here could be walked around: a command line, the
# file manager's address bar, the Start menu, system consoles, password managers.
_CLOSED = re.compile(
    r"^(windowsterminal|wt|powershell\w*|pwsh|cmd|conhost|openconsole|mintty|python\w*|"
    r"explorer|searchhost|startmenuexperiencehost|shellexperiencehost|consent|logonui|"
    r"credentialuibroker|regedit|mmc|taskmgr|control|mstsc|"
    r"wsl\w*|bash|ubuntu\w*|alacritty|wezterm\S*|putty\w*|kitty|hyper|tabby|"
    r"code( - insiders)?|vscodium|codium|cursor|windsurf|"
    r"1password|bitwarden|keepass\w*|lastpass|dashlane|proton ?pass|nordpass|enpass|"
    r"roboform|keeper\w*)$",
    re.I,
)
# No Delete, no Alt+F4, nothing that opens the Start menu or the Run box.
KEYS = re.compile(
    r"^(esc|enter|space|tab|up|down|left|right|pageup|pagedown|home|end|alt\+left|"
    r"ctrl\+[flt]|f5|f11)$",
    re.I,
)


def _plain(text: str) -> str:
    return " ".join(text.replace("İ", "i").split())  # re.I doesn't know İ is an i


def refuse(*names: str) -> str:
    """Why something with one of these names may not be pressed, else ""."""
    from ultron.server import desktop_control as d

    for name in map(_plain, names):
        if MONEY.search(name):
            return "it costs money"
        if any(r.search(name) for r in (d._RISKY, d._OUTBOUND, _NEVER, _FIRST)):
            return "only the user may press this"
    return ""


def unclear(*names: str) -> bool:
    """Does one of these names say nothing about what it does ("OK", "Ara")?"""
    return any(_AGREE.match(n) or n.casefold() == "ara" for n in map(_plain, names))


def refuse_here(names: list[str], exe: str, texts: list[str], others: list[str]) -> str:
    """The same for unclear names, by the program, the *texts* in its window and the
    *others*: its title and what else can be pressed."""
    for name in map(_plain, names):
        # Turkish "Ara" is Search in most apps and Call in a few.
        if name.casefold() == "ara" and _CALLS.match(exe):
            return "it could start a call"
        if _AGREE.match(name):
            if not any(len(t) > 12 for t in texts):  # a message, not a label
                return "nothing here says what it agrees to"
            if any(
                _GRAVE.search(t) or refuse(t) for t in map(_plain, [*texts, *others])
            ):
                return "only the user may agree to this"
    return ""


def lookup(name: str) -> bool:
    """Is a text box with this label a search or web address box?"""
    name = _plain(name)
    return bool(_LOOKUP.search(name)) and not _NO_LOOKUP.search(name)


def process(hwnd: int) -> str:
    """The program a window belongs to, without ".exe"; "" when it is gone."""
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name().lower().removesuffix(".exe")
    except psutil.Error:
        return ""


def closed(win: Any) -> bool:
    """Is this a window no job may work in? Also when it can't be told whose it is."""
    from ultron.server import desktop_control as d

    hwnd = win.NativeWindowHandle
    exe = process(hwnd)
    return not exe or bool(_CLOSED.match(exe)) or d._ours(hwnd)
