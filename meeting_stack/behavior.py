"""Versioned processing policies. Recognition stability is not semantic end-of-turn."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

class MeetingBehaviorProfile(BaseModel):
    model_config=ConfigDict(frozen=True,extra='forbid')
    version: int=1
    name: str
    correction_settle_ms: int=Field(default=6500,ge=1000)
    correction_batch_size: int=Field(default=8,ge=1,le=20)
    correction_budget: int=Field(default=20,ge=0,le=100)
    prediction_settle_ms: int=12000
    prediction_interval_ms: int=90000
    prediction_budget: int=Field(default=0,ge=0,le=20)
    extraction_fields: tuple[str,...]
    memory_policy: Literal['explicit_approval']='explicit_approval'
    automatic_speech: Literal[False]=False
    turn_policy: Literal['recognition_stability']='recognition_stability'

PROFILES={
 'group_meeting':MeetingBehaviorProfile(name='Team meeting',extraction_fields=('decisions','actions','blockers','open_questions')),
 'class_notes':MeetingBehaviorProfile(name='Lecture',correction_settle_ms=10000,correction_batch_size=12,extraction_fields=('concepts','definitions','examples','references','open_questions')),
 'skeptical_verifier':MeetingBehaviorProfile(name='Research review',extraction_fields=('claims','evidence','counterexamples','uncertainties','experiments')),
 'clarification':MeetingBehaviorProfile(name='Clarification',extraction_fields=('terms','ambiguities','missing_context','questions')),
 'predictive':MeetingBehaviorProfile(name='Planning',prediction_budget=12,extraction_fields=('observations','predictions','dependencies','risks','decision_triggers')),
}

def behavior_profile(mode: str) -> MeetingBehaviorProfile:
    return PROFILES.get(mode,PROFILES['group_meeting'])
