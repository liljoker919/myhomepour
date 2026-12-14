from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Custom user from day one. Data belongs to a Household, not to a User."""

    HOUSEHOLD_LOOKUP = "memberships__household"

    @property
    def households(self):
        return Household.objects.filter(memberships__user=self)

    def default_household(self):
        """The user's owned household if any, else their first one, else None."""
        membership = (
            self.memberships.select_related("household")
            .order_by(
                models.Case(models.When(role=HouseholdMembership.Role.OWNER, then=0), default=1),
                "id",
            )
            .first()
        )
        return membership.household if membership else None


class Household(models.Model):
    HOUSEHOLD_LOOKUP = "id"

    name = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class HouseholdMembership(models.Model):
    HOUSEHOLD_LOOKUP = "household"

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        MEMBER = "member", "Member"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    household = models.ForeignKey(Household, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["household__name", "user__username"]
        constraints = [
            models.UniqueConstraint(fields=["user", "household"], name="unique_membership"),
        ]

    def __str__(self):
        return f"{self.user} in {self.household} ({self.get_role_display()})"
