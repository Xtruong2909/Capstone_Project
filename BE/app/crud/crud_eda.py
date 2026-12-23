"""Resolve raw session provenance from the approved dataset file."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.crud import crud_dataset
from app.models.dataset import Dataset, DatasetFile


def get_source(db: Session, dataset_id: UUID, file_id: UUID) -> tuple[Dataset, DatasetFile] | None:
    return crud_dataset.get_dataset_file(db, dataset_id, file_id)
