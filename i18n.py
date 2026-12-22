"""Windows display language and per-user UI preference. Never translate profile data."""
import ctypes
from pathlib import Path
import tempfile

PREFERENCE = Path.home() / ".agents" / "mcp-panel" / "language.txt"
CHOICES = ("system", "en", "ko")


def windows_language():
    """Use the user's display language, independent of region or keyboard layout."""
    try:
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):
        return "en"
    # PRIMARYLANGID occupies the low ten bits. LANG_KOREAN is 0x12.
    return "ko" if (lang_id & 0x3FF) == 0x12 else "en"


def preference():
    try:
        choice = PREFERENCE.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return "system"
    return choice if choice in CHOICES else "system"


def save_preference(choice):
    global LANGUAGE
    if choice not in CHOICES:
        raise ValueError("Unsupported language")
    PREFERENCE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=PREFERENCE.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(choice.encode("ascii"))
    try:
        tmp.replace(PREFERENCE)
        LANGUAGE = resolve(choice)
    finally:
        tmp.unlink(missing_ok=True)


def resolve(choice):
    return choice if choice in ("en", "ko") else windows_language()


LANGUAGE = resolve(preference())


def tr(message):
    """English source strings are the fallback. Format user data after translation."""
    if LANGUAGE == "ko":
        from translations import KOREAN
        return KOREAN.get(message, message)
    return message
