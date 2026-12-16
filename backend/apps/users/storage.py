from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.files.storage import FileSystemStorage, default_storage
from django.utils.deconstruct import deconstructible


def identity_upload_path(instance, filename):
    return f"documents/{uuid4().hex}{Path(filename).suffix.lower()}"


@deconstructible
class IdentityStorage(FileSystemStorage):
    """Keep ID images outside the directory served at MEDIA_URL."""

    def __init__(self):
        super().__init__(file_permissions_mode=0o600, directory_permissions_mode=0o700)

    @property
    def base_location(self):
        public = Path(settings.MEDIA_ROOT)
        return public.with_name(public.name + "_private")

    def url(self, name):
        raise NotImplementedError("Identity images require the authenticated document API.")

    def _open(self, name, mode="rb"):
        try:
            return super()._open(name, mode)
        except FileNotFoundError:
            # Existing rows keep their old names. Prefer the private copy as
            # soon as operators move id_photos/ out of the public media root.
            if mode == "rb" and Path(name).parent == Path("id_photos"):
                return default_storage.open(name, mode)
            raise


identity_storage = IdentityStorage()
