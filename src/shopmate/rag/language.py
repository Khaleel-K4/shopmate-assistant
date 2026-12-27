"""Tiny language helper shared by the RAG steps."""


def is_arabic(text: str) -> bool:
    """True if the text has at least as many Arabic letters as Latin ones.

    Counting letters (not checking for "any Arabic character") handles mixed text
    like "هل يوجد iPhone 16؟" correctly as Arabic.
    """
    arabic = sum(1 for char in text if "؀" <= char <= "ۿ")
    latin = sum(1 for char in text if char.isascii() and char.isalpha())
    return arabic > 0 and arabic >= latin
