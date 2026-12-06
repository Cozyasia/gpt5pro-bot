"""Navigation helpers for the product-card intake wizard."""
from dataclasses import replace
from .marketplace_studio import ProductProject, Stage, BRIEF_FIELD_LABELS, compose_brief


def back(project: ProductProject) -> ProductProject:
    if project.stage == Stage.SHOTLIST:
        return replace(project, stage=Stage.REVIEW, attributes_confirmed=False, approved=False)
    if project.stage == Stage.MARKETPLACE:
        return ProductProject()
    if project.stage == Stage.REFERENCES:
        return replace(project, marketplace=None, reference_ids=(), stage=Stage.MARKETPLACE)
    if project.stage == Stage.BRIEF:
        return replace(project, stage=Stage.REFERENCES)
    if project.stage == Stage.REVIEW:
        if project.brief_answers:
            step = min(max(project.brief_step - 1, 0), len(BRIEF_FIELD_LABELS) - 1)
            answers = list(project.brief_answers[:len(BRIEF_FIELD_LABELS)])
            answers.extend([""] * (len(BRIEF_FIELD_LABELS) - len(answers)))
            answers[step:] = [""] * (len(BRIEF_FIELD_LABELS) - step)
            return replace(
                project,
                brief=compose_brief(answers),
                brief_answers=tuple(answers),
                brief_step=step,
                attributes_confirmed=False,
                approved=False,
                stage=Stage.BRIEF,
            )
        return replace(
            project, stage=Stage.BRIEF, brief_step=0,
            attributes_confirmed=False, approved=False,
        )
    raise ValueError('Back navigation is not available at this stage')


def cancel() -> ProductProject:
    return ProductProject()
