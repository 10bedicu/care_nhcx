from abdm.models import HealthProfessional
from django.core.exceptions import ObjectDoesNotExist

from care.users.models import User


def hpr_id_for(user) -> str | None:
    """The user's HPR id, or nothing when no health professional row is saved."""
    if user is None:
        return None
    try:
        hp_id = user.health_professional.hp_id
    except ObjectDoesNotExist:
        return None
    return (hp_id or "").strip() or None


def missing_care_team_hpr_message(provider_ids) -> str | None:
    """Name the care-team users who have no HPR id. Empty when every one has one."""
    ids = [provider_id for provider_id in provider_ids if provider_id]
    if not ids:
        return None

    present = {
        str(user_id)
        for user_id in HealthProfessional.objects.filter(user__external_id__in=ids)
        .exclude(hp_id="")
        .values_list("user_id", flat=True)
    }
    missing = [
        user.get_full_name() or user.username
        for user in User.objects.filter(external_id__in=ids)
        if str(user.external_id) not in present
    ]
    if not missing:
        return None

    *earlier, last = missing
    names = last if not earlier else f"{', '.join(earlier)} and {last}"
    return f"Add an HPR id for {names} before adding them to the care team."
