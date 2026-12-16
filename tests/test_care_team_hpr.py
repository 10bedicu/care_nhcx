from unittest import mock
from uuid import uuid4

from abdm.models import HealthProfessional
from nhcx.models.claim import Claim
from nhcx.models.provider import Provider
from nhcx.services.gateway import GatewayService
from nhcx.utils.fhir import Fhir
from nhcx.utils.nhcx import NHCX

from care.utils.tests.base import CareAPITestBase

HPR_SYSTEM = "https://hpr.abdm.gov.in"


class CareTeamHprTests(CareAPITestBase):
    def setUp(self):
        self.user = self.create_super_user()
        self.client.force_authenticate(user=self.user)
        self.doctor = self.create_user(first_name="Ada", last_name="Lovelace")
        self.provider = Provider.objects.create(
            facility=self.create_facility(self.user), participant_code="provider@hcx"
        )
        self.patient = self.create_patient()

        bundle = mock.Mock()
        bundle.json.return_value = "{}"
        self.patch(NHCX, "encrypt", return_value="jwe")
        self.gateway = self.patch(GatewayService, "pre_auth__submit")
        self.patch(Fhir, "create_claim_bundle", return_value=bundle)

    def patch(self, target, attribute, **kwargs):
        patcher = mock.patch.object(target, attribute, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def claim(self, doctor):
        return Claim.objects.create(
            use="preauthorization",
            status="active",
            priority="normal",
            type={},
            provider=self.provider,
            patient=self.patient,
            insurer={"participant_code": "payer@hcx"},
            insurance=[{"policy": {"abhanumber": "91-0000-0000-0000"}}],
            item=[{"product_or_service": {"code": "SG001"}}],
            care_team=[
                {
                    "sequence": 1,
                    "provider": str(doctor.external_id),
                    "responsible": True,
                }
            ],
            meta={"claim_flow_id": str(uuid4())},
        )

    def test_submit_names_a_care_team_member_without_an_hpr_id(self):
        claim = self.claim(self.doctor)

        response = self.client.post(f"/api/nhcx/claim/{claim.external_id}/submit/")

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("Ada Lovelace", response.json()["errors"][0]["msg"])
        self.gateway.assert_not_called()

    def test_submit_sends_a_care_team_member_who_has_an_hpr_id(self):
        HealthProfessional.objects.create(user=self.doctor, hp_id="ada@hpr.abdm")
        claim = self.claim(self.doctor)

        response = self.client.post(f"/api/nhcx/claim/{claim.external_id}/submit/")

        self.assertEqual(response.status_code, 200, response.content)
        self.gateway.assert_called_once()

    def test_practitioner_sends_the_saved_hpr_id(self):
        HealthProfessional.objects.create(user=self.doctor, hp_id="ada@hpr.abdm")

        practitioner = Fhir()._practitioner(self.doctor)  # noqa: SLF001

        hpin = next(
            identifier
            for identifier in practitioner.identifier
            if identifier.system == HPR_SYSTEM
        )
        self.assertEqual(hpin.value, "ada@hpr.abdm")
        self.assertNotIn("khavinshankar@hpr.abdm", practitioner.json())

    def test_practitioner_omits_the_hpr_id_when_the_user_has_none(self):
        practitioner = Fhir()._practitioner(self.doctor)  # noqa: SLF001

        self.assertFalse(
            any(
                identifier.system == HPR_SYSTEM
                for identifier in practitioner.identifier
            )
        )
        self.assertNotIn("khavinshankar@hpr.abdm", practitioner.json())
