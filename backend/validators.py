"""
Shared validation utilities for SAMADHANX.

Provides strict, consistent backend validation for:
  1. Person names (English & all 8 supported Indian languages)
  2. Indian mobile numbers (10 digits starting with 6-9, optional +91)
  3. Email addresses (syntax normalization & strict structure checks; supports Gmail & all providers)
"""
import re
import unicodedata
from typing import Optional

# Allowed Unicode categories in a person's name:
#   L* = Letters (Latin, Devanagari, Telugu, Tamil, Kannada, Malayalam, Bengali, ...)
#   M* = Combining marks (Indic vowel signs / matras / viramas / nukta / anusvara)
_ALLOWED_CAT_PREFIXES = ("L", "M")

# Known obvious ASCII keyboard-mash sequences
_KEYBOARD_RUNS = (
    "qwerty",
    "asdfgh",
    "zxcvbn",
    "qazwsx",
    "poiuy",
    "lkjhg",
    "mnbvc",
    "abcdef",
)

# ASCII consonant regex (excludes y) to catch random consonant mashes like "bcdfg" or "jjjkghkg"
_ASCII_CONSONANT_RUN_RE = re.compile(r"[bcdfghjklmnpqrstvwxz]{5,}", re.IGNORECASE)

# Repeated short syllable/chunk pattern (e.g. "ababab", "asdfasdfasdf", "hahaha")
_REPEATED_CHUNK_RE = re.compile(r"(.{2,4})\1{2,}", re.IGNORECASE)

# Valid Indian mobile number (normalized 10-digit national format)
_INDIAN_MOBILE_RE = re.compile(r"^[6-9]\d{9}$")

# Strict email local/domain syntax (supports Gmail, Outlook, Yahoo, example.com, .gov, etc.)
_EMAIL_LOCAL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+$")
_EMAIL_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?$")
_EMAIL_TLD_RE = re.compile(r"^[A-Za-z]{2,24}$")


def normalize_name_spaces(raw: str) -> str:
    """Trim outer whitespace and collapse internal runs of spaces into one space."""
    return re.sub(r"\s+", " ", (raw or "").strip())


def _base_letters(text: str) -> list[str]:
    """Return lowercase base letter characters (category L*), skipping spaces/marks."""
    return [ch.lower() for ch in text if unicodedata.category(ch).startswith("L")]


def _has_triple_repeat_letter(text: str) -> bool:
    """
    Detect 3+ identical consecutive base letters (e.g. 'aaa', 'xxx', 'jjj', 'అఅఅ'),
    while allowing legitimate double letters such as 'Aarav', 'Mallika', or 'Deepak'.
    """
    run = 0
    prev = ""
    for ch in text:
        cat = unicodedata.category(ch)
        if cat == "Zs" or ch == " ":
            run = 0
            prev = ""
            continue
        if cat.startswith("M"):
            continue
        low = ch.lower()
        if low == prev:
            run += 1
            if run >= 3:
                return True
        else:
            prev = low
            run = 1
    return False


def validate_person_name(raw: Optional[str], *, allow_none: bool = False) -> Optional[str]:
    """
    Validate and normalize a person's full name.
    Raises ValueError with a clear, user-friendly message on invalid input.
    """
    if raw is None:
        if allow_none:
            return None
        raise ValueError("Please enter a valid name.")

    if not isinstance(raw, str):
        raise ValueError("Please enter a valid name.")

    cleaned = normalize_name_spaces(raw)
    if not cleaned:
        raise ValueError("Name cannot be empty or contain only spaces.")

    if len(cleaned) < 2:
        raise ValueError("Name must be at least 2 characters long.")

    if len(cleaned) > 150:
        raise ValueError("Name must be 150 characters or fewer.")

    for ch in cleaned:
        if ch == " ":
            continue
        if ch == ".":
            raise ValueError("Dots or full stops are not allowed in names. Please use letters and spaces only.")
        cat = unicodedata.category(ch)
        if cat.startswith("N"):
            raise ValueError("Numbers are not allowed in names. Please use letters and spaces only.")
        if not cat.startswith(_ALLOWED_CAT_PREFIXES):
            raise ValueError("Special characters are not allowed in names. Please use letters and spaces only.")

    letters = _base_letters(cleaned)
    if len(letters) < 2:
        raise ValueError("Please enter a valid name with at least 2 letters.")

    if len(set(letters)) == 1:
        raise ValueError("Please enter a valid name without accidental repeated letters.")

    if _has_triple_repeat_letter(cleaned):
        raise ValueError("Please avoid repeating the same letter three or more times in a row.")

    for token in cleaned.split(" "):
        low_tok = token.lower()
        if len(low_tok) >= 6 and _REPEATED_CHUNK_RE.search(low_tok):
            raise ValueError("Please enter a valid name without accidental repeated characters.")
        if low_tok.isascii():
            if any(run in low_tok for run in _KEYBOARD_RUNS):
                raise ValueError("Please enter a real, valid name.")
            if _ASCII_CONSONANT_RUN_RE.search(low_tok):
                raise ValueError("Please enter a valid name. This looks like accidental typing.")
            if len(low_tok) >= 4 and not re.search(r"[aeiouy]", low_tok):
                raise ValueError("Please enter a valid name. This looks like accidental typing.")

    return cleaned


def validate_indian_mobile(raw: Optional[str], *, allow_none: bool = False) -> Optional[str]:
    """
    Validate and normalize an Indian mobile number.
    - Strips surrounding whitespace, internal spaces, and hyphens.
    - Optionally accepts the '+91' country code prefix.
    - Rejects letters, invalid special characters, wrong country codes, and incomplete numbers.
    - Returns consistent 10-digit normalized format (e.g. '9876543210').
    """
    if raw is None:
        if allow_none:
            return None
        raise ValueError("Please enter a valid 10-digit Indian mobile number.")

    if not isinstance(raw, str):
        raise ValueError("Please enter a valid 10-digit Indian mobile number.")

    trimmed = raw.strip()
    if not trimmed:
        if allow_none:
            return None
        raise ValueError("Mobile number is required.")

    # Reject letters or unexpected symbols before removing spaces/hyphens
    if re.search(r"[^0-9+\s\-]", trimmed):
        raise ValueError("Mobile number must contain digits only (optional +91 country code, spaces, or hyphens).")

    compact = re.sub(r"[\s\-]+", "", trimmed)

    if compact.startswith("+"):
        if not compact.startswith("+91"):
            raise ValueError("Only the +91 Indian country code is supported. Enter a 10-digit Indian mobile number.")
        digits = compact[3:]
    elif "+" in compact:
        raise ValueError("Please enter a valid Indian mobile number (e.g. 9876543210 or +91 9876543210).")
    else:
        digits = compact

    if not digits.isdigit():
        raise ValueError("Mobile number must contain digits only.")

    if len(digits) < 10:
        raise ValueError("Mobile number is incomplete. Please enter a full 10-digit Indian mobile number.")
    if len(digits) > 10:
        raise ValueError("Mobile number is too long. Enter a 10-digit Indian mobile number (optional +91 prefix).")

    if not _INDIAN_MOBILE_RE.match(digits):
        raise ValueError("Please enter a valid Indian mobile number starting with 6, 7, 8, or 9.")

    return digits


def try_normalize_mobile_for_login(raw: str) -> Optional[str]:
    """Best-effort normalization for login identifier lookup; returns None if not a valid Indian mobile."""
    try:
        return validate_indian_mobile(raw, allow_none=False)
    except ValueError:
        return None


def validate_email_address(raw: Optional[str], *, allow_none: bool = False) -> Optional[str]:
    """
    Validate email syntax strictly and normalize surrounding whitespace and casing.
    Supports Gmail and all valid email providers without forcing Gmail.
    Note: Syntax validation does NOT guarantee inbox existence.
    """
    if raw is None:
        if allow_none:
            return None
        raise ValueError("Please enter a valid email address.")

    if not isinstance(raw, str):
        raise ValueError("Please enter a valid email address.")

    cleaned = raw.strip().lower()
    if not cleaned:
        if allow_none:
            return None
        raise ValueError("Email address is required.")

    if re.search(r"\s", cleaned):
        raise ValueError("Email address must not contain spaces.")

    if len(cleaned) > 255:
        raise ValueError("Email address must be 255 characters or fewer.")

    if cleaned.count("@") != 1:
        raise ValueError("Please enter a valid email address (must contain a single '@').")

    local, domain = cleaned.split("@", 1)
    if not local or not domain:
        raise ValueError("Please enter a valid email address with both a username and domain.")

    if len(local) > 64:
        raise ValueError("The username part of the email address is too long.")

    if local.startswith(".") or local.endswith(".") or ".." in local:
        raise ValueError("Please enter a valid email address (check dots in the username).")

    if not _EMAIL_LOCAL_RE.match(local):
        raise ValueError("Email username contains invalid characters.")

    if "." not in domain or ".." in domain or len(domain) > 253:
        raise ValueError("Please enter a valid email domain (for example, gmail.com or example.com).")

    labels = domain.split(".")
    if any(not _EMAIL_LABEL_RE.match(lbl) for lbl in labels):
        raise ValueError("Please enter a valid email domain.")

    if not _EMAIL_TLD_RE.match(labels[-1]):
        raise ValueError("Please enter a valid email domain extension (for example, .com or .in).")

    return cleaned


def validate_gmail_address(raw: Optional[str]) -> str:
    """
    Validate strict @gmail.com syntax for citizen registration & OTP delivery.
    NOTE: Format validation alone NEVER proves inbox ownership; real OTP/link
    verification is required to confirm the user controls this Gmail inbox.
    """
    if raw is None or not isinstance(raw, str):
        raise ValueError("Enter a valid Gmail address.")
    if re.search(r"\s", raw.strip()):
        raise ValueError("Enter a valid Gmail address.")
    cleaned = validate_email_address(raw, allow_none=False)
    local, domain = cleaned.split("@", 1)
    if domain != "gmail.com":
        raise ValueError("Enter a valid Gmail address ending with @gmail.com.")
    if len(local) < 3 or len(local) > 64:
        raise ValueError("Enter a valid Gmail address.")
    return cleaned
