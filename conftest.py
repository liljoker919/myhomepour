from pathlib import Path

import pytest

SAMPLE_CSV = Path(__file__).parent / "data" / "sample_inventory.csv"


@pytest.fixture
def sample_csv():
    return SAMPLE_CSV


@pytest.fixture
def household(db):
    from accounts.models import Household

    return Household.objects.create(name="Test House")


@pytest.fixture
def other_household(db):
    from accounts.models import Household

    return Household.objects.create(name="Other House")


@pytest.fixture
def user(db, household):
    from accounts.models import HouseholdMembership, User

    u = User.objects.create_user("owner", password="pw", is_staff=True)
    HouseholdMembership.objects.create(user=u, household=household, role="owner")
    return u


@pytest.fixture
def bourbon(db):
    from inventory.models import Category

    return Category.objects.get(slug="bourbon")


@pytest.fixture
def make_bottle(household, bourbon):
    from inventory.models import Bottle, Product

    def _make(name="Test Bourbon", hh=None, **kwargs):
        hh = hh or household
        product, _ = Product.objects.get_or_create(household=hh, name=name, category=bourbon)
        return Bottle.objects.create(household=hh, product=product, **kwargs)

    return _make
