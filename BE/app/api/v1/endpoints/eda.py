from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.v1.endpoints.eda_features import features_router
from app.core.deps import get_current_user
from app.database.database import get_db
from app.models.user import User
from app.schemas.eda import (
    EdaJob,
    EdaOutlierRequest,
    EdaQualityRequest,
    EdaRelationshipRequest,
    EdaRequest,
    EdaSource,
)
from app.schemas.univariate import UnivariateJob, UnivariateRequest
from app.services import (
    eda_outlier_service,
    eda_quality_service,
    eda_relationship_service,
    eda_service,
    univariate_service,
)

router = APIRouter()
router.include_router(features_router)


@router.get("/{dataset_id}/files/{file_id}/relationships/variables")
def relationship_variables(
    dataset_id: UUID, file_id: UUID,
    session_ids: list[UUID] | None = Query(default=None),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> list[dict]:
    return eda_relationship_service.variables(db, user, dataset_id, file_id, session_ids)


@router.post("/{dataset_id}/files/{file_id}/relationships/analyses", response_model=EdaJob)
def start_relationships(
    dataset_id: UUID, file_id: UUID, request: EdaRelationshipRequest,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> EdaJob:
    return eda_relationship_service.start(db, user, dataset_id, file_id, request)


@router.get("/{dataset_id}/files/{file_id}/relationships/analyses/{job_id}", response_model=EdaJob)
def relationship_status(
    dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> EdaJob:
    return eda_relationship_service.status(db, user, dataset_id, file_id, job_id)


@router.post("/{dataset_id}/files/{file_id}/outliers/analyses", response_model=EdaJob)
def start_outliers(
    dataset_id: UUID, file_id: UUID, request: EdaOutlierRequest,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> EdaJob:
    return eda_outlier_service.start(db, user, dataset_id, file_id, request)


@router.get("/{dataset_id}/files/{file_id}/outliers/analyses/{job_id}", response_model=EdaJob)
def outlier_status(
    dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> EdaJob:
    return eda_outlier_service.status(db, user, dataset_id, file_id, job_id)


@router.get("/{dataset_id}/files/{file_id}/outliers/analyses/{job_id}/details")
def outlier_details(
    dataset_id: UUID, file_id: UUID, job_id: str = Path(pattern=r"^[0-9a-f]{64}$"),
    session_id: UUID | None = None, side: Literal["below", "above"] | None = None,
    page: int = Query(default=1, ge=1, le=10_000_000), limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
) -> dict:
    return eda_outlier_service.details(db, user, dataset_id, file_id, job_id, session_id, side, page, limit)


@router.post("/{dataset_id}/files/{file_id}/quality/analyses", response_model=EdaJob)
def start_quality(
    dataset_id: UUID, file_id: UUID, request: EdaQualityRequest, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EdaJob:
    return eda_quality_service.start(db, user, dataset_id, file_id, request)


@router.get("/{dataset_id}/files/{file_id}/quality/analyses/{job_id}", response_model=EdaJob)
def quality_status(
    dataset_id: UUID, file_id: UUID, job_id: str, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EdaJob:
    return eda_quality_service.status(db, user, dataset_id, file_id, job_id)


@router.get("/{dataset_id}/files/{file_id}/univariate/variables/{profile_id}")
def variables(
    dataset_id: UUID, file_id: UUID, profile_id: str, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    session_ids: list[UUID] | None = Query(default=None),
) -> list[dict]:
    return univariate_service.variable_options(db, user, dataset_id, file_id, profile_id, session_ids)


@router.post("/univariate/analyses", response_model=UnivariateJob)
def start_univariate(
    request: UnivariateRequest, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UnivariateJob:
    return univariate_service.start(db, user, request)


@router.get("/univariate/analyses/{job_id}", response_model=UnivariateJob)
def univariate_status(
    job_id: str = Path(pattern=r"^[0-9a-f]{64}$"), db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UnivariateJob:
    return univariate_service.status(db, user, job_id)


@router.get("/{dataset_id}/files/{file_id}", response_model=EdaSource)
def source(
    dataset_id: UUID, file_id: UUID, db: Session = Depends(get_db),
    user: User = Depends(get_current_user), traffic_workflow: bool = False,
) -> EdaSource:
    return eda_service.get_source(db, user, dataset_id, file_id, traffic_workflow=traffic_workflow)


@router.post("/{dataset_id}/files/{file_id}/analyses", response_model=EdaJob)
def start(
    dataset_id: UUID, file_id: UUID, request: EdaRequest, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EdaJob:
    return eda_service.start_analysis(db, user, dataset_id, file_id, request)


@router.get("/{dataset_id}/files/{file_id}/analyses/{job_id}", response_model=EdaJob)
def status(
    dataset_id: UUID, file_id: UUID, job_id: str, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EdaJob:
    return eda_service.get_analysis(db, user, dataset_id, file_id, job_id)
