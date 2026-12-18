from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Kind = Literal['idea', 'world', 'character', 'style', 'book', 'volume', 'arc', 'chapter', 'scene', 'manuscript', 'state']
Canon = Literal['Draft', 'Provisional', 'Canon', 'Deprecated']


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ProjectCreate(StrictModel):
    title: str = Field(min_length=1, max_length=200)


class EntityInput(StrictModel):
    kind: Kind
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(default='', max_length=2_000_000)
    status: Canon = 'Draft'
    parent_id: str | None = None
    chapter_id: str | None = None
    order: int = 0
    finalized: bool = False
    deleted: bool = False
    attributes: dict = Field(default_factory=dict)


class Entity(EntityInput):
    id: str
    revision: int
    updated_at: str


class UpdateInput(EntityInput):
    expected_revision: int = Field(ge=1)


class RestoreInput(StrictModel):
    expected_revision: int
    revision: int


class RevisionInput(StrictModel):
    expected_revision: int


class MoveInput(RevisionInput):
    parent_id: str | None = None
    before_id: str | None = None
    expected_revisions: dict[str, int]


class SplitInput(RevisionInput):
    offset: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=300)


class MergeInput(RevisionInput):
    other_id: str
    other_revision: int


class PromptInput(StrictModel):
    content: str = Field(min_length=1, max_length=100_000)


TaskKind = Literal['idea', 'world', 'character', 'outline', 'write', 'polish', 'review', 'extract']


class TaskInput(StrictModel):
    task: TaskKind
    target_id: str
    expected_revision: int
    instruction: str = Field(default='', max_length=20_000)
    provider: Literal['mock', 'compatible'] = 'mock'
    model: str = Field(default='', max_length=200)
    mock_mode: Literal['normal', 'slow', 'invalid', 'error'] = 'normal'
    selection: tuple[int, int] | None = None
    max_context_tokens: int = Field(default=12000, ge=256, le=100000)
    max_output_tokens: int = Field(default=4096, ge=256, le=16000)


class ProposalOutput(StrictModel):
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(max_length=2_000_000)


ModuleValue = Annotated[str, Field(max_length=12000)] | int


class DecisionInput(StrictModel):
    action: Literal['accept', 'reject']
    body: str | None = Field(default=None, max_length=2_000_000)
    title: str | None = Field(default=None, min_length=1, max_length=300)
    modules: dict[str, ModuleValue] | None = Field(default=None, max_length=12)
