"""All Jev question wording lives here, so it can be read and edited in one place.

State sent with these questions: {"deed": <what the person did>, "source": <text of a verse, mishnah or principle>}.
"""
from typesafe_sdk import Noul

MODEL = "jev-1.14.0"

FITS_CRITERIA = {
    "true": "What the person did is the same kind of thing as at least one listed situation.",
    "false": "What the person did is unlike every listed situation.",
}


def fits_question(situations: str) -> Noul:
    return Noul(
        instructions=f"Is `deed` an example of one of these situations: {situations}?",
        criteria=FITS_CRITERIA,
    )


# Asked only about the winning entry, and only if it has two rulings.
# State: {"deed": ..., "case": <the entry's specific_case_en>}.
# Yes -> show the image-specific ruling; otherwise show the generic one.
RULING_QUESTIONS = {
    "is_specific_case": Noul(
        instructions="Is `deed` an instance of the case described in `case`?",
        criteria={
            "true": "The person did what `case` describes.",
            "false": "The person did something else, even if it is related to `case`.",
        },
    ),
}

# Second step: several entries can each fit a deed, so the shortlisted ones are
# compared in one Choice question. The option descriptions are the entries'
# situation lists, filled in at run time (see excuse.compare).
COMPARE_INSTRUCTIONS = "Which of these kinds of behaviour is `deed` the clearest example of?"
