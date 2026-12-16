import uuid

from django.db import migrations

ATTENDANT_DETAILS_SLUG = "care_nhcx__attendant_details"
ATTENDANT_VERSION = "2.0"
PREVIOUS_VERSION = "1.0"

RELATIONSHIP_LINK_ID = "1.2"
NAME_LINK_ID = "1.1"
PHONE_LINK_ID = "1.3"
SELF_OPTION = "Self"

RELATIONSHIP_OPTIONS = [
    "Self",
    "Father",
    "Mother",
    "Son",
    "Daughter",
    "Spouse",
    "Sibling",
    "Guardian",
    "Other",
]
PREVIOUS_RELATIONSHIP_OPTIONS = [
    "Father",
    "Mother",
    "Son",
    "Daughter",
    "Spouse",
    "Sibling",
    "Guardian",
    "Other",
]


def _not_self_enable_when():
    return [
        {
            "question": RELATIONSHIP_LINK_ID,
            "operator": "not_equals",
            "answer": SELF_OPTION,
        }
    ]


def _question(questions, link_id):
    for question in questions:
        if question.get("link_id") == link_id:
            return question
    return None


def _options(values):
    return [{"value": value} for value in values]


def _ensure_question(questions, link_id, text, question_type):
    question = _question(questions, link_id)
    if question is not None:
        return question
    return {
        "link_id": link_id,
        "id": str(uuid.uuid4()),
        "text": text,
        "type": question_type,
        "required": True,
    }


def _current_questionnaires(apps):
    Questionnaire = apps.get_model("emr", "Questionnaire")
    return Questionnaire.objects.filter(
        slug=ATTENDANT_DETAILS_SLUG,
        deleted=False,
        latest_revision__isnull=True,
    )


def update_attendant_details(apps, schema_editor):
    for questionnaire in _current_questionnaires(apps):
        questions = list(questionnaire.questions or [])
        relationship = _ensure_question(
            questions, RELATIONSHIP_LINK_ID, "Relationship", "choice"
        )
        name = _ensure_question(questions, NAME_LINK_ID, "Attendant Name", "string")
        phone = _ensure_question(questions, PHONE_LINK_ID, "Phone Number", "string")

        relationship["text"] = "Relationship"
        relationship["type"] = "choice"
        relationship["required"] = True
        relationship["answer_option"] = _options(RELATIONSHIP_OPTIONS)
        relationship.pop("enable_when", None)

        for question in (name, phone):
            question["type"] = "string"
            question["required"] = True
            question["enable_when"] = _not_self_enable_when()

        known = {RELATIONSHIP_LINK_ID, NAME_LINK_ID, PHONE_LINK_ID}
        others = [
            question for question in questions if question.get("link_id") not in known
        ]
        questionnaire.questions = [relationship, name, phone, *others]
        questionnaire.version = ATTENDANT_VERSION
        questionnaire.save(update_fields=["questions", "version"])


def restore_attendant_details(apps, schema_editor):
    for questionnaire in _current_questionnaires(apps):
        questions = list(questionnaire.questions or [])
        relationship = _question(questions, RELATIONSHIP_LINK_ID)
        name = _question(questions, NAME_LINK_ID)
        phone = _question(questions, PHONE_LINK_ID)
        if relationship is None or name is None or phone is None:
            continue

        relationship["answer_option"] = _options(PREVIOUS_RELATIONSHIP_OPTIONS)
        relationship.pop("enable_when", None)
        name.pop("enable_when", None)
        phone.pop("enable_when", None)

        known = {RELATIONSHIP_LINK_ID, NAME_LINK_ID, PHONE_LINK_ID}
        others = [
            question for question in questions if question.get("link_id") not in known
        ]
        questionnaire.questions = [name, relationship, phone, *others]
        questionnaire.version = PREVIOUS_VERSION
        questionnaire.save(update_fields=["questions", "version"])


class Migration(migrations.Migration):
    dependencies = [
        ("nhcx", "0029_claimconsent_account_claimconsent_cycle"),
    ]

    operations = [
        migrations.RunPython(update_attendant_details, restore_attendant_details),
    ]
