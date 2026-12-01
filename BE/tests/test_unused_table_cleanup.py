from sqlalchemy import select
from sqlalchemy.dialects import postgresql

import app.models  # noqa: F401 -- register the complete application metadata
from app.database.database import Base
from app.models.model_training import ModelTrainingExperiment


def test_current_experiments_do_not_depend_on_retired_batch_table():
    assert "experiment_batches" not in Base.metadata.tables
    assert "batch_id" not in ModelTrainingExperiment.__table__.columns
    statement = str(select(ModelTrainingExperiment).compile(dialect=postgresql.dialect()))
    assert "batch_id" not in statement
    # Dataset batches and the current split numbering must remain intact.
    assert "dataset_groups" in Base.metadata.tables
    assert "model_training_split_experiment_counters" in Base.metadata.tables
