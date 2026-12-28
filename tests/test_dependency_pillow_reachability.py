"""Regression coverage for Pillow CVE-2026-137940."""

from io import BytesIO

import pytest
import qrcode
from PIL import Image, ImageMath

from backend.helpchain_backend.src.services.organization_logo import (
    normalize_organization_logo,
)


@pytest.fixture
def guard_imagemath(monkeypatch):
    original = ImageMath._Operand.apply
    calls = []

    def guarded(self, op, *args, **kwargs):
        if op in ("div", "mod"):
            calls.append(op)
            raise AssertionError("ImageMath div/mod reached")
        return original(self, op, *args, **kwargs)

    monkeypatch.setattr(ImageMath._Operand, "apply", guarded)
    yield
    assert not calls


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_logo_without_imagemath_divmod(guard_imagemath, fmt):
    source = BytesIO()
    Image.new("RGB", (60, 30), "red").save(source, format=fmt)
    result = normalize_organization_logo(source.getvalue())

    with Image.open(BytesIO(result)) as image:
        assert image.format == "PNG"
        assert image.size == (256, 256)


def test_qr_without_imagemath_divmod(guard_imagemath):
    output = BytesIO()
    qrcode.make("https://example.org").save(output, format="PNG")
    assert output.getvalue().startswith(b"\x89PNG\r\n\x1a\n")
