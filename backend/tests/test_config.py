from app.core.config import BACKEND_DIR, get_settings


def test_settings_point_at_project_folders():
    settings = get_settings()
    assert (settings.data_dir / "summary.json").exists()
    assert settings.storage_dir == BACKEND_DIR / "storage"
    assert settings.ownership_max_depth == 3
