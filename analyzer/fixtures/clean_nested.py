def format_status_badge(code: int, label: str) -> str:
    def normalize(text: str) -> str:
        cleaned = text.strip()
        return cleaned.upper() if cleaned else "UNKNOWN"

    tag = normalize(label)
    if code >= 500:
        return f"ERR-{code}:{tag}"
    if code >= 400:
        return f"WARN-{code}:{tag}"
    if code >= 200:
        return f"OK-{code}:{tag}"
    return f"INFO-{code}:{tag}"
