"""Bottle photo storage (#14): photos are household data, so they're never served
from a public MEDIA_URL path. The file itself still lives under MEDIA_ROOT like any
other upload; only `.url()` changes, to point at the authenticated `bottle_photo`
view instead of a static path."""

from django.core.files.storage import FileSystemStorage
from django.urls import reverse


class HouseholdPhotoStorage(FileSystemStorage):
    def url(self, name):
        return reverse("bottle_photo", kwargs={"path": name})
