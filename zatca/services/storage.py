
import os
from pathlib import Path
from django.conf import settings
def get_zatca_storage_root():
    default = (
        Path.home() / ".accounting_web_private"
        if os.name == "nt"
        else Path("/var/lib/accounting-web")
    )
    root = Path(
        os.environ.get("ZATCA_STORAGE_ROOT") or default
    ).expanduser().resolve()
    for public in (
        Path(settings.BASE_DIR).resolve(),
        Path(settings.MEDIA_ROOT).resolve(),
    ):
        if root.is_relative_to(public) or public.is_relative_to(root):
            raise ValueError("Unsafe ZATCA storage location.")
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    if os.name != "nt" and root.stat().st_mode & 0o077:
        raise PermissionError("Unsafe ZATCA storage permissions.")
    return str(root)
def validate_zatca_storage_root(value=None):
    root = get_zatca_storage_root()
    if value is not None and Path(value).resolve() != Path(root):
        raise ValueError("Invalid ZATCA storage root.")
    return root
