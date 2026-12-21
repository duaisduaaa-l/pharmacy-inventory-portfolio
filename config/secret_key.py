"""SECRET_KEY rules for a real server. The key signs the login sessions and protects the password-reset codes, so a short,
repeating or placeholder key (for example the dummy one in .env.example) lets anyone forge them."""
from .setup_problem import SetupProblem

MIN_LENGTH = 50
MIN_DIFFERENT_CHARACTERS = 10
PLACEHOLDER_WORDS = ("change-me", "changeme", "replace-me", "your-secret", "insecure", "placeholder", "dummy", "example", "put-a-")
HOW_TO_MAKE_ONE = (
    "Make a new key with this command and put it in the .env file as SECRET_KEY=<the new key>:\n"
    '    python -c "import secrets; print(secrets.token_urlsafe(50))"\n'
    "Use a different key on every server, and never share it or commit it."
)


class SecretKeyProblem(SetupProblem):
    pass


def weak_secret_key_reason(key):
    """Why `key` is not good enough for a real server, or None when it is. The key itself is never put in the message."""
    key = key or ""
    lowered = key.lower()
    if len(key) < MIN_LENGTH:
        return f"it is only {len(key)} characters long (at least {MIN_LENGTH} are needed)"
    if len(set(key)) < MIN_DIFFERENT_CHARACTERS:
        return f"it uses only {len(set(key))} different characters (at least {MIN_DIFFERENT_CHARACTERS} are needed)"
    if any(word in lowered for word in PLACEHOLDER_WORDS):
        return "it looks like a placeholder from an example file"
    return None


def check_secret_key(key):
    """Stop the app when the key is too weak. Called by settings when DEBUG is off."""
    reason = weak_secret_key_reason(key)
    if reason:
        raise SecretKeyProblem(f"SECRET_KEY is too weak for a real server: {reason}.\n{HOW_TO_MAKE_ONE}")
