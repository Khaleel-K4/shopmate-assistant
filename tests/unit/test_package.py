def test_package_is_importable() -> None:
    """Proves the src layout, the installed package and pytest are wired together."""
    import shopmate

    assert shopmate.__name__ == "shopmate"
