from anylabeling import app_info
from anylabeling.app import build_startup_banner


def test_application_display_name_is_x_anysuite():
    assert app_info.__appname__ == "X-AnySuite"


def test_startup_banner_keeps_original_links():
    banner = build_startup_banner(lambda text, *_args, **_kwargs: text)

    assert "X-AnySuite" in banner
    assert "https://xanylabeling.com" in banner
    assert "https://github.com/CVHub520/X-AnyLabeling" in banner
