"""The changes to a note that Jimmy suggests with a comment. Nothing changes until the user accepts it."""

from pydantic import BaseModel, model_validator


class SuggestedEdit(BaseModel):
    """As the model writes it."""

    paragraph: int
    old_text: str
    new_text: str


class Edit(BaseModel):
    paragraph: str
    old_text: str  # the words in it to replace, or all of it
    new_text: str  # empty to remove them

    @model_validator(mode="before")
    @classmethod
    def _add_paragraph(cls, data):
        """Edits used to be of whole paragraphs only."""
        return {"paragraph": data["old_text"]} | data if isinstance(data, dict) else data


def keep_possible(suggested: list[SuggestedEdit], paragraphs: dict[int, str]) -> list[Edit]:
    """The ones that can be made, one after the other. `paragraphs` has each one the model saw, by its number."""
    edits, now = [], {}
    for edit in suggested:
        if edit.paragraph not in paragraphs:
            continue
        paragraph = paragraphs[edit.paragraph]
        text = now.get(paragraph, paragraph)
        old, new = edit.old_text.strip() or text, " ".join(edit.new_text.split())
        if not text.strip() or old not in text or old == new:
            continue
        if not new and old != text:  # along with a space next to it
            old = next((wider for wider in (f"{old} ", f" {old}") if wider in text), old)
        now[paragraph] = text.replace(old, new, 1)
        edits.append(Edit(paragraph=paragraph, old_text=old, new_text=new))
    return edits


def follow(edits: list[Edit], old: str, new: str) -> list[Edit]:
    """When the user writes more in a paragraph, the edits of it that can still be made are now of the longer one."""
    return [
        edit.model_copy(update={"paragraph": new}) if edit.paragraph == old and edit.old_text in new else edit
        for edit in edits
    ]
