import re
from urllib.parse import urlsplit

from .errors import ValidationError

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")
_OWNER_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,39}(?<!-)$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_SHORT_ID_RE = re.compile(r"^[0-9a-f-]{4,36}$")


def _clean_text(value: str | None, field: str, max_length: int, *, required: bool,
                allow_newlines: bool = False) -> str | None:
    if value is None:
        if required:
            raise ValidationError(f"{field} is required.")
        return None

    text = str(value).strip()
    if not text:
        if required:
            raise ValidationError(f"{field} is required.")
        return None

    if len(text) > max_length:
        raise ValidationError(f"{field} must be at most {max_length} characters.")

    if _CONTROL_RE.search(text):
        raise ValidationError(f"{field} contains control characters.")
    if not allow_newlines and ("\n" in text or "\r" in text or "\t" in text):
        raise ValidationError(f"{field} must be a single line.")

    return text


def validate_name(value: str | None) -> str:
    text = _clean_text(value, "Server name", 120, required=True)
    assert text is not None
    return " ".join(text.split())


def validate_description(value: str | None) -> str | None:
    return _clean_text(
        value,
        "Description",
        1000,
        required=False,
        allow_newlines=True,
    )


def validate_reason(value: str | None) -> str | None:
    return _clean_text(
        value,
        "Reason",
        500,
        required=False,
        allow_newlines=False,
    )


def normalize_repository_url(value: str | None) -> str:
    text = _clean_text(
        value,
        "Repository URL",
        300,
        required=True,
    )
    assert text is not None

    if "/" in text and "://" not in text:
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", text):
            raise ValidationError(
                "Repository must be a GitHub owner/repo or "
                "https://github.com/owner/repo URL."
            )
        text = "https://github.com/" + text

    if text.endswith(".git"):
        text = text[:-4]

    try:
        parsed = urlsplit(text)
    except ValueError as exc:
        raise ValidationError("Repository URL is not valid.") from exc

    if parsed.scheme.lower() != "https":
        raise ValidationError("Repository URL must use https.")
    if parsed.netloc.lower() != "github.com":
        raise ValidationError("Only GitHub repository URLs are supported.")
    if parsed.username or parsed.password:
        raise ValidationError("Repository URL must not contain credentials.")
    if parsed.query or parsed.fragment:
        raise ValidationError("Repository URL must not contain a query or fragment.")

    path = parsed.path.strip("/")
    if "%" in path:
        raise ValidationError("Repository URL must not contain encoded path data.")

    parts = path.split("/")
    if len(parts) != 2:
        raise ValidationError("Repository URL must be https://github.com/owner/repo.")

    owner, repo = parts
    if not _OWNER_RE.fullmatch(owner):
        raise ValidationError("GitHub owner name is not valid.")
    if not _REPO_RE.fullmatch(repo) or repo in (".", ".."):
        raise ValidationError("GitHub repository name is not valid.")

    return f"https://github.com/{owner}/{repo}"


def validate_server_id_prefix(value: str) -> str:
    if value is None:
        raise ValidationError("Server ID is required.")
    prefix = str(value).strip().lower()
    if not _SHORT_ID_RE.fullmatch(prefix):
        raise ValidationError(
            "Server ID must be a full UUID or a unique prefix of at least 4 "
            "hexadecimal characters."
        )
    return prefix
