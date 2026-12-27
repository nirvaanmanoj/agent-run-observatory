"""What a developer says success requires for one kind of task."""

from typing import Annotated, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    model_validator,
)


def without_null_characters(value: object) -> object:
    """PostgreSQL cannot store them. Runs before the length checks."""
    return value.replace("\x00", "") if isinstance(value, str) else value


TaskKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{1,100}$")]
StepName = Annotated[
    str, StringConstraints(min_length=1, max_length=200), BeforeValidator(without_null_characters)
]
ShortText = Annotated[
    str, StringConstraints(min_length=1, max_length=500), BeforeValidator(without_null_characters)
]
# Strict, so that true is not accepted as the number 1. Applied to each type, not to the union.
Number = (
    Annotated[int, Field(strict=True, ge=-(10**15), le=10**15)]
    | Annotated[float, Field(strict=True, allow_inf_nan=False, ge=-1e15, le=1e15)]
)


class Strict(BaseModel):
    # A misspelt field must be an error. If it were ignored, the check would silently not run.
    model_config = ConfigDict(extra="forbid")


class ExpectedStep(Strict):
    """This step must finish without an error at least this many times."""

    name: StepName
    min_count: int = Field(default=1, ge=1, le=1_000)


class Check(Strict):
    """Look at one value in a step's output, such as {"path": "passed", "equals": true}."""

    path: ShortText | None = None  # "a.b.0" means output["a"]["b"][0]; empty means all of it
    equals: StrictBool | Number | ShortText | None = None
    contains: ShortText | None = None
    at_least: Number | None = None
    at_most: Number | None = None

    @model_validator(mode="after")
    def one_comparison(self) -> Self:
        used = [self.equals, self.contains, self.at_least, self.at_most]
        if sum(value is not None for value in used) != 1:
            raise ValueError("use exactly one of: equals, contains, at_least, at_most")
        return self


class Evidence(Strict):
    """The last run of a step must prove something, optionally after the last run of another step.

    For example: "run_tests" passed after the last "write_file". A test that passed before the
    final edit says nothing about the final code.
    """

    description: ShortText
    step: StepName
    after: StepName | None = None
    check: Check | None = None  # without one, finishing without an error is enough


class Criteria(Strict):
    expected_steps: list[ExpectedStep] = Field(default_factory=list, max_length=50)
    in_order: bool = False  # expected steps must first succeed in the listed order
    evidence: list[Evidence] = Field(default_factory=list, max_length=50)
    max_duration_ms: Annotated[float, Field(gt=0, le=1e10, allow_inf_nan=False)] | None = None
    max_tool_calls: int = Field(default=200, ge=1, le=5_000)
    max_identical_calls: int = Field(default=2, ge=1, le=1_000)
    max_loop_cycles: int = Field(default=2, ge=1, le=100)
    # Repeating a call is reasonable after one of these, because its result may be different.
    state_changing_tools: list[StepName] = Field(default_factory=list, max_length=50)
    # Tools that may repeat freely, such as one that polls for a result.
    may_repeat: list[StepName] = Field(default_factory=list, max_length=50)

    @property
    def requires_proof(self) -> bool:
        return bool(self.expected_steps or self.evidence)
