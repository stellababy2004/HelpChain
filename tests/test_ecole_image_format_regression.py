from io import BytesIO

import pytest
from PIL import Image

from backend.helpchain_backend.src.services.organization_logo import (
    InvalidOrganizationLogo,
    normalize_organization_logo,
)
from backend.helpchain_backend.src.services.school_gallery_storage import sanitize_photo


def _tiff():
    output = BytesIO()
    Image.new("RGB", (16, 16), "red").save(output, format="TIFF")
    return output.getvalue()


def test_logo_rejects_tiff():
    with pytest.raises(InvalidOrganizationLogo):
        normalize_organization_logo(_tiff())


def test_gallery_rejects_tiff():
    with pytest.raises(ValueError):
        sanitize_photo(_tiff())
