from time import time
from typing import ClassVar

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.signals import user_logged_in
from django.db import models
from django.dispatch import receiver

from .roles import Role


class UserManager(BaseUserManager):

    @classmethod
    def normalize_email(cls, email):
        return (email or "").strip().lower()

    def get_by_natural_key(self, email):
        return self.get(email=self.normalize_email(email))

    async def aget_by_natural_key(self, email):
        return await self.aget(email=self.normalize_email(email))

    def _create_user(self, email, password, **fields):
        if not password:
            raise ValueError("A password is required.")

        user = self.model(
            email=self.normalize_email(email),
            **fields
        )

        validate_password(password, user)
        user.set_password(password)
        user.full_clean()
        user.save(using=self._db)

        return user

    def create_user(self, email, password=None, **fields):
        if fields.get("is_staff") or fields.get("is_superuser"):
            raise ValueError(
                "A regular account cannot have admin privileges."
            )

        return self._create_user(email, password, **fields)

    def create_superuser(self, email, password=None, **fields):
        fields.setdefault("is_staff", True)
        fields.setdefault("is_superuser", True)

        if fields["is_staff"] is not True or fields["is_superuser"] is not True:
            raise ValueError(
                "A superuser must have both admin flags enabled."
            )

        return self._create_user(email, password, **fields)


class User(AbstractUser):
    username = None
    access_version = models.PositiveBigIntegerField(
        default=0
    )
    email = models.EmailField(unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list] = []

    objects = UserManager()

    def save(self, *args, **kwargs):
        self.email = UserManager.normalize_email(self.email)
        super().save(*args, **kwargs)


class RoleChangeRequest(models.Model):

    class Action(models.TextChoices):

        GRANT = "grant", "Grant"
        REVOKE = "revoke", "Revoke"
        DISABLE = "disable", "Disable account"
        ENABLE = "enable", "Enable account"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    target = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="role_changes"
    )

    requester = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="requested_changes"
    )

    reviewer = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="reviewed_changes",
        null=True,
        blank=True,
    )

    role = models.CharField(
        max_length=40,
        choices=Role.choices
    )

    action = models.CharField(
        max_length=7,
        choices=Action.choices
    )

    reason = models.CharField(max_length=300)

    status = models.CharField(
        max_length=8,
        choices=Status.choices,
        default=Status.PENDING
    )

    requested_at = models.DateTimeField(auto_now_add=True)

    reviewed_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=["target", "role"],
                condition=models.Q(status="pending"),
                name="one_pending_change_per_role",
            ),

            models.CheckConstraint(
                condition=(
                    ~models.Q(target=models.F("requester"))
                    & ~models.Q(reviewer=models.F("requester"))
                    & ~models.Q(reviewer=models.F("target"))
                ),
                name="independent_role_change_users",
            ),

            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="pending",
                        reviewer=None,
                        reviewed_at=None
                    )
                    | models.Q(
                        status__in=["approved", "rejected"],
                        reviewer__isnull=False,
                        reviewed_at__isnull=False,
                    )
                ),
                name="valid_role_review_state",
            ),
        ]


class StaffDevice(models.Model):

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        primary_key=True
    )

    encrypted_secret = models.BinaryField()

    last_step = models.BigIntegerField(
        default=-1
    )

@receiver(user_logged_in)
def remember_access_version(
    sender,
    request,
    user,
    **kwargs
):

    if request is not None:

        # Record the original authentication time
        request.session["signed_in_at"] = int(time())

        # Bind the session to the current access version
        request.session["access_version"] = (
            user.access_version
        )

    if request is not None:

        request.session["access_version"] = (
            user.access_version
        )