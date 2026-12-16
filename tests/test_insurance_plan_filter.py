from abdm.models.health_facility import HealthFacility
from nhcx.models.insurance_plan import InsurancePlan
from nhcx.models.task import Task, TaskUseCaseChoices
from nhcx.viewsets.insurance_plan import InsurancePlanFilter

from care.utils.tests.base import CareAPITestBase

PRODUCT_ID = "PMJAY/HP/S/G"
OTHER_PRODUCT_ID = "PMJAY/KA/S/G"


class InsurancePlanProductFilterTests(CareAPITestBase):
    def setUp(self):
        self.user = self.create_super_user()
        self.facility = self.create_facility(self.user)
        HealthFacility.objects.create(
            facility=self.facility, hf_id="IN2910001986", registered=True
        )
        self.other_facility = self.create_facility(self.user)
        HealthFacility.objects.create(
            facility=self.other_facility, hf_id="IN9990000001", registered=True
        )
        self.plan = self._plan("IN2910001986", "100155-IN2910001986", PRODUCT_ID)
        self.other_facility_plan = self._plan(
            "IN9990000001", "100155-IN9990000001", PRODUCT_ID
        )
        self.other_product = self._plan(
            "IN2910001986", "100200-IN2910001986", OTHER_PRODUCT_ID
        )
        self.primary_identifier_plan = InsurancePlan.objects.create(
            request=self._task("IN2910001986"),
            identifier_system="https://payer.nha.gov.in",
            identifier_value=PRODUCT_ID,
            additional_identifiers=[],
            type={},
            name="Product id as the only identifier",
            owned_by={},
        )
        self.untyped_identifier_plan = InsurancePlan.objects.create(
            request=self._task("IN2910001986"),
            identifier_system="https://payer.example",
            identifier_value="unrelated-plan",
            additional_identifiers=[{"value": PRODUCT_ID}],
            type={},
            name="Product id on an untyped additional identifier",
            owned_by={},
        )
        self.input_only_plan = InsurancePlan.objects.create(
            request=self._task("IN2910001986", product_id=PRODUCT_ID),
            identifier_system="https://payer.example",
            identifier_value="Activ Assure Diamond",
            additional_identifiers=[],
            type={},
            name="Product id only on the request input",
            owned_by={},
        )
        self.mistyped_input_plan = InsurancePlan.objects.create(
            request=self._task(PRODUCT_ID),
            identifier_system="https://payer.example",
            identifier_value="Activ Assure Diamond",
            additional_identifiers=[],
            type={},
            name="Product id stored under providerId",
            owned_by={},
        )
        self.suffix_only_plan = InsurancePlan.objects.create(
            request=self._task("IN0000000000"),
            identifier_system="https://hcx.pmjay.gov.in/v1/InsurancePlan",
            identifier_value="100155-IN2910001986",
            additional_identifiers=[{"value": PRODUCT_ID}],
            type={},
            name="HFR id only in the identifier",
            owned_by={},
        )

    def _task(self, hf_id, product_id=None):
        task_input = [
            {
                "type": {"coding": [{"code": "providerId"}]},
                "valueString": hf_id,
            }
        ]
        if product_id:
            task_input.append(
                {
                    "type": {"coding": [{"code": "policyNumber"}]},
                    "valueString": product_id,
                }
            )
        return Task.objects.create(
            status="requested",
            intent="order",
            use_case=TaskUseCaseChoices.INSURANCE_PLAN_REQUEST,
            input=task_input,
        )

    def _plan(self, hf_id, identifier_value, product_id):
        return InsurancePlan.objects.create(
            request=self._task(hf_id),
            identifier_system="https://hcx.pmjay.gov.in/v1/InsurancePlan",
            identifier_value=identifier_value,
            additional_identifiers=[
                {
                    "id": "100155",
                    "type": {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/v2-0203",
                                "code": "NH",
                                "display": "National Health Plan Identifier",
                            }
                        ]
                    },
                    "system": "https://payer.nha.gov.in",
                    "value": product_id,
                }
            ],
            type={},
            name=product_id,
            owned_by={},
        )

    def _ids(self, params):
        return set(
            InsurancePlanFilter(
                params, queryset=InsurancePlan.objects.all()
            ).qs.values_list("id", flat=True)
        )

    def test_product_id_matches_any_identifier_or_request_input(self):
        matched = self._ids({"product_id": PRODUCT_ID})

        self.assertIn(self.plan.id, matched)
        self.assertIn(self.other_facility_plan.id, matched)
        self.assertIn(self.primary_identifier_plan.id, matched)
        self.assertIn(self.untyped_identifier_plan.id, matched)
        self.assertIn(self.input_only_plan.id, matched)
        self.assertIn(self.suffix_only_plan.id, matched)
        self.assertNotIn(self.mistyped_input_plan.id, matched)
        self.assertNotIn(self.other_product.id, matched)

    def test_facility_matches_the_request_input_only(self):
        matched = self._ids(
            {
                "product_id": PRODUCT_ID,
                "facility": str(self.facility.external_id),
            }
        )

        self.assertIn(self.plan.id, matched)
        self.assertIn(self.primary_identifier_plan.id, matched)
        self.assertIn(self.untyped_identifier_plan.id, matched)
        self.assertIn(self.input_only_plan.id, matched)
        self.assertNotIn(self.suffix_only_plan.id, matched)
        self.assertNotIn(self.mistyped_input_plan.id, matched)
        self.assertNotIn(self.other_facility_plan.id, matched)
        self.assertNotIn(self.other_product.id, matched)

    def test_facility_without_hfr_id_matches_nothing(self):
        bare = self.create_facility(self.user)
        matched = self._ids(
            {
                "product_id": PRODUCT_ID,
                "facility": str(bare.external_id),
            }
        )

        self.assertEqual(matched, set())
