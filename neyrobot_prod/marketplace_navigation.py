"""Navigation helpers for the product-card intake wizard."""
from dataclasses import replace
from .marketplace_studio import ProductProject, Stage


def back(project: ProductProject) -> ProductProject:
    if project.stage == Stage.MARKETPLACE:
        return ProductProject()
    if project.stage == Stage.REFERENCES:
        return replace(project, marketplace=None, reference_ids=(), stage=Stage.MARKETPLACE)
    if project.stage == Stage.BRIEF:
        return replace(project, stage=Stage.REFERENCES)
    if project.stage == Stage.REVIEW:
        return replace(project, stage=Stage.BRIEF)
    if project.stage == Stage.SCRIPT_REVIEW:
        return replace(project, stage=Stage.APPROVAL, video_script_confirmed=False)
    if project.stage == Stage.SCRIPT_EDIT:
        return replace(project, stage=Stage.SCRIPT_REVIEW)
    if project.stage == Stage.APPROVAL:
        return replace(project, stage=Stage.REVIEW, attributes_confirmed=False)
    raise ValueError('Back navigation is not available at this stage')


def cancel() -> ProductProject:
    return ProductProject()
