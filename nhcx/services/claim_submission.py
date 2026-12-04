"""
Sending a claim to the payer, and raising a case's first claim once the payer
has cleared its discharge.

The payer refuses a first claim until it holds the discharge for the case
(PAYR-1376), so a first claim goes out as the discharge: the same bundle under
workflow 14 (see ``resolve_claim_submission_workflow``). When the payer approves
it, the claim itself is created as a copy of the discharge and sent. Any other
answer stays on the discharge, for the user to follow up.
"""

import json
import logging
from uuid import uuid4

from nhcx.models import DispatchStatusChoices
from nhcx.models.claim import Claim
from nhcx.models.claim_consent import ClaimConsent, ClaimConsentStage
from nhcx.services.gateway import GatewayService
from nhcx.specs.claim import ClaimUseChoices
from nhcx.utils.biometric_token import ensure_valid_biometric_token
from nhcx.utils.dispatch import dispatch
from nhcx.utils.fhir import Fhir
from nhcx.utils.nhcx import NHCX
from nhcx.utils.workflow_codes import (
    APPROVED_RESPONSE_STATUSES,
    WorkflowCode,
    discharge_response_status,
    is_discharge_request,
)

logger = logging.getLogger(__name__)

# Marks the claim raised from a discharge with that discharge's id.
RAISED_FROM_DISCHARGE = "raised_from_discharge"


def send_claim(claim: Claim, workflow_code: WorkflowCode) -> None:
    fhir_payload = json.loads(Fhir().create_claim_bundle(claim).json())

    consent_stage = (
        ClaimConsentStage.CLAIM
        if claim.use == ClaimUseChoices.CLAIM
        else ClaimConsentStage.PREAUTHORIZATION
    )
    claim_consent = ClaimConsent.objects.filter(
        encounter=claim.encounter,
        patient=claim.patient,
        payer_id=claim.insurer.get("participant_code"),
        stage=consent_stage,
    ).first()
    claim_consent = ensure_valid_biometric_token(claim_consent)

    encrypted_payload = NHCX.encrypt(
        data=fhir_payload,
        sender_code=claim.provider.participant_code,
        recipient_code=claim.insurer.get("participant_code"),
        patient_abha_number=claim.insurance[0].get("policy", {}).get("abhanumber"),
        correlation_id=str(claim.external_id),
        status="request.initiated",
        workflow_id=workflow_code.value,
        user_token=claim_consent.token if claim_consent else None,
        log_type="claim_submit",
    )

    if claim.use == ClaimUseChoices.CLAIM:
        dispatch(claim, GatewayService.claim__submit, encrypted_payload)
    elif claim.use == ClaimUseChoices.PRE_AUTHORIZATION:
        dispatch(claim, GatewayService.pre_auth__submit, encrypted_payload)
    elif claim.use == ClaimUseChoices.PRE_DETERMINATION:
        dispatch(claim, GatewayService.predetermination__submit, encrypted_payload)


def process_claim_callback(response: dict, headers: dict) -> None:
    """Record the payer's answer, raising the claim when it clears a discharge."""
    claim_response, claim = Fhir().process_claim_response(response, headers)

    if (
        claim is not None
        and is_discharge_request(claim)
        and discharge_response_status(claim_response) in APPROVED_RESPONSE_STATUSES
    ):
        raise_claim_after_discharge(claim)


def raise_claim_after_discharge(discharge: Claim) -> Claim | None:
    """Create the claim as a copy of its cleared discharge and send it."""
    marker = str(discharge.external_id)
    if Claim.objects.filter(**{f"meta__{RAISED_FROM_DISCHARGE}": marker}).exists():
        return None  # the payer's answer was delivered before

    claim = Claim.objects.get(pk=discharge.pk)
    claim.pk = None
    claim._state.adding = True  # noqa: SLF001
    claim.external_id = uuid4()
    claim.workflow_code = WorkflowCode.CLAIM_REQUEST_INITIATED.value
    claim.meta = {
        "claim_flow_id": (discharge.meta or {}).get("claim_flow_id"),
        RAISED_FROM_DISCHARGE: marker,
    }
    claim.dispatch_status = DispatchStatusChoices.PENDING
    claim.dispatch_error = ""
    claim.dispatched_at = None
    claim.save()

    try:
        send_claim(claim, WorkflowCode.CLAIM_REQUEST_INITIATED)
    except Exception as exc:
        # The payer's answer is handled either way. The failure belongs on the
        # claim, where the user can retry it; dispatch() has already put a
        # gateway refusal there.
        logger.exception(
            "Claim %s could not be sent after its discharge", claim.external_id
        )
        if claim.dispatch_status != DispatchStatusChoices.ERROR:
            claim.dispatch_status = DispatchStatusChoices.ERROR
            claim.dispatch_error = str(getattr(exc, "detail", exc))[:8000]
            claim.save(
                update_fields=["dispatch_status", "dispatch_error", "modified_date"]
            )

    return claim
