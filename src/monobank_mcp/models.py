from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import BaseModel, Field

DocumentName = Literal[
    "terms", "rates", "terms-changes", "terms-monobusiness", "rates-monobusiness", "rates-acquiring"
]


class Receiver(TypedDict):
    """Fill only the fields that match `type`."""

    type: Literal["iban", "card", "phone"]
    iban: NotRequired[Annotated[str, Field(description="UA + 27 digits")]]
    name: NotRequired[Annotated[str, Field(description="iban only: must match the company's registered name")]]
    code: NotRequired[Annotated[str, Field(description="iban only: EDRPOU / RNOKPP code")]]
    card: NotRequired[Annotated[str, Field(description="13-19 digits")]]
    phone: NotRequired[Annotated[str, Field(description="0XXXXXXXXX or 380XXXXXXXXX")]]


class DocumentVersion(BaseModel):
    """One entry of the bank's version list."""

    file_name: str = Field(alias="fileName")
    in_force_from: str = Field(alias="dtFrom")


class Passage(BaseModel):
    page: int
    section: str
    text: str


class FoundPassage(Passage):
    document: DocumentName


class Source(BaseModel):
    in_force_from: str
    url: str
    total_pages: int


class SearchResult(BaseModel):
    sources: dict[DocumentName, Source]
    passages: list[FoundPassage]


class DocumentPages(Source):
    pages: dict[int, str]
