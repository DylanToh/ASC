from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import models


class Role(models.TextChoices):
    COMPANY = "Company Representative", "Company Representative"
    PROCUREMENT = "Procurement Officer", "Procurement Officer"
    EVALUATOR = "Evaluation Officer", "Evaluation Officer"
    COMMITTEE = "Approval Committee", "Approval Committee"
    ADMIN = "System Administrator", "System Administrator"


def require_role(user, role):
    if not user.is_authenticated or not user.is_active or role not in Role.values:
        raise PermissionDenied

    allowed = get_user_model().objects.filter(
        pk=user.pk,
        is_active=True,
        groups__name=role,
    ).exists()

    if not allowed:
        raise PermissionDenied