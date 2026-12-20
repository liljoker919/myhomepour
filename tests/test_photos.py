"""#11 bottle photos: processing, upload/replace/remove, list thumbnails, admin."""

import io
import re
from datetime import date

import pytest
from django.contrib import admin
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.forms.models import model_to_dict
from django.test import RequestFactory
from django.urls import reverse
from PIL import Image

from inventory import photos
from inventory.admin import BottleAdmin
from inventory.models import Bottle

pytestmark = pytest.mark.django_db

ORIENTATION = 0x0112
GPS_IFD = 0x8825


def image_bytes(fmt="JPEG", size=(400, 300), color=(200, 30, 30), mode="RGB", exif=None):
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    kwargs = {"exif": exif} if exif is not None else {}
    img.save(buf, fmt, **kwargs)
    return buf.getvalue()


def phone_jpeg():
    """A 400x300 JPEG that a phone says to rotate 90° (portrait), with a GPS position."""
    exif = Image.Exif()
    exif[ORIENTATION] = 6
    gps = exif.get_ifd(GPS_IFD)
    gps[1] = "N"
    gps[2] = (35.0, 46.0, 1.0)
    data = image_bytes(exif=exif)
    with Image.open(io.BytesIO(data)) as check:  # the fixture really carries GPS
        assert check.getexif().get_ifd(GPS_IFD)
    return data


def upload(data, name="IMG_1234.jpg", content_type="image/jpeg"):
    return SimpleUploadedFile(name, data, content_type=content_type)


def opened(content):
    content.seek(0)
    return Image.open(io.BytesIO(content.read()))


# --------------------------------------------------------------------- processing


def test_phone_photo_is_rotated_and_stripped():
    result = photos.process_photo(upload(phone_jpeg()))
    full = opened(result.full)
    assert full.format == "JPEG" and full.size == (300, 400)  # upright portrait
    exif = full.getexif()
    assert not exif.get_ifd(GPS_IFD) and ORIENTATION not in exif


def test_large_photo_capped_and_thumb_sized():
    result = photos.process_photo(upload(image_bytes(size=(4000, 3000))))
    assert opened(result.full).size == (2000, 1500)
    assert opened(result.thumb).size == photos.THUMB_SIZE


def test_small_photo_not_upscaled():
    assert opened(photos.process_photo(upload(image_bytes(size=(120, 90)))).full).size == (120, 90)


def test_transparent_png_becomes_white_jpeg():
    data = image_bytes("PNG", mode="RGBA", color=(0, 0, 0, 0))
    full = opened(photos.process_photo(upload(data, "x.png", "image/png")).full)
    assert full.mode == "RGB" and full.getpixel((5, 5)) == (255, 255, 255)


def test_webp_accepted():
    data = image_bytes("WEBP")
    assert opened(photos.process_photo(upload(data, "x.webp", "image/webp")).full).format == "JPEG"


def test_random_names_not_the_upload_name():
    a = photos.process_photo(upload(image_bytes()))
    b = photos.process_photo(upload(image_bytes()))
    assert re.fullmatch(r"[0-9a-f]{32}\.jpg", a.full.name)
    assert a.thumb.name == a.full.name.replace(".jpg", "-thumb.jpg")
    assert a.full.name != b.full.name


@pytest.mark.parametrize(
    "data",
    [b"not an image at all", image_bytes()[:200], image_bytes("GIF"), image_bytes("BMP")],
    ids=["text", "truncated", "gif", "bmp"],
)
def test_unreadable_or_unsupported_rejected(data):
    with pytest.raises(photos.PhotoError, match="isn't a photo we can read"):
        photos.process_photo(upload(data))


def test_too_big_rejected(monkeypatch):
    monkeypatch.setattr(photos, "MAX_UPLOAD_BYTES", 100)
    with pytest.raises(photos.PhotoError, match="up to 20 MB"):
        photos.process_photo(upload(image_bytes()))


# --------------------------------------------------------------------- form + views


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def bottle(make_bottle):
    return make_bottle("Lakeside", status="open", remaining_ml=500, opened_on=date(2026, 1, 1))


def edit(c, bottle, **extra):
    data = {
        "product_mode": "existing",
        "product": bottle.product_id,
        "size_ml": bottle.size_ml,
        "status": bottle.status,
        "opened_on": bottle.opened_on.isoformat() if bottle.opened_on else "",
        "pick-is_pick": "",
        **extra,
    }
    return c.post(reverse("bottle_edit", args=[bottle.pk]), data)


def test_form_is_multipart_and_offers_camera(c, bottle):
    page = c.get(reverse("bottle_edit", args=[bottle.pk])).content.decode()
    assert 'enctype="multipart/form-data"' in page
    assert 'type="file" name="photo" accept="image/*"' in page
    assert "Location data is removed." in page


def test_add_bottle_with_photo(c, household, bourbon):
    from inventory.models import Product

    product = Product.objects.create(household=household, name="Cedar Ridge", category=bourbon)
    resp = c.post(
        reverse("bottle_add"),
        {
            "product_mode": "existing",
            "product": product.pk,
            "size_ml": "750",
            "status": "sealed",
            "pick-is_pick": "",
            "photo": upload(phone_jpeg()),
        },
    )
    assert resp.status_code == 302
    b = Bottle.objects.get()
    assert re.fullmatch(rf"bottles/{household.pk}/[0-9a-f]{{32}}\.jpg", b.photo.name)
    assert b.photo_thumb.name.endswith("-thumb.jpg") and "IMG_1234" not in b.photo.name
    with default_storage.open(b.photo.name) as f:
        assert Image.open(f).size == (300, 400)


def test_replace_photo_deletes_old_files(c, bottle, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        edit(c, bottle, photo=upload(image_bytes()))
    bottle.refresh_from_db()
    old = [bottle.photo.name, bottle.photo_thumb.name]
    assert all(default_storage.exists(n) for n in old)
    with django_capture_on_commit_callbacks(execute=True):
        assert edit(c, bottle, photo=upload(image_bytes(color=(0, 0, 255)))).status_code == 302
    bottle.refresh_from_db()
    assert bottle.photo.name not in old
    assert not any(default_storage.exists(n) for n in old)
    assert default_storage.exists(bottle.photo.name)


def test_remove_photo(c, bottle, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        edit(c, bottle, photo=upload(image_bytes()))
    bottle.refresh_from_db()
    old = [bottle.photo.name, bottle.photo_thumb.name]
    page = c.get(reverse("bottle_edit", args=[bottle.pk])).content.decode()
    assert "Remove photo" in page and bottle.photo_thumb.url in page
    with django_capture_on_commit_callbacks(execute=True):
        edit(c, bottle, **{"photo-clear": "on"})
    bottle.refresh_from_db()
    assert not bottle.photo and not bottle.photo_thumb
    assert not any(default_storage.exists(n) for n in old)


def test_edit_without_photo_keeps_it(c, bottle, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        edit(c, bottle, photo=upload(image_bytes()))
    bottle.refresh_from_db()
    name = bottle.photo.name
    with django_capture_on_commit_callbacks(execute=True):
        edit(c, bottle, notes="tasty")
    bottle.refresh_from_db()
    assert bottle.photo.name == name and default_storage.exists(name)


def test_bad_upload_shows_error_and_saves_nothing(c, bottle):
    resp = edit(c, bottle, photo=upload(b"plain text", "notes.txt", "text/plain"), notes="x")
    assert resp.status_code == 200
    assert "That file isn&#x27;t a photo we can read." in resp.content.decode()
    bottle.refresh_from_db()
    assert not bottle.photo and bottle.notes == ""


def test_reupload_hint_when_other_field_fails(c, bottle):
    resp = edit(c, bottle, photo=upload(image_bytes()), size_ml="10")
    page = resp.content.decode()
    assert "Choose the photo again" in page
    bottle.refresh_from_db()
    assert not bottle.photo


def test_list_shows_thumbnail_only_with_photo(c, bottle, make_bottle):
    make_bottle("No Photo Bottle")
    edit(c, bottle, photo=upload(image_bytes()))
    bottle.refresh_from_db()
    page = c.get(reverse("bottle_list")).content.decode()
    assert f'<img class="thumb" src="{bottle.photo_thumb.url}"' in page
    assert page.count('class="thumb"') == 1


def test_detail_shows_full_size(c, bottle):
    edit(c, bottle, photo=upload(image_bytes()))
    bottle.refresh_from_db()
    page = c.get(reverse("bottle_detail", args=[bottle.pk])).content.decode()
    assert f'<a href="{bottle.photo.url}"><img src="{bottle.photo.url}"' in page


def test_thumb_url_falls_back_to_photo(bottle):
    bottle.photo = upload(image_bytes(), "legacy.jpg")
    bottle.save()
    assert not bottle.photo_thumb and bottle.thumb_url == bottle.photo.url
    assert re.fullmatch(rf"bottles/{bottle.household_id}/[0-9a-f]{{32}}\.jpg", bottle.photo.name)


def test_cannot_add_photo_to_other_households_bottle(c, user, make_bottle, other_household):
    theirs = make_bottle("Theirs", hh=other_household)
    resp = edit(c, theirs, photo=upload(image_bytes()))
    assert resp.status_code == 404
    theirs.refresh_from_db()
    assert not theirs.photo


# --------------------------------------------------------------------- photo serving (#14)


def test_photo_served_to_household_member(c, bottle):
    edit(c, bottle, photo=upload(image_bytes()))
    bottle.refresh_from_db()
    resp = c.get(bottle.photo.url)
    assert resp.status_code == 200
    assert resp["Content-Type"] == "image/jpeg"


def test_photo_404_for_other_household(c, make_bottle, other_household):
    theirs = make_bottle("Theirs", hh=other_household)
    theirs.photo = upload(image_bytes())
    theirs.save()
    assert c.get(theirs.photo.url).status_code == 404


def test_photo_requires_login(client, bottle):
    bottle.photo = upload(image_bytes())
    bottle.save()
    resp = client.get(bottle.photo.url)
    assert resp.status_code == 302 and "/accounts/login/" in resp.url


def test_photo_404_for_missing_file(c, bottle):
    missing_url = reverse("bottle_photo", kwargs={"path": f"bottles/{bottle.household_id}/x.jpg"})
    assert c.get(missing_url).status_code == 404


# --------------------------------------------------------------------- admin


def test_admin_upload_is_processed(bottle, user, django_capture_on_commit_callbacks):
    user.is_superuser = True
    user.save()
    request = RequestFactory().post("/")
    request.user = user
    model_admin = BottleAdmin(Bottle, admin.site)
    form_class = model_admin.get_form(request, obj=bottle, change=True)
    data = {k: v for k, v in model_to_dict(bottle).items() if v is not None and k != "photo"}
    form = form_class(data, {"photo": upload(phone_jpeg())}, instance=bottle)
    assert form.is_valid(), form.errors
    obj = form.save(commit=False)
    with django_capture_on_commit_callbacks(execute=True):
        model_admin.save_model(request, obj, form, change=True)
    bottle.refresh_from_db()
    assert bottle.photo_thumb and bottle.photo.name.startswith(f"bottles/{bottle.household_id}/")
    with default_storage.open(bottle.photo.name) as f:
        img = Image.open(f)
        assert img.size == (300, 400) and not img.getexif().get_ifd(GPS_IFD)
