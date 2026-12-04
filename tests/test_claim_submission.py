from unittest import mock
from uuid import uuid4

from nhcx.models import DispatchStatusChoices
from nhcx.models.claim import Claim, ClaimResponse
from nhcx.models.inbound_envelope import CallbackTypeChoices, NHCXInboundEnvelope
from nhcx.models.provider import Provider
from nhcx.services.gateway import GatewayService
from nhcx.tasks.process_callback import process_nhcx_callback
from nhcx.utils.exceptions import NHCXAPIException
from nhcx.utils.fhir import Fhir
from nhcx.utils.nhcx import NHCX

from care.utils.tests.base import CareAPITestBase

DISCHARGE_APPROVED = "261"
DISCHARGE_REJECTED = "262"
DISCHARGE_QUERIED = "263"


class DischargeBeforeClaimTests(CareAPITestBase):
    def setUp(self):
        user = self.create_super_user()
        self.client.force_authenticate(user=user)
        self.provider = Provider.objects.create(
            facility=self.create_facility(user), participant_code="provider@hcx"
        )
        self.patient = self.create_patient()
        self.flow_id = str(uuid4())
        self.preauth = self.create_claim(use="preauthorization")

        bundle = mock.Mock()
        bundle.json.return_value = "{}"
        self.encrypt = self.patch(NHCX, "encrypt", return_value="jwe")
        self.gateway = self.patch(GatewayService, "claim__submit")
        self.patch(Fhir, "create_claim_bundle", return_value=bundle)
        self.patch(NHCX, "decrypt", side_effect=lambda **kwargs: self.reply)
        patcher = mock.patch("nhcx.tasks.process_callback.log_fhir_bundle")
        patcher.start()
        self.addCleanup(patcher.stop)

    def patch(self, target, attribute, **kwargs):
        patcher = mock.patch.object(target, attribute, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def create_claim(self, use="claim"):
        return Claim.objects.create(
            use=use,
            status="active",
            priority="normal",
            type={},
            provider=self.provider,
            patient=self.patient,
            insurer={"participant_code": "payer@hcx"},
            insurance=[{"policy": {"abhanumber": "91-0000-0000-0000"}}],
            item=[{"product_or_service": {"code": "SG001"}}],
            related=(
                [{"claim": str(self.preauth.external_id)}] if use == "claim" else []
            ),
            meta={"claim_flow_id": self.flow_id},
        )

    def submit_new_claim(self):
        """What the claim form does: create the claim and submit it."""
        claim = self.create_claim()
        response = self.client.post(f"/api/nhcx/claim/{claim.external_id}/submit/")
        self.assertEqual(response.status_code, 200, response.content)
        claim.refresh_from_db()
        return claim

    def sent(self):
        """(workflow id, correlation id) of every request handed to the gateway."""
        return [
            (call.kwargs["workflow_id"], call.kwargs["correlation_id"])
            for call in self.encrypt.call_args_list
        ]

    def claims_raised_from(self, discharge):
        return list(
            Claim.objects.filter(meta__raised_from_discharge=str(discharge.external_id))
        )

    def payer_answers(self, claim, workflow_id, disposition=""):
        self.reply = {
            "resourceType": "Bundle",
            "entry": [
                {
                    "resource": {
                        "resourceType": "ClaimResponse",
                        "disposition": disposition,
                    }
                }
            ],
        }
        correlation_id = str(claim.external_id)
        envelope = NHCXInboundEnvelope.objects.create(
            correlation_id=correlation_id,
            callback_type=CallbackTypeChoices.CLAIM_ON_SUBMIT,
            raw_payload="jwe",
            headers={
                "x-hcx-correlation_id": correlation_id,
                "x-hcx-workflow_id": workflow_id,
            },
        )
        process_nhcx_callback(envelope.pk)
        envelope.refresh_from_db()
        return envelope

    def test_first_claim_of_a_case_goes_out_as_the_discharge(self):
        discharge = self.submit_new_claim()

        self.assertEqual(self.sent(), [("14", str(discharge.external_id))])
        self.assertEqual(discharge.workflow_code, "14")
        self.assertEqual(discharge.dispatch_status, DispatchStatusChoices.AWAITING)

    def test_approved_discharge_raises_the_claim_once(self):
        discharge = self.submit_new_claim()

        envelope = self.payer_answers(discharge, DISCHARGE_APPROVED)
        self.payer_answers(discharge, DISCHARGE_APPROVED)

        self.assertEqual(envelope.status, "completed")
        (claim,) = self.claims_raised_from(discharge)
        self.assertEqual(
            self.sent(),
            [("14", str(discharge.external_id)), ("15", str(claim.external_id))],
        )
        self.assertEqual(claim.workflow_code, "15")
        self.assertEqual(claim.dispatch_status, DispatchStatusChoices.AWAITING)
        self.assertEqual(claim.meta["claim_flow_id"], self.flow_id)
        self.assertEqual(claim.related, discharge.related)
        self.assertEqual(claim.item, discharge.item)

    def test_rejected_discharge_is_left_for_the_user_to_send_again(self):
        discharge = self.submit_new_claim()

        self.payer_answers(discharge, DISCHARGE_REJECTED, "Discharge summary missing")

        self.assertEqual(self.claims_raised_from(discharge), [])
        answer = ClaimResponse.objects.get(request=discharge)
        self.assertEqual(answer.disposition, "Discharge summary missing")

        resent = self.submit_new_claim()
        self.assertEqual(self.sent()[-1], ("14", str(resent.external_id)))

    def test_answer_to_a_discharge_query_goes_out_as_the_query_response(self):
        discharge = self.submit_new_claim()
        self.payer_answers(discharge, DISCHARGE_QUERIED, "Attach the bill")

        answer = self.submit_new_claim()

        self.assertEqual(self.claims_raised_from(discharge), [])
        self.assertEqual(self.sent()[-1], ("141", str(answer.external_id)))

        self.payer_answers(answer, DISCHARGE_APPROVED)
        (claim,) = self.claims_raised_from(answer)
        self.assertEqual(self.sent()[-1], ("15", str(claim.external_id)))

    def test_claim_retried_after_an_approved_discharge_goes_out_as_the_claim(self):
        discharge = self.submit_new_claim()
        self.payer_answers(discharge, DISCHARGE_APPROVED)

        retry = self.submit_new_claim()

        self.assertEqual(self.sent()[-1], ("15", str(retry.external_id)))

    def test_gateway_refusing_the_raised_claim_is_shown_on_that_claim(self):
        discharge = self.submit_new_claim()
        self.gateway.side_effect = NHCXAPIException(detail="Gateway unavailable")

        envelope = self.payer_answers(discharge, DISCHARGE_APPROVED)

        self.assertEqual(envelope.status, "completed")
        (claim,) = self.claims_raised_from(discharge)
        self.assertEqual(claim.dispatch_status, DispatchStatusChoices.ERROR)
        self.assertIn("Gateway unavailable", claim.dispatch_error)
